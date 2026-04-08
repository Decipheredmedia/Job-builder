"""
Abstract base class for all job-board source adapters.

Every concrete adapter must inherit from :class:`BaseSource` and implement
the two abstract methods: :meth:`search` and :meth:`parse_listing`.
"""
from __future__ import annotations

import asyncio
import random
from abc import ABC, abstractmethod
from typing import Optional

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from src.models.job_posting import JobPosting
from src.utils.logger import get_logger


class BaseSource(ABC):
    """Abstract async job-board scraper with shared HTTP plumbing."""

    SOURCE_NAME: str = "base"
    RELIABILITY_SCORE: float = 0.5

    _USER_AGENTS: list[str] = [
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/121.0",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    ]

    def __init__(self, settings, filters_config: dict) -> None:
        self.settings = settings
        self.filters = filters_config
        self.logger = get_logger(f"sources.{self.SOURCE_NAME}")
        self._http_client: Optional[httpx.AsyncClient] = None

        rate_cfg = filters_config.get("rate_limit", {}).get(self.SOURCE_NAME, {})
        self.min_delay: float = rate_cfg.get(
            "min_delay", getattr(settings, "REQUEST_DELAY_MIN", 1.5)
        )
        self.max_delay: float = rate_cfg.get(
            "max_delay", getattr(settings, "REQUEST_DELAY_MAX", 4.0)
        )

    # ── HTTP client ──────────────────────────────────────────────────────────

    @property
    def http_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=getattr(self.settings, "REQUEST_TIMEOUT", 30),
                headers=self._get_headers(),
                follow_redirects=True,
            )
        return self._http_client

    def _get_headers(self) -> dict:
        return {
            "User-Agent": random.choice(self._USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "nl-NL,nl;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate, br",
            "DNT": "1",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
        }

    async def _rate_limited_request(
        self, url: str, method: str = "GET", **kwargs
    ) -> httpx.Response:
        """Sleep a random delay then issue a retried HTTP request."""
        delay = random.uniform(self.min_delay, self.max_delay)
        self.logger.debug("Rate-limit delay %.2fs before %s %s", delay, method, url)
        await asyncio.sleep(delay)
        return await self._do_request(url, method=method, **kwargs)

    @retry(
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def _do_request(
        self, url: str, method: str = "GET", **kwargs
    ) -> httpx.Response:
        self.logger.debug("HTTP %s %s", method, url)
        response = await self.http_client.request(method, url, **kwargs)
        return response

    # ── Abstract interface ───────────────────────────────────────────────────

    @abstractmethod
    async def search(
        self, query: str, location: str = "Nederland", max_results: int = 50
    ) -> list[JobPosting]:
        """Return a list of :class:`JobPosting` objects for *query* / *location*.

        Must never raise — return an empty list on failure.
        """

    @abstractmethod
    async def parse_listing(self, url: str) -> Optional[JobPosting]:
        """Fetch and parse a single job detail page.

        Returns ``None`` when the page cannot be parsed.
        """

    # ── Lifecycle ────────────────────────────────────────────────────────────

    async def close(self) -> None:
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()

    async def __aenter__(self) -> "BaseSource":
        return self

    async def __aexit__(self, *args) -> None:
        await self.close()
