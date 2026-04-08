"""
Candidate / applicant profile model.
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class WorkExperience(BaseModel):
    job_title: str
    company: str
    start_date: str
    end_date: Optional[str] = None  # None → "present"
    description: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)


class Education(BaseModel):
    degree: str
    institution: str
    field_of_study: Optional[str] = None
    start_year: Optional[int] = None
    end_year: Optional[int] = None
    notes: Optional[str] = None


class Language(BaseModel):
    name: str
    level: str  # A1–C2 or "native"


class Certification(BaseModel):
    name: str
    issuer: Optional[str] = None
    year: Optional[int] = None


class CandidateProfile(BaseModel):
    # ── Personal info ─────────────────────────────────────────────────────────
    full_name: str
    phone: Optional[str] = None
    email: Optional[str] = None
    city: Optional[str] = None
    linkedin: Optional[str] = None
    portfolio: Optional[str] = None
    summary: Optional[str] = None

    # ── Experience & education ────────────────────────────────────────────────
    work_experience: list[WorkExperience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)

    # ── Skills & languages ────────────────────────────────────────────────────
    skills: list[str] = Field(default_factory=list)
    languages: list[Language] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)

    # ── Job preferences ───────────────────────────────────────────────────────
    target_roles: list[str] = Field(default_factory=list)
    avoid_roles: list[str] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    preferred_locations: list[str] = Field(default_factory=list)
    minimum_salary: float = 2500.0
    notes: Optional[str] = None
