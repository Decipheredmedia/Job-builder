"""
Multi-factor job ranking.
Produces overall_rank_score (0–100) for each valid (non-rejected) job.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from src.models.job_posting import JobPosting
from src.utils.logger import get_logger

# Salary band used for normalisation
_SALARY_MIN_REF: float = 2_500.0   # → score 0
_SALARY_MAX_REF: float = 5_000.0   # → score 100

# Freshness: postings older than this get score 0
_FRESHNESS_MAX_DAYS: float = 30.0


class JobRanker:
    """Computes ``overall_rank_score`` for every non-rejected job and sorts the list."""

    def __init__(
        self,
        filters_config: dict,
        candidate_profile=None,
    ) -> None:
        self.weights: dict[str, float] = filters_config.get("ranking_weights", {})
        self.source_reliability: dict[str, float] = filters_config.get(
            "source_reliability", {}
        )
        self.preferred_locations: list[str] = []
        if candidate_profile and hasattr(candidate_profile, "preferred_locations"):
            self.preferred_locations = [
                loc.lower() for loc in candidate_profile.preferred_locations
            ]
        self.logger = get_logger("pipeline.ranking")

        # Normalise weights so they sum to 1.0 (tolerant of config drift)
        total = sum(self.weights.values())
        if total > 0:
            self.weights = {k: v / total for k, v in self.weights.items()}

    # ── Public API ────────────────────────────────────────────────────────────

    def rank(self, jobs: list[JobPosting]) -> list[JobPosting]:
        """Compute ``overall_rank_score`` for every non-rejected job and sort descending.

        Rejected jobs receive a score of 0 and are placed at the end.
        """
        if not jobs:
            return jobs

        for job in jobs:
            if not job.is_rejected:
                job.overall_rank_score = self._compute_score(job)
            else:
                job.overall_rank_score = 0.0

        ranked = sorted(jobs, key=lambda j: j.overall_rank_score, reverse=True)
        self.logger.info(
            "Ranked %d jobs; top score=%.1f, bottom=%.1f",
            len(ranked),
            ranked[0].overall_rank_score if ranked else 0.0,
            ranked[-1].overall_rank_score if ranked else 0.0,
        )
        return ranked

    # ── Composite score ───────────────────────────────────────────────────────

    def _compute_score(self, job: JobPosting) -> float:
        """Return a weighted composite score in [0, 100]."""
        component_scores: dict[str, float] = {
            "salary": self._score_salary(job),
            "autonomy_score": job.autonomy_score,
            "low_customer_contact": max(0.0, 100.0 - job.customer_contact_score),
            "location_match": self._score_location(job),
            "data_completeness": self._score_data_completeness(job),
            "source_reliability": self._score_source_reliability(job),
            "relevance": job.relevance_score,
            "freshness": self._score_freshness(job),
            "low_scam_risk": max(0.0, 100.0 - job.scam_risk_score),
        }

        total: float = 0.0
        for key, component in component_scores.items():
            weight = self.weights.get(key, 0.0)
            total += component * weight

        return round(min(100.0, max(0.0, total)), 2)

    # ── Individual scoring factors ────────────────────────────────────────────

    def _score_salary(self, job: JobPosting) -> float:
        """Normalise salary midpoint to [0, 100] using the reference band."""
        midpoint = job.salary_midpoint
        if midpoint is None:
            # No salary data → small default so the job is not completely penalised
            return 20.0
        if midpoint <= _SALARY_MIN_REF:
            return 0.0
        if midpoint >= _SALARY_MAX_REF:
            return 100.0
        return (midpoint - _SALARY_MIN_REF) / (_SALARY_MAX_REF - _SALARY_MIN_REF) * 100.0

    def _score_location(self, job: JobPosting) -> float:
        """Return 100 for a preferred location, 50 for unknown, 30 for a non-preferred NL location."""
        if not self.preferred_locations:
            return 50.0

        location_text = " ".join(
            filter(None, [job.location or "", job.province or ""])
        ).lower()

        if not location_text:
            return 40.0

        for pref in self.preferred_locations:
            if pref in location_text:
                return 100.0

        return 30.0

    def _score_freshness(self, job: JobPosting) -> float:
        """Score 100 for today, linearly decaying to 0 at ``_FRESHNESS_MAX_DAYS`` days old."""
        if job.posting_date is None:
            return 30.0  # unknown age → middle-low default

        now = datetime.now(timezone.utc)
        posting_dt = job.posting_date
        # Ensure timezone-aware
        if posting_dt.tzinfo is None:
            posting_dt = posting_dt.replace(tzinfo=timezone.utc)

        days_old = (now - posting_dt).total_seconds() / 86_400.0
        if days_old <= 0:
            return 100.0
        if days_old >= _FRESHNESS_MAX_DAYS:
            return 0.0
        return max(0.0, 100.0 * (1.0 - days_old / _FRESHNESS_MAX_DAYS))

    def _score_data_completeness(self, job: JobPosting) -> float:
        """Fraction of important optional fields that are populated (0–100)."""
        important_fields = [
            job.company_name,
            job.location,
            job.salary_min_monthly,
            job.description_clean or job.description_raw,
            job.employment_type,
            job.posting_date,
            job.province,
            job.language,
        ]
        populated = sum(1 for f in important_fields if f is not None)
        return (populated / len(important_fields)) * 100.0

    def _score_source_reliability(self, job: JobPosting) -> float:
        """Return the configured reliability score for the job's source, scaled to 0–100."""
        reliability = self.source_reliability.get(job.source, 0.5)
        return float(reliability) * 100.0
