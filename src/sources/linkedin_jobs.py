"""
LinkedIn Jobs source adapter — OPTIONAL / FRAGILE.

⚠️  WARNING: LinkedIn actively detects and blocks automated scraping.
    This adapter is provided as a reference implementation only.
    It will likely encounter 403/999 responses in production environments.

    For reliable LinkedIn job data, use the official LinkedIn Jobs API:
    https://developer.linkedin.com/product-catalog/jobs

    This adapter is disabled by default and will log a prominent warning
    when instantiated.
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse
from typing import Optional

import httpx
from bs4 import BeautifulSoup

from src.models.job_posting import EmploymentType, JobPosting, RemoteType
from src.sources.base_source import BaseSource
from src.utils.date_parser import parse_date
from src.utils.logger import get_logger
from src.utils.salary_parser import parse_salary
from src.utils.text import clean_html, normalize_whitespace

logger = get_logger(__name__)

_BASE_URL = "https://www.linkedin.com"
_SEARCH_URL = "https://www.linkedin.com/jobs/search"

# LinkedIn returns 999 for blocked requests and 429 for rate-limits
_BLOCKING_STATUSES = frozenset({403, 429, 999})

_EMPLOYMENT_MAP: dict[str, EmploymentType] = {
    "full-time": EmploymentType.FULLTIME,
    "fulltime": EmploymentType.FULLTIME,
    "voltijd": EmploymentType.FULLTIME,
    "part-time": EmploymentType.PARTTIME,
    "parttime": EmploymentType.PARTTIME,
    "deeltijd": EmploymentType.PARTTIME,
    "freelance": EmploymentType.FREELANCE,
    "contract": EmploymentType.FREELANCE,
    "zzp": EmploymentType.FREELANCE,
    "temporary": EmploymentType.TEMPORARY,
    "tijdelijk": EmploymentType.TEMPORARY,
    "internship": EmploymentType.TEMPORARY,
    "stage": EmploymentType.TEMPORARY,
}

_REMOTE_MAP: dict[str, RemoteType] = {
    "remote": RemoteType.REMOTE,
    "on-site": RemoteType.ONSITE,
    "on site": RemoteType.ONSITE,
    "op locatie": RemoteType.ONSITE,
    "hybrid": RemoteType.HYBRID,
    "hybride": RemoteType.HYBRID,
}


def _make_job_id(url: str) -> str:
    """Derive a deterministic ID from the LinkedIn job URL."""
    # LinkedIn URLs contain currentJobId or a numeric ID in the path
    m = re.search(r"(?:currentJobId|view)[-/=](\d{6,})", url)
    if m:
        return m.group(1)
    # Also check for trailing numeric segment
    m = re.search(r"/(\d{6,})/?(?:\?|$)", url)
    if m:
        return m.group(1)
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def _infer_employment_type(text: str) -> EmploymentType:
    lower = text.lower()
    for kw, emp in _EMPLOYMENT_MAP.items():
        if kw in lower:
            return emp
    return EmploymentType.UNKNOWN


def _infer_remote_type(text: str) -> RemoteType:
    lower = text.lower()
    for kw, rt in _REMOTE_MAP.items():
        if kw in lower:
            return rt
    return RemoteType.UNKNOWN


class LinkedInJobsSource(BaseSource):
    """
    LinkedIn Jobs adapter — OPTIONAL / FRAGILE.

    LinkedIn actively blocks scraping. Expect frequent 403/999 responses.
    Use the official LinkedIn Jobs API for production use.
    """

    SOURCE_NAME = "linkedin_jobs"
    RELIABILITY_SCORE = 0.30  # Low: LinkedIn aggressively blocks scrapers

    def __init__(self, settings, filters_config: dict) -> None:
        super().__init__(settings, filters_config)
        self.logger.warning(
            "LinkedInJobsSource is FRAGILE. LinkedIn actively blocks scrapers. "
            "Consider using the official LinkedIn Jobs API instead: "
            "https://developer.linkedin.com/product-catalog/jobs"
        )
        # LinkedIn requires longer delays to reduce blocking risk
        self.min_delay = max(self.min_delay, 3.0)
        self.max_delay = max(self.max_delay, 8.0)

    async def search(
        self, query: str, location: str = "Nederland", max_results: int = 50
    ) -> list[JobPosting]:
        """
        Search LinkedIn Jobs and return up to *max_results* postings.

        Note: LinkedIn aggressively detects and blocks automated access.
        This method returns an empty list when blocked rather than raising.
        """
        results: list[JobPosting] = []
        start = 0
        page_size = 25  # LinkedIn default

        while len(results) < max_results:
            params = {
                "keywords": query,
                "location": location,
                "sortBy": "DD",  # Date descending
                "start": start,
                "f_TPR": "r86400",  # Last 24 hours (reduces noise)
            }
            url = f"{_SEARCH_URL}?{urllib.parse.urlencode(params)}"

            try:
                resp = await self._rate_limited_request(url)
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                self.logger.warning("LinkedIn request failed: %s", exc)
                break

            if resp.status_code in _BLOCKING_STATUSES:
                self.logger.warning(
                    "LinkedIn returned %d — scraping is blocked. "
                    "Use the official API for reliable access. "
                    "Stopping LinkedIn search.",
                    resp.status_code,
                )
                break
            if resp.status_code != 200:
                self.logger.warning(
                    "LinkedIn returned unexpected status %d for %s",
                    resp.status_code,
                    url,
                )
                break

            page_jobs = self._parse_search_page(resp.text)
            if not page_jobs:
                self.logger.debug(
                    "No more LinkedIn results at offset %d", start
                )
                break

            results.extend(page_jobs)
            if len(page_jobs) < page_size:
                break
            start += page_size

        self.logger.info(
            "LinkedIn: found %d postings for query=%r location=%r",
            len(results),
            query,
            location,
        )
        return results[:max_results]

    def _parse_search_page(self, html: str) -> list[JobPosting]:
        postings: list[JobPosting] = []
        try:
            soup = BeautifulSoup(html, "lxml")

            # LinkedIn job cards — selectors subject to frequent change
            cards = (
                soup.select("li[class*='jobs-search__results-list'] > div")
                or soup.select("div[class*='base-card']")
                or soup.select("li[class*='result-card']")
                or soup.select("div[data-entity-urn*='jobPosting']")
                or soup.select("li.jobs-search-results__list-item")
            )
            self.logger.debug("LinkedIn: found %d result cards", len(cards))

            for card in cards:
                try:
                    posting = self._parse_card(card)
                    if posting:
                        postings.append(posting)
                except Exception as exc:
                    self.logger.debug("LinkedIn card parse error (skipping): %s", exc)
        except Exception as exc:
            self.logger.warning("LinkedIn search page parse failed: %s", exc)
        return postings

    def _parse_card(self, card) -> Optional[JobPosting]:
        provenance: dict[str, str] = {}

        # ── Title + URL ───────────────────────────────────────────────────────
        link_el = (
            card.select_one("a[class*='base-card__full-link']")
            or card.select_one("h3 a")
            or card.select_one("a[href*='/jobs/view/']")
            or card.select_one("a[href*='linkedin.com/jobs']")
        )
        if not link_el:
            return None

        title_el = (
            card.select_one("h3[class*='base-search-card__title']")
            or card.select_one("h3[class*='job-title']")
            or card.select_one("h3")
            or link_el
        )
        title = normalize_whitespace(title_el.get_text())
        if not title:
            return None
        provenance["title"] = "from_listing"

        href = link_el.get("href", "")
        # Strip tracking parameters but keep the job ID path
        if "?" in href:
            href = href.split("?")[0]
        job_url = href if href.startswith("http") else _BASE_URL + href
        provenance["url"] = "from_listing"

        # ── Company ───────────────────────────────────────────────────────────
        company: Optional[str] = None
        co_el = (
            card.select_one("h4[class*='base-search-card__subtitle'] a")
            or card.select_one("[class*='company-name']")
            or card.select_one("a[class*='hidden-nested-link']")
        )
        if co_el:
            company = normalize_whitespace(co_el.get_text())
            provenance["company_name"] = "from_listing"

        # ── Location ──────────────────────────────────────────────────────────
        location: Optional[str] = None
        loc_el = (
            card.select_one("span[class*='job-search-card__location']")
            or card.select_one("[class*='location']")
        )
        if loc_el:
            location = normalize_whitespace(loc_el.get_text())
            provenance["location"] = "from_listing"

        # ── Date ──────────────────────────────────────────────────────────────
        date_raw: Optional[str] = None
        date_el = (
            card.select_one("time[class*='job-search-card__listdate']")
            or card.select_one("time")
        )
        if date_el:
            date_raw = date_el.get("datetime") or normalize_whitespace(date_el.get_text())

        # ── Employment & remote type (from metadata badges) ───────────────────
        meta_el = card.select_one("[class*='metadata']") or card.select_one("[class*='badge']")
        meta_text = normalize_whitespace(meta_el.get_text()) if meta_el else ""
        combined = " ".join(filter(None, [title, location, meta_text]))
        emp_type = _infer_employment_type(combined)
        remote_type = _infer_remote_type(combined)
        if emp_type != EmploymentType.UNKNOWN:
            provenance["employment_type"] = "heuristically_inferred"
        if remote_type != RemoteType.UNKNOWN:
            provenance["remote_type"] = "heuristically_inferred"

        posting_date = parse_date(date_raw) if date_raw else None
        if posting_date:
            provenance["posting_date"] = "from_listing"

        source_job_id = _make_job_id(job_url)

        return JobPosting(
            source=self.SOURCE_NAME,
            source_job_id=source_job_id,
            url=job_url,
            title=title,
            company_name=company,
            location=location,
            employment_type=emp_type,
            full_time_boolean=(emp_type == EmploymentType.FULLTIME),
            remote_type=remote_type,
            posting_date=posting_date,
            field_provenance=provenance,
        )

    async def parse_listing(self, url: str) -> Optional[JobPosting]:
        """
        Fetch and parse a single LinkedIn job detail page.

        LinkedIn frequently blocks detail page requests. Returns None when blocked.
        """
        try:
            resp = await self._rate_limited_request(url)
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            self.logger.warning("LinkedIn listing fetch failed %s: %s", url, exc)
            return None

        if resp.status_code in _BLOCKING_STATUSES:
            self.logger.warning(
                "LinkedIn blocked detail page %s (status %d). "
                "Use the official LinkedIn Jobs API for reliable access.",
                url,
                resp.status_code,
            )
            return None
        if resp.status_code != 200:
            self.logger.debug(
                "LinkedIn unexpected status %d for %s", resp.status_code, url
            )
            return None

        try:
            return self._parse_detail_page(resp.text, url)
        except Exception as exc:
            self.logger.warning("LinkedIn detail parse error for %s: %s", url, exc)
            return None

    def _parse_detail_page(self, html: str, url: str) -> Optional[JobPosting]:
        """Parse a LinkedIn job detail page."""
        provenance: dict[str, str] = {}
        soup = BeautifulSoup(html, "lxml")

        # ── Title ─────────────────────────────────────────────────────────────
        title_el = (
            soup.select_one("h1[class*='top-card-layout__title']")
            or soup.select_one("h1[class*='job-title']")
            or soup.select_one("h1")
        )
        if not title_el:
            return None
        title = normalize_whitespace(title_el.get_text())
        provenance["title"] = "from_listing"

        # ── Company ───────────────────────────────────────────────────────────
        company: Optional[str] = None
        co_el = (
            soup.select_one("a[class*='topcard__org-name-link']")
            or soup.select_one("[class*='company-name']")
            or soup.select_one("span[class*='topcard__flavor']")
        )
        if co_el:
            company = normalize_whitespace(co_el.get_text())
            provenance["company_name"] = "from_listing"

        # ── Location ──────────────────────────────────────────────────────────
        location: Optional[str] = None
        loc_el = (
            soup.select_one("span[class*='topcard__flavor--bullet']")
            or soup.select_one("[class*='location']")
        )
        if loc_el:
            location = normalize_whitespace(loc_el.get_text())
            provenance["location"] = "from_listing"

        # ── Description ───────────────────────────────────────────────────────
        desc_raw: Optional[str] = None
        desc_el = (
            soup.select_one("div[class*='description__text']")
            or soup.select_one("section[class*='description']")
        )
        if desc_el:
            desc_raw = str(desc_el)
            provenance["description_raw"] = "from_listing"

        desc_clean = clean_html(desc_raw) if desc_raw else None

        # ── Salary ────────────────────────────────────────────────────────────
        salary_raw: Optional[str] = None
        sal_el = soup.select_one("[class*='salary']") or soup.select_one("[class*='compensation']")
        if sal_el:
            salary_raw = normalize_whitespace(sal_el.get_text())
            provenance["salary_raw"] = "from_listing"

        sal_min = sal_max = None
        sal_conf = 0.0
        sal_currency = "EUR"
        has_salary = False
        if salary_raw:
            parsed_sal = parse_salary(
                salary_raw,
                hourly_to_monthly_hours=getattr(self.settings, "HOURLY_TO_MONTHLY_HOURS", 160),
            )
            sal_min = parsed_sal.min_monthly
            sal_max = parsed_sal.max_monthly
            sal_conf = parsed_sal.confidence
            sal_currency = parsed_sal.currency
            has_salary = bool(sal_min or sal_max)

        # ── Employment & remote type ───────────────────────────────────────────
        criteria_items = soup.select("li[class*='job-criteria__item']")
        criteria_text = " ".join(
            normalize_whitespace(el.get_text()) for el in criteria_items
        )
        full_text = " ".join(filter(None, [title, location, criteria_text, desc_clean]))
        emp_type = _infer_employment_type(full_text)
        remote_type = _infer_remote_type(full_text)

        # ── Date ──────────────────────────────────────────────────────────────
        date_raw: Optional[str] = None
        date_el = soup.select_one("time[class*='posted-time-ago']") or soup.select_one("time")
        if date_el:
            date_raw = date_el.get("datetime") or normalize_whitespace(date_el.get_text())

        posting_date = parse_date(date_raw) if date_raw else None
        source_job_id = _make_job_id(url)

        return JobPosting(
            source=self.SOURCE_NAME,
            source_job_id=source_job_id,
            url=url,
            title=title,
            company_name=company,
            location=location,
            employment_type=emp_type,
            full_time_boolean=(emp_type == EmploymentType.FULLTIME),
            salary_min_monthly=sal_min,
            salary_max_monthly=sal_max,
            salary_currency=sal_currency,
            salary_raw=salary_raw,
            salary_confidence=sal_conf,
            has_salary=has_salary,
            remote_type=remote_type,
            description_raw=desc_raw,
            description_clean=desc_clean,
            posting_date=posting_date,
            field_provenance=provenance,
        )
