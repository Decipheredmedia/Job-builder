"""
Transparent heuristic scam detection.
Each rule contributes to scam_risk_score (0–100).
Explanations are stored in suspicious_flags.
"""
from __future__ import annotations

import re
from typing import Optional

from src.models.job_posting import JobPosting
from src.utils.logger import get_logger

# ── Rule definitions ──────────────────────────────────────────────────────────
# Each entry is (rule_name, max_contribution, human-readable description)
# Actual logic lives in the corresponding _check_* method.
SCAM_RULES: list[tuple[str, int, str]] = [
    ("salary_mismatch",     20, "Unusually high salary for an apparently unskilled role"),
    ("commission_only",     40, "Commission-only / MLM / uncapped-earnings language"),
    ("company_identity",    25, "Anonymous or generic company name"),
    ("suspicious_email",    25, "Personal email domain used for company contact"),
    ("description_quality", 30, "Very short or low-quality job description"),
    ("pressure_tactics",    20, "Urgency language suggesting rushed hiring"),
    ("too_good_to_be_true", 35, "Promises of exceptionally high earnings"),
    ("generic_recruiter",   15, "Generic recruiter without client identity"),
]

# ── Keyword collections ───────────────────────────────────────────────────────
_COMMISSION_KW = re.compile(
    r"\bcommissie\b|\bOTE\b|\buncapped\b|verdien\s+zoveel\s+als\s+je\s+wil"
    r"|onbeperkt\s+verdienen|\bMLM\b|multi[\s\-]level\s+marketing",
    re.IGNORECASE,
)
_PRESSURE_KW = re.compile(
    r"start\s+morgen|direct\s+in\s+dienst|urgently\s+needed|snel\s+verdienen"
    r"|vandaag\s+beginnen|onmiddellijk\s+starten|immediately\s+available"
    r"|start\s+immediately|begin\s+vandaag",
    re.IGNORECASE,
)
_TGTBT_KW = re.compile(
    r"earn\s+thousands|hoge\s+verdiensten|become\s+a?\s*millionaire"
    r"|work\s+from\s+home\s+earn|miljoenen\s+verdienen|je\s+eigen\s+baas\s+worden\s+en\s+rijk"
    r"|duizenden\s+euro.*per\s+(week|maand)|snel\s+rijk",
    re.IGNORECASE,
)
_GENERIC_RECRUITER_KW = re.compile(
    r"een\s+van\s+onze\s+klanten|namens\s+onze\s+opdrachtgever"
    r"|for\s+one\s+of\s+our\s+clients|on\s+behalf\s+of\s+our\s+client"
    r"|voor\s+een\s+van\s+onze\s+relaties",
    re.IGNORECASE,
)
_PERSONAL_EMAIL_RE = re.compile(
    r"\b[\w.+-]+@(?:gmail|hotmail|yahoo|outlook|live|msn|icloud|protonmail)\.(?:com|nl|be|co\.uk)\b",
    re.IGNORECASE,
)
_GENERIC_COMPANY_NAMES = re.compile(
    r"^(?:hr\s+recruitment|recruitment\s+agency|staffing\s+solutions?"
    r"|jobs\s+nederland|vacatures\s+nl|jobs?\s+bv|werk\s+bv|hiring\s+now"
    r"|careers?\s+group|talent\s+solutions?|people\s+solutions?)$",
    re.IGNORECASE,
)
# Unskilled role keywords (for salary-mismatch rule)
_UNSKILLED_ROLE_KW = re.compile(
    r"inpakker|orderpicker|magazijn|schoonmaker|bezorger|vakkenvuller"
    r"|pakketbezorger|productiemedewerker|assemblage|sortering|packer"
    r"|warehouse\s+worker|cleaning|delivery\s+driver|shelf\s+stacker",
    re.IGNORECASE,
)


