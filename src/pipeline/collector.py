"""
Orchestrates running all enabled source adapters and collecting results.
"""
from __future__ import annotations

import asyncio
from typing import Optional

from src.models.job_posting import JobPosting
from src.sources import (
    ALL_SOURCES,
    PRODUCTION_SOURCES,
    BaseSource,
    IndeedNLSource,
    JobbirdSource,
    LinkedInJobsSource,
    NationaleVacaturebankSource,
    WerkNLSource,
)
from src.utils.logger import get_logger

# Map source name → class for dynamic lookup
_SOURCE_REGISTRY: dict[str, type[BaseSource]] = {
    "indeed_nl": IndeedNLSource,
    "nationale_vacaturebank": NationaleVacaturebankSource,
    "jobbird": JobbirdSource,
    "werk_nl": WerkNLSource,
    "linkedin_jobs": LinkedInJobsSource,
}


class JobCollector:
    """Runs all enabled source adapters concurrently and returns deduplicated results."""

    def __init__(self, settings, filters_config: dict) -> None:
        self.settings = settings
        self.filters = filters_config
        self.logger = get_logger("pipeline.collector")

    async def collect(
        self,
        queries: list[str],
        location: str = "Nederland",
        max_per_source: int = 50,
        sources_override: Optional[list[str]] = None,
    ) -> list[JobPosting]:
        """Run every enabled source adapter and return a merged, URL-deduplicated list.

        Parameters
        ----------
        queries:
            Search query strings to pass to each source.
        location:
            Geographic scope for the search.
        max_per_source:
            Maximum listings to fetch per source per query.
        sources_override:
            When provided, only these source names are used regardless of
            the ``sources`` flags in filters_config.

        Returns
        -------
        list[JobPosting]
            All collected postings, deduplicated by URL.
        """
        if not queries:
            self.logger.warning("collect() called with empty queries list — returning []")
            return []

        adapters = self._get_enabled_sources(sources_override)
        if not adapters:
            self.logger.warning("No enabled sources found — returning []")
            return []

        self.logger.info(
            "Starting collection: %d source(s), %d query(s), location=%s",
            len(adapters),
            len(queries),
            location,
        )

        # Build one task per (adapter, query) combination
        async def _run_one(adapter: BaseSource, query: str) -> list[JobPosting]:
            try:
                results = await adapter.search(
                    query=query,
                    location=location,
                    max_results=max_per_source,
                )
                self.logger.debug(
                    "Source %s / query %r → %d result(s)",
                    adapter.SOURCE_NAME,
                    query,
                    len(results),
                )
                return results
            except Exception as exc:  # noqa: BLE001
                self.logger.error(
                    "Source %s failed for query %r: %s",
                    adapter.SOURCE_NAME,
                    query,
                    exc,
                    exc_info=True,
                )
                return []

        tasks = [_run_one(adapter, query) for adapter in adapters for query in queries]
        batch_results: list[list[JobPosting]] = await asyncio.gather(*tasks)

        # Flatten
        all_jobs: list[JobPosting] = [job for batch in batch_results for job in batch]

        # URL-level deduplication (cross-source exact match)
        seen_urls: set[str] = set()
        unique_jobs: list[JobPosting] = []
        for job in all_jobs:
            if job.url not in seen_urls:
                seen_urls.add(job.url)
                unique_jobs.append(job)

        error_count = sum(1 for batch in batch_results if not batch)
        self.logger.info(
            "Collection complete: %d source(s), %d raw jobs, %d unique, %d source error(s)",
            len(adapters),
            len(all_jobs),
            len(unique_jobs),
            error_count,
        )
        return unique_jobs

    def _get_enabled_sources(
        self, sources_override: Optional[list[str]] = None
    ) -> list[BaseSource]:
        """Return instantiated adapters for every enabled source.

        Parameters
        ----------
        sources_override:
            When set, only instantiate adapters whose name appears in this list.
        """
        source_flags: dict[str, bool] = self.filters.get("sources", {})

        enabled_names: list[str]
        if sources_override is not None:
            enabled_names = [n for n in sources_override if n in _SOURCE_REGISTRY]
        else:
            enabled_names = [name for name, enabled in source_flags.items() if enabled]

        adapters: list[BaseSource] = []
        for name in enabled_names:
            cls = _SOURCE_REGISTRY.get(name)
            if cls is None:
                self.logger.warning("Unknown source name in config: %r — skipping", name)
                continue
            try:
                adapters.append(cls(self.settings, self.filters))
            except Exception as exc:  # noqa: BLE001
                self.logger.error("Failed to instantiate source %r: %s", name, exc)
        return adapters
