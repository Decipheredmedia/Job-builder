"""
Normalize raw JobPosting fields:
- Standardize employment_type from raw text
- Infer province from location string
- Clean description text
- Set full_time_boolean from employment_type + text analysis
- Set language from description
- Set has_salary from salary fields
- Ensure remote_type is set
"""
from __future__ import annotations

import re
from typing import Optional

from src.models.job_posting import EmploymentType, JobPosting, RemoteType
from src.utils.text import clean_html, detect_language, normalize_whitespace

# ── Province keyword mapping ──────────────────────────────────────────────────
# Each province maps to city/keyword fragments (lowercase).
PROVINCE_KEYWORDS: dict[str, list[str]] = {
    "noord-holland": [
        "amsterdam", "haarlem", "zaandam", "hilversum",
        "alkmaar", "hoorn", "purmerend", "amstelveen", "hoofddorp",
    ],
    "zuid-holland": [
        "rotterdam", "den haag", "'s-gravenhage", "gravenhage",
        "delft", "leiden", "dordrecht", "zoetermeer", "gouda",
        "alphen aan den rijn",
    ],
    "utrecht": ["utrecht", "amersfoort", "houten", "zeist", "nieuwegein", "veenendaal"],
    "noord-brabant": [
        "eindhoven", "tilburg", "breda", "den bosch", "'s-hertogenbosch",
        "hertogenbosch", "helmond", "oss",
    ],
    "gelderland": ["nijmegen", "arnhem", "apeldoorn", "ede", "doetinchem", "tiel"],
    "overijssel": ["enschede", "zwolle", "deventer", "hengelo", "almelo"],
    "groningen": ["groningen", "veendam", "delfzijl"],
    "friesland": ["leeuwarden", "heerenveen", "sneek"],
    "drenthe": ["emmen", "meppel", "assen", "hoogeveen"],
    "flevoland": ["lelystad", "almere", "dronten", "urk"],
    "zeeland": ["middelburg", "vlissingen", "goes", "terneuzen"],
    "limburg": ["maastricht", "venlo", "roermond", "heerlen", "sittard", "weert"],
    "noord-holland-almere": [],  # almere is in flevoland; handled above
}

# ── Employment-type normalisation patterns ────────────────────────────────────
_FULLTIME_PATTERNS = re.compile(
    r"voltijd|full[\s\-]?time|40\s*uur|38\s*uur|36\s*uur",
    re.IGNORECASE,
)
_PARTTIME_PATTERNS = re.compile(
    r"deeltijd|part[\s\-]?time|parttime|\d{1,2}\s*uur\s*(per\s*week)?",
    re.IGNORECASE,
)
_FREELANCE_PATTERNS = re.compile(
    r"freelance|zzp|zelfstandig\s*ondernemer|interim|zp",
    re.IGNORECASE,
)
_TEMPORARY_PATTERNS = re.compile(
    r"tijdelijk|temp(?:orar[y|ily])?|uitzend|payroll|bepaalde\s*tijd",
    re.IGNORECASE,
)

# ── Remote-type patterns ──────────────────────────────────────────────────────
_REMOTE_PATTERNS = re.compile(
    r"\bremote\b|volledig\s*thuis|100\s*%\s*thuiswerk|fully\s*remote",
    re.IGNORECASE,
)
_HYBRID_PATTERNS = re.compile(
    r"hybri[d|de]|deels\s*thuis|gedeeltelijk\s*thuis|partly\s*remote|gedeeltelijk\s*remote",
    re.IGNORECASE,
)
_ONSITE_PATTERNS = re.compile(
    r"op\s*locatie|op\s*kantoor|on[\s\-]?site|volledig\s*op\s*locatie|kantoor\s*verplicht",
    re.IGNORECASE,
)

# ── Full-time text signals ────────────────────────────────────────────────────
_FULLTIME_TEXT_SIGNALS = re.compile(
    r"voltijd|full[\s\-]?time|40\s*uur|32\s*uur\s*of\s*meer|minimaal\s*3[268]\s*uur",
    re.IGNORECASE,
)


