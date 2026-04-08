"""
Job posting data model.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, computed_field


class RemoteType(str, Enum):
    ONSITE = "onsite"
    HYBRID = "hybrid"
    REMOTE = "remote"
    UNKNOWN = "unknown"


class EmploymentType(str, Enum):
    FULLTIME = "fulltime"
    PARTTIME = "parttime"
    FREELANCE = "freelance"
    TEMPORARY = "temporary"
    UNKNOWN = "unknown"


class JobPosting(BaseModel):
    model_config = {"use_enum_values": True}

    # ── Identity ──────────────────────────────────────────────────────────────
    source: str
    source_job_id: str
    url: str

    # ── Basic info ────────────────────────────────────────────────────────────
    title: str
    company_name: Optional[str] = None
    location: Optional[str] = None
    province: Optional[str] = None
    employment_type: EmploymentType = EmploymentType.UNKNOWN
    full_time_boolean: bool = False

    # ── Salary ────────────────────────────────────────────────────────────────
    salary_min_monthly: Optional[float] = None
    salary_max_monthly: Optional[float] = None
    salary_currency: str = "EUR"
    salary_raw: Optional[str] = None
    salary_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    has_salary: bool = False

    # ── Schedule ──────────────────────────────────────────────────────────────
    shift_info: Optional[str] = None
    remote_type: RemoteType = RemoteType.UNKNOWN

    # ── Description ───────────────────────────────────────────────────────────
    description_raw: Optional[str] = None
    description_clean: Optional[str] = None
    requirements: list[str] = Field(default_factory=list)
    benefits: list[str] = Field(default_factory=list)

    # ── Dates ─────────────────────────────────────────────────────────────────
    posting_date: Optional[datetime] = None
    scrape_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    # ── Language ──────────────────────────────────────────────────────────────
    language: Optional[str] = None

    # ── Scores (all 0–100) ────────────────────────────────────────────────────
    scam_risk_score: float = Field(default=0.0, ge=0.0, le=100.0)
    quality_score: float = Field(default=0.0, ge=0.0, le=100.0)
    relevance_score: float = Field(default=0.0, ge=0.0, le=100.0)
    customer_contact_score: float = Field(default=0.0, ge=0.0, le=100.0)
    autonomy_score: float = Field(default=0.0, ge=0.0, le=100.0)
    overall_rank_score: float = Field(default=0.0, ge=0.0, le=100.0)

    # ── Flags ─────────────────────────────────────────────────────────────────
    likely_part_time: bool = False
    likely_customer_facing: bool = False

    # ── Label lists ───────────────────────────────────────────────────────────
    suspicious_flags: list[str] = Field(default_factory=list)
    matched_filters: list[str] = Field(default_factory=list)
    rejection_reasons: list[str] = Field(default_factory=list)

    # ── Deduplication ─────────────────────────────────────────────────────────
    duplicate_cluster_id: Optional[str] = None

    # ── Field provenance tracking ─────────────────────────────────────────────
    field_provenance: dict[str, str] = Field(default_factory=dict)

    # ── Computed fields ───────────────────────────────────────────────────────
    @computed_field
    @property
    def is_rejected(self) -> bool:
        """True when at least one rejection reason has been recorded."""
        return len(self.rejection_reasons) > 0

    @computed_field
    @property
    def salary_midpoint(self) -> Optional[float]:
        """Mid-point of the salary range, or the single available bound."""
        if self.salary_min_monthly and self.salary_max_monthly:
            return (self.salary_min_monthly + self.salary_max_monthly) / 2
        return self.salary_min_monthly or self.salary_max_monthly