class ScamDetector:
    """Heuristic scam risk analyser — mutates ``scam_risk_score`` and ``suspicious_flags``."""

    def __init__(self) -> None:
        self.logger = get_logger("pipeline.scam_detector")

    # ── Public API ────────────────────────────────────────────────────────────

    def analyze(self, job: JobPosting) -> JobPosting:
        """Run all scam detection rules and update *job* in place."""
        total_score: float = 0.0

        checks = [
            self._check_salary_mismatch,
            self._check_commission_only,
            self._check_company_identity,
            self._check_suspicious_email,
            self._check_description_quality,
            self._check_pressure_tactics,
            self._check_too_good_to_be_true,
            self._check_generic_recruiter,
        ]

        for check in checks:
            score_delta, flag = check(job)
            if score_delta > 0:
                total_score += score_delta
                if flag:
                    if flag not in job.suspicious_flags:
                        job.suspicious_flags.append(flag)

        job.scam_risk_score = min(100.0, total_score)
        return job

    def analyze_batch(self, jobs: list[JobPosting]) -> list[JobPosting]:
        """Analyze a batch of jobs; returns the same list mutated in place."""
        return [self.analyze(j) for j in jobs]

    # ── Individual rules ──────────────────────────────────────────────────────

    def _check_salary_mismatch(self, job: JobPosting) -> tuple[float, Optional[str]]:
        """Flag if salary > €6 000/month for what looks like an unskilled role (+20)."""
        if not job.has_salary:
            return 0.0, None

        salary_ref = job.salary_max_monthly or job.salary_min_monthly
        if salary_ref is None or salary_ref <= 6_000:
            return 0.0, None

        # Only flag when the *title or description* signals an unskilled role
        search_text = " ".join(
            filter(None, [job.title, job.description_clean or job.description_raw or ""])
        )
        if _UNSKILLED_ROLE_KW.search(search_text):
            return 20.0, (
                f"salary_mismatch: €{salary_ref:,.0f}/month is unusually high for "
                f"an apparently unskilled role"
            )
        return 0.0, None

    def _check_commission_only(self, job: JobPosting) -> tuple[float, Optional[str]]:
        """Detect commission-only / MLM language (+40)."""
        search_text = " ".join(
            filter(None, [job.title, job.description_clean or job.description_raw or ""])
        )
        if _COMMISSION_KW.search(search_text):
            return 40.0, "commission_only: commission-only or MLM-style earnings language detected"
        return 0.0, None

    def _check_company_identity(self, job: JobPosting) -> tuple[float, Optional[str]]:
        """Penalise missing or generic company names (+15 / +10)."""
        score: float = 0.0
        flags: list[str] = []

        name = (job.company_name or "").strip()
        if not name or name.lower() in ("anonymous", "anoniem", "confidential", "vertrouwelijk"):
            score += 15.0
            flags.append("company_identity: company name is absent or anonymous")
        elif _GENERIC_COMPANY_NAMES.match(name):
            score += 10.0
            flags.append(f"company_identity: company name '{name}' looks generic/recycled")

        return score, "; ".join(flags) if flags else None

    def _check_suspicious_email(self, job: JobPosting) -> tuple[float, Optional[str]]:
        """Detect personal email domains used as company contact (+25)."""
        search_text = job.description_clean or job.description_raw or ""
        m = _PERSONAL_EMAIL_RE.search(search_text)
        if m:
            return 25.0, (
                f"suspicious_email: personal email domain found in description ({m.group(0)})"
            )
        return 0.0, None

    def _check_description_quality(self, job: JobPosting) -> tuple[float, Optional[str]]:
        """Penalise very short or structurally poor descriptions (+10/+15/+30)."""
        text = job.description_clean or job.description_raw or ""
        length = len(text.strip())
        score: float = 0.0
        flags: list[str] = []

        if length < 100:
            score += 30.0
            flags.append(f"description_quality: very short description ({length} chars)")
        elif length < 300:
            score += 15.0
            flags.append(f"description_quality: short description ({length} chars)")

        # No requirements / qualifications listed
        if not job.requirements and not re.search(
            r"(vereisten|vereiste|requirements?|kwalificaties?|profiel|what\s+we\s+(?:need|look)|"
            r"je\s+profiel|we\s+zoeken|wij\s+zoeken|you\s+(?:have|bring|are))",
            text,
            re.IGNORECASE,
        ):
            score += 10.0
            flags.append("description_quality: no requirements section found")

        return score, "; ".join(flags) if flags else None

    def _check_pressure_tactics(self, job: JobPosting) -> tuple[float, Optional[str]]:
        """Detect urgency / pressure language (+20)."""
        search_text = " ".join(
            filter(None, [job.title, job.description_clean or job.description_raw or ""])
        )
        if _PRESSURE_KW.search(search_text):
            return 20.0, "pressure_tactics: urgency or rushed-hire language detected"
        return 0.0, None

    def _check_too_good_to_be_true(self, job: JobPosting) -> tuple[float, Optional[str]]:
        """Detect promises of unrealistic income (+35)."""
        search_text = " ".join(
            filter(None, [job.title, job.description_clean or job.description_raw or ""])
        )
        if _TGTBT_KW.search(search_text):
            return 35.0, "too_good_to_be_true: unrealistic income promises detected"
        return 0.0, None

    def _check_generic_recruiter(self, job: JobPosting) -> tuple[float, Optional[str]]:
        """Flag generic-recruiter language when combined with anonymous company (+15)."""
        search_text = job.description_clean or job.description_raw or ""
        if not _GENERIC_RECRUITER_KW.search(search_text):
            return 0.0, None

        # Extra weight if company is also anonymous
        company = (job.company_name or "").strip()
        no_company = not company or company.lower() in (
            "anonymous", "anoniem", "confidential", "vertrouwelijk"
        )
        no_website = not getattr(job, "company_url", None)

        if no_company and no_website:
            return 15.0, (
                "generic_recruiter: posting refers to an unnamed client with no company identity"
            )
        return 8.0, "generic_recruiter: recruiter posting on behalf of unnamed client"