class JobNormalizer:
    """Applies all normalisation steps to a :class:`JobPosting` in place."""

    def normalize(self, job: JobPosting) -> JobPosting:
        """Apply every normalisation pass and return the mutated job."""
        # 1. Clean description
        if job.description_raw:
            job.description_clean = normalize_whitespace(clean_html(job.description_raw))

        # 2. Language detection
        if job.language is None:
            text_for_lang = job.description_clean or job.description_raw or job.title
            job.language = detect_language(text_for_lang)

        # 3. Employment type
        job.employment_type = self._standardize_employment_type(job)

        # 4. Remote type
        job.remote_type = self._infer_remote_type(job)

        # 5. Province
        if job.province is None and job.location:
            job.province = self._infer_province(job.location)

        # 6. Full-time boolean
        job.full_time_boolean = self._set_full_time_boolean(job)

        # 7. has_salary
        job.has_salary = bool(
            job.salary_min_monthly is not None or job.salary_max_monthly is not None
        )

        return job

    def normalize_batch(self, jobs: list[JobPosting]) -> list[JobPosting]:
        """Normalise a list of jobs, returning the mutated list."""
        return [self.normalize(j) for j in jobs]

    # ── Province inference ────────────────────────────────────────────────────

    def _infer_province(self, location: str) -> Optional[str]:
        """Return the Dutch province inferred from *location*, or None."""
        if not location:
            return None
        loc_lower = location.lower()
        for province, keywords in PROVINCE_KEYWORDS.items():
            if not keywords:
                continue
            for kw in keywords:
                if kw in loc_lower:
                    # Normalise "noord-holland-almere" → real province
                    return province
        # Direct province name match
        known_provinces = list(PROVINCE_KEYWORDS.keys())
        for prov in known_provinces:
            if prov in loc_lower:
                return prov
        return None

    # ── Employment type ───────────────────────────────────────────────────────

    def _standardize_employment_type(self, job: JobPosting) -> EmploymentType:
        """Derive :class:`EmploymentType` from existing value + free-text signals."""
        # If already set to something meaningful, respect it unless contradicted
        existing = job.employment_type
        if existing not in (EmploymentType.UNKNOWN, None):
            # Still re-check: sometimes adapters set wrong type
            pass

        search_text = " ".join(
            filter(
                None,
                [
                    job.title,
                    job.salary_raw or "",
                    job.description_clean or job.description_raw or "",
                ],
            )
        )

        if _FREELANCE_PATTERNS.search(search_text):
            return EmploymentType.FREELANCE
        if _TEMPORARY_PATTERNS.search(search_text):
            return EmploymentType.TEMPORARY
        if _FULLTIME_PATTERNS.search(search_text):
            return EmploymentType.FULLTIME
        if _PARTTIME_PATTERNS.search(search_text):
            return EmploymentType.PARTTIME

        return existing if existing is not None else EmploymentType.UNKNOWN

    # ── Remote type ───────────────────────────────────────────────────────────

    def _infer_remote_type(self, job: JobPosting) -> RemoteType:
        """Derive :class:`RemoteType` from existing value and description text."""
        existing = job.remote_type
        search_text = " ".join(
            filter(
                None,
                [
                    job.title,
                    job.description_clean or job.description_raw or "",
                    job.location or "",
                ],
            )
        )

        if _REMOTE_PATTERNS.search(search_text):
            return RemoteType.REMOTE
        if _HYBRID_PATTERNS.search(search_text):
            return RemoteType.HYBRID
        if _ONSITE_PATTERNS.search(search_text):
            return RemoteType.ONSITE

        # Keep existing if already set
        if existing not in (RemoteType.UNKNOWN, None):
            return existing
        return RemoteType.UNKNOWN

    # ── Full-time boolean ─────────────────────────────────────────────────────

    def _set_full_time_boolean(self, job: JobPosting) -> bool:
        """Return True when the job is unambiguously full-time."""
        if job.employment_type == EmploymentType.FULLTIME:
            return True
        if job.employment_type == EmploymentType.PARTTIME:
            return False
        # Fallback to text scan
        search_text = " ".join(
            filter(
                None,
                [
                    job.title,
                    job.description_clean or job.description_raw or "",
                ],
            )
        )
        return bool(_FULLTIME_TEXT_SIGNALS.search(search_text))
