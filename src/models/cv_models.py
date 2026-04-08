"""
Models for CV generation output.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field


class CVSection(BaseModel):
    """A titled section of a CV (e.g. Work Experience, Skills)."""

    title: str
    content: list[str] = Field(default_factory=list)


class TailoredCV(BaseModel):
    """A complete tailored CV generated for a specific job posting."""

    job_id: str
    profile_name: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    sections: list[CVSection] = Field(default_factory=list)
    matched_keywords: list[str] = Field(default_factory=list)
    format: str = "markdown"  # "markdown" | "html" | "docx"


class CoverLetter(BaseModel):
    """A generated cover letter for a specific job posting."""

    job_id: str
    company_name: Optional[str] = None
    job_title: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    language: str = "nl"  # "nl" | "en"
    subject: str = ""
    body: str = ""

    @property
    def word_count(self) -> int:
        """Approximate word count of the letter body."""
        return len(self.body.split()) if self.body else 0
