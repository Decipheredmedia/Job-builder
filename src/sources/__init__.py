"""
Job-board source adapters.

All concrete adapters implement :class:`~src.sources.base_source.BaseSource`
and expose ``search()`` and ``parse_listing()`` async methods.

Available sources
-----------------
* :class:`IndeedNLSource`           — nl.indeed.com
* :class:`NationaleVacaturebankSource` — nationalevacaturebank.nl
* :class:`JobbirdSource`            — jobbird.com/nl
* :class:`WerkNLSource`             — werk.nl (UWV government platform)
* :class:`LinkedInJobsSource`       — linkedin.com/jobs (OPTIONAL/FRAGILE)
"""
from __future__ import annotations

from src.sources.base_source import BaseSource
from src.sources.indeed_nl import IndeedNLSource
from src.sources.jobbird import JobbirdSource
from src.sources.linkedin_jobs import LinkedInJobsSource
from src.sources.nationale_vacaturebank import NationaleVacaturebankSource
from src.sources.werk_nl import WerkNLSource

__all__ = [
    "BaseSource",
    "IndeedNLSource",
    "NationaleVacaturebankSource",
    "JobbirdSource",
    "WerkNLSource",
    "LinkedInJobsSource",
]

# Stable sources suitable for production use
PRODUCTION_SOURCES: list[type[BaseSource]] = [
    IndeedNLSource,
    NationaleVacaturebankSource,
    JobbirdSource,
    WerkNLSource,
]

# All sources including fragile/optional ones
ALL_SOURCES: list[type[BaseSource]] = PRODUCTION_SOURCES + [LinkedInJobsSource]
