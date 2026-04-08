"""
Apply filters from filters.yaml to job postings.
Sets rejection_reasons and matched_filters on each job.
"""
from __future__ import annotations

import re
from typing import Optional

from src.models.job_posting import EmploymentType, JobPosting
from src.utils.logger import get_logger
from src.utils.text import score_keyword_presence

# Part-time hour patterns — signals for likely_part_time even when type is UNKNOWN
_PARTTIME_HOUR_RE = re.compile(
    r"\b(8|10|12|16|20|24)\s*uur\b|\bdeeltijd\b|part[\s\-]?time",
    re.IGNORECASE,
)


class FilterEngine:
    """Applies all configured hard and soft filters to a list of :class:`JobPosting`."""

    def __init__(self, filters_config: dict) -> None:
        self.config = filters_config
        self.logger = get_logger("pipeline.filter_engine")

    # ── Public API ────────────────────────────────────────────────────────────

    def apply_filters(self, jobs: list[JobPosting]) -> list[JobPosting]:
        """Apply all filters in place; return the same list with rejections marked.

        Jobs are mutated: ``rejection_reasons``, ``matched_filters``,
        ``customer_contact_score``, ``autonomy_score`` and ``likely_part_time``
        are all updated.
        """
        if not jobs:
            return jobs

        for job in jobs:
            self._score_customer_contact(job)
            self._score_autonomy(job)
            self._check_employment_type(job)
            self._check_salary(job)
            self._check_excluded_keywords(job)
            self._check_customer_contact(job)
            self._check_location(job)

        accepted = sum(1 for j in jobs if not j.is_rejected)
        rejected = len(jobs) - accepted
        self.logger.info(
            "Filtering complete: %d accepted, %d rejected (total %d)",
            accepted,
            rejected,
            len(jobs),
        )
        return jobs

    # ── Salary filter ─────────────────────────────────────────────────────────

    def _check_salary(self, job: JobPosting) -> None:
        """Reject or penalise based on minimum salary configuration."""
        min_salary: float = self.config.get("minimum_salary", 2500)
        behavior: str = self.config.get("salary_missing_behavior", "keep_low_rank")

        if not job.has_salary:
            if behavior == "reject":
                job.rejection_reasons.append("no_salary_data")
            # "keep_low_rank" → leave for ranker to penalise
            return

        # Determine the best available salary figure for comparison
        salary_ref: Optional[float] = job.salary_min_monthly
        if salary_ref is None:
            salary_ref = job.salary_max_monthly

        if salary_ref is not None and salary_ref < min_salary:
            job.rejection_reasons.append(
                f"salary_too_low:{salary_ref:.0f}<{min_salary:.0f}"
            )

    # ── Employment type filter ────────────────────────────────────────────────

    def _check_employment_type(self, job: JobPosting) -> None:
        """Reject jobs whose employment type is not in ``accepted_employment_types``."""
        accepted_raw: list[str] = self.config.get("accepted_employment_types", [])
        accepted_lower = {s.lower() for s in accepted_raw}

        job_type = (job.employment_type or "").lower()

        # Mark likely_part_time from description text
        search_text = " ".join(
            filter(None, [job.title, job.description_clean or job.description_raw or ""])
        )
        if _PARTTIME_HOUR_RE.search(search_text):
            job.likely_part_time = True
            if "parttime" in accepted_lower or "deeltijd" in accepted_lower:
                pass  # accepted
            else:
                job.rejection_reasons.append("likely_part_time")
            return

        if job_type in (EmploymentType.PARTTIME, "parttime", "deeltijd"):
            job.likely_part_time = True
            if "parttime" not in accepted_lower:
                job.rejection_reasons.append("employment_type:parttime_not_accepted")
            return

        if job_type in (EmploymentType.FREELANCE, "freelance", "zzp"):
            if "freelance" not in accepted_lower and "zzp" not in accepted_lower:
                job.rejection_reasons.append("employment_type:freelance_not_accepted")
            return

        # Full-time / unknown pass through
        if job_type in (EmploymentType.FULLTIME, "fulltime", "full-time", "voltijd", "40 uur"):
            job.matched_filters.append("employment_type:fulltime_accepted")

    # ── Excluded keywords ─────────────────────────────────────────────────────

    def _check_excluded_keywords(self, job: JobPosting) -> None:
        """Hard-exclude jobs whose title or description contains excluded keywords."""
        excluded: list[str] = self.config.get("excluded_keywords", [])
        if not excluded:
            return

        search_text = " ".join(
            filter(
                None,
                [
                    job.title,
                    job.description_clean or job.description_raw or "",
                ],
            )
        ).lower()

        for kw in excluded:
            if kw.lower() in search_text:
                job.rejection_reasons.append(f"excluded_keyword:{kw}")
                job.matched_filters.append(f"excluded_keyword:{kw}")
                # One hard-exclude is enough to reject — continue collecting all hits
                # so the UI shows all matching keywords

    # ── Customer contact hard filter ──────────────────────────────────────────

    def _check_customer_contact(self, job: JobPosting) -> None:
        """Reject jobs whose customer_contact_score exceeds the configured maximum."""
        max_score: float = self.config.get("max_customer_contact_score", 40)
        if job.customer_contact_score > max_score:
            job.rejection_reasons.append(
                f"customer_contact_score:{job.customer_contact_score:.0f}>{max_score:.0f}"
            )
            job.likely_customer_facing = True

    # ── Location filter ───────────────────────────────────────────────────────

    def _check_location(self, job: JobPosting) -> None:
        """Accept any Dutch location; log a soft warning for non-NL postings."""
        accepted_locations: list[str] = self.config.get(
            "locations", ["Nederland", "Netherlands"]
        )
        # We currently accept all NL locations — future: per-city filter
        if job.location:
            loc_lower = job.location.lower()
            nl_indicators = ["nederland", "netherlands", "nl", "the netherlands"]
            is_nl = any(ind in loc_lower for ind in nl_indicators)
            # If explicitly marked as outside NL, reject
            # (adapters should only return NL results, but guard anyway)
            international_indicators = [
                "germany", "duitsland", "belgique", "belgium", "uk", "united kingdom",
                "france", "frankreich",
            ]
            if any(ind in loc_lower for ind in international_indicators):
                job.rejection_reasons.append(f"location_outside_nl:{job.location}")

    # ── Scoring: customer contact ─────────────────────────────────────────────

    def _score_customer_contact(self, job: JobPosting) -> None:
        """Compute and store ``customer_contact_score`` (0–100)."""
        keywords: dict = self.config.get("customer_contact_keywords", {})
        if not keywords:
            return

        # Build a float-valued weight dict
        float_keywords: dict[str, float] = {
            str(k): float(v) for k, v in keywords.items()
        }

        search_text = " ".join(
            filter(
                None,
                [
                    job.title,
                    job.description_clean or job.description_raw or "",
                ],
            )
        )
        job.customer_contact_score = score_keyword_presence(search_text, float_keywords)

    # ── Scoring: autonomy ─────────────────────────────────────────────────────

    def _score_autonomy(self, job: JobPosting) -> None:
        """Compute and store ``autonomy_score`` (0–100)."""
        pos_keywords: dict = self.config.get("autonomy_keywords", {})
        neg_keywords: dict = self.config.get("autonomy_negative_keywords", {})

        search_text = " ".join(
            filter(
                None,
                [
                    job.title,
                    job.description_clean or job.description_raw or "",
                ],
            )
        )
        if not search_text:
            return

        pos_float: dict[str, float] = {str(k): float(v) for k, v in pos_keywords.items()}
        neg_float: dict[str, float] = {str(k): float(v) for k, v in neg_keywords.items()}

        positive = score_keyword_presence(search_text, pos_float) if pos_float else 0.0
        negative = score_keyword_presence(search_text, neg_float) if neg_float else 0.0

        job.autonomy_score = max(0.0, min(100.0, positive - negative))
