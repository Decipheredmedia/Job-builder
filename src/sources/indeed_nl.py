"""
Indeed Netherlands (nl.indeed.com) source adapter.

Scrapes the public search results page and individual job detail pages.

NOTE: Indeed may rate-limit or block scrapers. This adapter handles 403/429
responses gracefully by returning an empty list and logging a warning.
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse
from typing import Optional
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from config.settings import get_settings
from src.models.job_posting import EmploymentType, JobPosting, RemoteType
from src.sources.base_source import BaseSource
from src.utils.date_parser import parse_date
from src.utils.logger import get_logger
from src.utils.salary_parser import parse_salary
from src.utils.text import clean_html, normalize_whitespace

logger = get_logger(__name__)

_BASE_URL = "https://nl.indeed.com"
_SEARCH_URL = "https://nl.indeed.com/jobs"
_ROBOTS_URL = "https://nl.indeed.com/robots.txt"

# Indeed injects job data in the page; these selectors are best-effort and
# wrapped in try/except so selector drift degrades gracefully.
_CARD_SELECTORS = [
    "div.job_seen_beacon",
    "div.jobsearch-SerpJobCard",
    "div[class*='cardOutline']",
    "div[data-jk]",
    "li[class*='css-']",
]

_EMPLOYMENT_KEYWORDS: dict[str, EmploymentType] = {
    "fulltime": EmploymentType.FULLTIME,
    "full-time": EmploymentType.FULLTIME,
    "voltijd": EmploymentType.FULLTIME,
    "parttime": EmploymentType.PARTTIME,
    "part-time": EmploymentType.PARTTIME,
    "deeltijd": EmploymentType.PARTTIME,
    "freelance": EmploymentType.FREELANCE,
    "zzp": EmploymentType.FREELANCE,
    "tijdelijk": EmploymentType.TEMPORARY,
    "temporary": EmploymentType.TEMPORARY,
    "interim": EmploymentType.TEMPORARY,
}

_REMOTE_KEYWORDS: dict[str, RemoteType] = {
    "thuis": RemoteType.REMOTE,
    "remote": RemoteType.REMOTE,
    "hybride": RemoteType.HYBRID,
    "hybrid": RemoteType.HYBRID,
    "thuiswerken": RemoteType.REMOTE,
    "op locatie": RemoteType.ONSITE,
    "onsite": RemoteType.ONSITE,
}


def _make_job_id(url: str) -> str:
    """Derive a deterministic source_job_id from the job URL."""
    # Indeed uses a `jk` query parameter as the canonical job key
    parsed = urllib.parse.urlparse(url)
    params = urllib.parse.parse_qs(parsed.query)
    if "jk" in params:
        return params["jk"][0]
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def _infer_employment_type(text: str) -> EmploymentType:
    lower = text.lower()
    for kw, emp_type in _EMPLOYMENT_KEYWORDS.items():
        if kw in lower:
            return emp_type
    return EmploymentType.UNKNOWN


def _infer_remote_type(text: str) -> RemoteType:
    lower = text.lower()
    for kw, remote in _REMOTE_KEYWORDS.items():
        if kw in lower:
            return remote
    return RemoteType.UNKNOWN


def _find_cards(soup: BeautifulSoup) -> list:
    """Try multiple selectors to locate job cards robustly."""
    for selector in _CARD_SELECTORS:
        cards = soup.select(selector)
        if cards:
            return cards
    return []


def _safe_text(element, selector: str) -> Optional[str]:
    """Extract text from first matching selector, or None."""
    try:
        el = element.select_one(selector)
        return normalize_whitespace(el.get_text()) if el else None
    except Exception:
        return None


class IndeedNLSource(BaseSource):
    """Adapter for nl.indeed.com job search."""

    SOURCE_NAME = "indeed_nl"
    RELIABILITY_SCORE = 0.70

    _robots_checked: bool = False
    _robots_allowed: bool = True

    async def _check_robots(self) -> bool:
        """Return True if scraping is permitted by robots.txt."""
        try:
            resp = await self._rate_limited_request(_ROBOTS_URL)
            rp = RobotFileParser()
            rp.parse(resp.text.splitlines())
            allowed = rp.can_fetch("*", _SEARCH_URL)
            if not allowed:
                self.logger.warning(
                    "indeed.nl robots.txt disallows scraping %s", _SEARCH_URL
                )
            return allowed
        except Exception as exc:
            self.logger.debug("robots.txt check failed (%s), proceeding", exc)
            return True

    async def search(
        self, query: str, location: str = "Nederland", max_results: int = 50
    ) -> list[JobPosting]:
        """Search Indeed NL and return up to *max_results* postings."""
        if not self._robots_checked:
            self._robots_allowed = await self._check_robots()
            self._robots_checked = True

        if not self._robots_allowed:
            self.logger.warning(
                "Skipping Indeed NL scrape — robots.txt disallows it"
            )
            return []

        results: list[JobPosting] = []
        start = 0
        page_size = 10  # Indeed default

        while len(results) < max_results:
            params = {
                "q": query,
                "l": location,
                "sort": "date",
                "start": start,
                "lang": "nl",
            }
            url = f"{_SEARCH_URL}?{urllib.parse.urlencode(params)}"
            try:
                resp = await self._rate_limited_request(url)
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                self.logger.warning("Indeed NL request failed: %s", exc)
                break

            if resp.status_code in (403, 429):
                self.logger.warning(
                    "Indeed NL returned %d — likely blocked. Stopping.", resp.status_code
                )
                break
            if resp.status_code != 200:
                self.logger.warning(
                    "Indeed NL returned unexpected status %d for %s",
                    resp.status_code,
                    url,
                )
                break

            page_jobs = self._parse_search_page(resp.text, base_url=_BASE_URL)
            if not page_jobs:
                self.logger.debug("No more results on page starting at %d", start)
                break

            results.extend(page_jobs)
            if len(page_jobs) < page_size:
                break  # Last page
            start += page_size

        self.logger.info(
            "Indeed NL: found %d postings for query=%r location=%r",
            len(results),
            query,
            location,
        )
        return results[:max_results]

    def _parse_search_page(self, html: str, base_url: str) -> list[JobPosting]:
        """Parse a search results page and return a list of :class:`JobPosting`."""
        postings: list[JobPosting] = []
        try:
            soup = BeautifulSoup(html, "lxml")
            cards = _find_cards(soup)
            self.logger.debug("Found %d job cards on page", len(cards))

            for card in cards:
                try:
                    posting = self._parse_card(card, base_url)
                    if posting:
                        postings.append(posting)
                except Exception as exc:
                    self.logger.debug("Card parse error (skipping): %s", exc)
        except Exception as exc:
            self.logger.warning("Search page parse failed: %s", exc)
        return postings

    def _parse_card(self, card, base_url: str) -> Optional[JobPosting]:
        """Extract a :class:`JobPosting` from a single result card."""
        provenance: dict[str, str] = {}

        # ── Title ────────────────────────────────────────────────────────────
        title: Optional[str] = None
        title_el = (
            card.select_one("h2.jobTitle a")
            or card.select_one("h2[class*='jobTitle'] a")
            or card.select_one("a[data-jk]")
            or card.select_one("h2 a")
        )
        if title_el:
            title = normalize_whitespace(title_el.get_text())
            provenance["title"] = "from_listing"
        else:
            return None  # Title is mandatory

        # ── URL ──────────────────────────────────────────────────────────────
        href = None
        if title_el and title_el.name == "a":
            href = title_el.get("href", "")
        if not href:
            link = card.select_one("a[href*='/rc/clk']") or card.select_one("a[href*='/pagead/clk']")
            if link:
                href = link.get("href", "")

        if href and not href.startswith("http"):
            href = base_url + href
        job_url = href or ""
        provenance["url"] = "from_listing"

        # ── Company ──────────────────────────────────────────────────────────
        company: Optional[str] = None
        company_el = (
            card.select_one("span[data-testid='company-name']")
            or card.select_one("span.companyName")
            or card.select_one("[class*='companyName']")
        )
        if company_el:
            company = normalize_whitespace(company_el.get_text())
            provenance["company_name"] = "from_listing"

        # ── Location ─────────────────────────────────────────────────────────
        location: Optional[str] = None
        loc_el = (
            card.select_one("div[data-testid='text-location']")
            or card.select_one("div.companyLocation")
            or card.select_one("[class*='companyLocation']")
        )
        if loc_el:
            location = normalize_whitespace(loc_el.get_text())
            provenance["location"] = "from_listing"

        # ── Salary ───────────────────────────────────────────────────────────
        salary_raw: Optional[str] = None
        sal_el = (
            card.select_one("div.metadata.salary-snippet-container")
            or card.select_one("[class*='salary']")
            or card.select_one("[data-testid*='salary']")
        )
        if sal_el:
            salary_raw = normalize_whitespace(sal_el.get_text())
            provenance["salary_raw"] = "from_listing"

        # ── Date ─────────────────────────────────────────────────────────────
        date_raw: Optional[str] = None
        date_el = (
            card.select_one("span[class*='date']")
            or card.select_one("span.date")
            or card.select_one("[data-testid*='myJobsStateDate']")
        )
        if date_el:
            date_raw = normalize_whitespace(date_el.get_text())

        # ── Snippet ──────────────────────────────────────────────────────────
        snippet: Optional[str] = None
        snip_el = (
            card.select_one("div.job-snippet")
            or card.select_one("[class*='job-snippet']")
            or card.select_one("ul[class*='css-']")
        )
        if snip_el:
            snippet = clean_html(str(snip_el))
            provenance["description_clean"] = "from_listing"

        # ── Employment type ──────────────────────────────────────────────────
        combined_text = " ".join(filter(None, [title, location, snippet]))
        emp_type = _infer_employment_type(combined_text)
        if emp_type != EmploymentType.UNKNOWN:
            provenance["employment_type"] = "heuristically_inferred"

        remote_type = _infer_remote_type(combined_text)
        if remote_type != RemoteType.UNKNOWN:
            provenance["remote_type"] = "heuristically_inferred"

        # ── Salary parsing ───────────────────────────────────────────────────
        sal_min = sal_max = None
        sal_conf = 0.0
        sal_currency = "EUR"
        has_salary = False
        if salary_raw:
            parsed_sal = parse_salary(
                salary_raw,
                hourly_to_monthly_hours=getattr(
                    self.settings, "HOURLY_TO_MONTHLY_HOURS", 160
                ),
            )
            sal_min = parsed_sal.min_monthly
            sal_max = parsed_sal.max_monthly
            sal_conf = parsed_sal.confidence
            sal_currency = parsed_sal.currency
            has_salary = bool(sal_min or sal_max)
            if has_salary:
                provenance["salary_min_monthly"] = "from_listing"
                provenance["salary_max_monthly"] = "from_listing"

        # ── Posting date ─────────────────────────────────────────────────────
        posting_date = parse_date(date_raw) if date_raw else None
        if posting_date:
            provenance["posting_date"] = "from_listing"

        source_job_id = _make_job_id(job_url) if job_url else hashlib.sha1(title.encode()).hexdigest()[:16]

        return JobPosting(
            source=self.SOURCE_NAME,
            source_job_id=source_job_id,
            url=job_url,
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
            description_clean=snippet,
            posting_date=posting_date,
            field_provenance=provenance,
        )

    async def parse_listing(self, url: str) -> Optional[JobPosting]:
        """Fetch the full job detail page and return an enriched :class:`JobPosting`."""
        try:
            resp = await self._rate_limited_request(url)
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            self.logger.warning("Failed to fetch listing %s: %s", url, exc)
            return None

        if resp.status_code in (403, 429):
            self.logger.warning("Indeed blocked detail page %s (%d)", url, resp.status_code)
            return None
        if resp.status_code != 200:
            self.logger.debug("Unexpected status %d for %s", resp.status_code, url)
            return None

        try:
            return self._parse_detail_page(resp.text, url)
        except Exception as exc:
            self.logger.warning("Detail page parse error for %s: %s", url, exc)
            return None

    def _parse_detail_page(self, html: str, url: str) -> Optional[JobPosting]:
        """Parse a job detail page into a :class:`JobPosting`."""
        provenance: dict[str, str] = {}
        soup = BeautifulSoup(html, "lxml")

        # ── Title ─────────────────────────────────────────────────────────────
        title_el = (
            soup.select_one("h1.jobsearch-JobInfoHeader-title")
            or soup.select_one("h1[class*='jobTitle']")
            or soup.select_one("h1")
        )
        if not title_el:
            return None
        title = normalize_whitespace(title_el.get_text())
        provenance["title"] = "from_listing"

        # ── Company ───────────────────────────────────────────────────────────
        company: Optional[str] = None
        co_el = (
            soup.select_one("div[data-company-name]")
            or soup.select_one("[class*='companyName']")
            or soup.select_one("div.jobsearch-InlineCompanyRating a")
        )
        if co_el:
            company = normalize_whitespace(co_el.get_text())
            provenance["company_name"] = "from_listing"

        # ── Location ──────────────────────────────────────────────────────────
        location: Optional[str] = None
        loc_el = (
            soup.select_one("div[data-testid='jobsearch-JobInfoHeader-companyLocation']")
            or soup.select_one("[class*='companyLocation']")
        )
        if loc_el:
            location = normalize_whitespace(loc_el.get_text())
            provenance["location"] = "from_listing"

        # ── Description ───────────────────────────────────────────────────────
        desc_raw: Optional[str] = None
        desc_el = (
            soup.select_one("div#jobDescriptionText")
            or soup.select_one("div[class*='jobDescription']")
            or soup.select_one("div.jobsearch-jobDescriptionText")
        )
        if desc_el:
            desc_raw = str(desc_el)
            provenance["description_raw"] = "from_listing"

        desc_clean = clean_html(desc_raw) if desc_raw else None
        if desc_clean:
            provenance["description_clean"] = "from_listing"

        # ── Salary ────────────────────────────────────────────────────────────
        salary_raw: Optional[str] = None
        sal_el = (
            soup.select_one("[class*='salary']")
            or soup.select_one("[id*='salaryInfoAndJobType']")
        )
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

        # ── Employment / remote types ──────────────────────────────────────────
        full_text = " ".join(filter(None, [title, location, desc_clean]))
        emp_type = _infer_employment_type(full_text)
        remote_type = _infer_remote_type(full_text)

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
            field_provenance=provenance,
        )
