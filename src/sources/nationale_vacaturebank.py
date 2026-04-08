"""
Nationale Vacaturebank (nationalevacaturebank.nl) source adapter.

One of the largest Dutch job boards. Scrapes public search results and
individual vacancy pages.

Graceful failure: returns an empty list on any blocking or parse error.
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

_BASE_URL = "https://www.nationalevacaturebank.nl"
_SEARCH_URL = "https://www.nationalevacaturebank.nl/vacature/zoeken"

_EMPLOYMENT_MAP: dict[str, EmploymentType] = {
    "voltijd": EmploymentType.FULLTIME,
    "full-time": EmploymentType.FULLTIME,
    "fulltime": EmploymentType.FULLTIME,
    "deeltijd": EmploymentType.PARTTIME,
    "part-time": EmploymentType.PARTTIME,
    "parttime": EmploymentType.PARTTIME,
    "freelance": EmploymentType.FREELANCE,
    "zzp": EmploymentType.FREELANCE,
    "tijdelijk": EmploymentType.TEMPORARY,
    "interim": EmploymentType.TEMPORARY,
    "temporary": EmploymentType.TEMPORARY,
}

_REMOTE_MAP: dict[str, RemoteType] = {
    "remote": RemoteType.REMOTE,
    "thuis": RemoteType.REMOTE,
    "thuiswerken": RemoteType.REMOTE,
    "hybride": RemoteType.HYBRID,
    "hybrid": RemoteType.HYBRID,
    "op locatie": RemoteType.ONSITE,
    "onsite": RemoteType.ONSITE,
}


def _make_job_id(url: str) -> str:
    """Derive a deterministic ID from the vacancy URL."""
    # NVB URLs contain a numeric vacancy ID: /vacature/12345/...
    m = re.search(r"/vacature/(\d+)", url)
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


def _safe_text(el, selector: str) -> Optional[str]:
    try:
        found = el.select_one(selector)
        return normalize_whitespace(found.get_text()) if found else None
    except Exception:
        return None


class NationaleVacaturebankSource(BaseSource):
    """Adapter for nationalevacaturebank.nl."""

    SOURCE_NAME = "nationale_vacaturebank"
    RELIABILITY_SCORE = 0.75

    async def search(
        self, query: str, location: str = "Nederland", max_results: int = 50
    ) -> list[JobPosting]:
        """Search NVB and return up to *max_results* postings."""
        results: list[JobPosting] = []
        page = 1

        while len(results) < max_results:
            params: dict = {"query": query, "location": location, "page": page}
            url = f"{_SEARCH_URL}?{urllib.parse.urlencode(params)}"
            try:
                resp = await self._rate_limited_request(url)
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                self.logger.warning("NVB request failed: %s", exc)
                break

            if resp.status_code in (403, 429):
                self.logger.warning(
                    "Nationale Vacaturebank returned %d — likely blocked.", resp.status_code
                )
                break
            if resp.status_code != 200:
                self.logger.warning(
                    "NVB returned unexpected status %d for %s", resp.status_code, url
                )
                break

            page_jobs = self._parse_search_page(resp.text)
            if not page_jobs:
                self.logger.debug("No more results on NVB page %d", page)
                break

            results.extend(page_jobs)
            page += 1

        self.logger.info(
            "Nationale Vacaturebank: found %d postings for query=%r location=%r",
            len(results),
            query,
            location,
        )
        return results[:max_results]

    def _parse_search_page(self, html: str) -> list[JobPosting]:
        postings: list[JobPosting] = []
        try:
            soup = BeautifulSoup(html, "lxml")

            # Primary card selector — wrapped so selector drift is graceful
            cards = (
                soup.select("article.job-card")
                or soup.select("div[class*='vacancy-card']")
                or soup.select("div[class*='job-card']")
                or soup.select("li[class*='vacancy']")
                or soup.select("article[class*='vacancy']")
            )
            self.logger.debug("NVB: found %d cards", len(cards))

            for card in cards:
                try:
                    posting = self._parse_card(card)
                    if posting:
                        postings.append(posting)
                except Exception as exc:
                    self.logger.debug("NVB card parse error (skipping): %s", exc)
        except Exception as exc:
            self.logger.warning("NVB search page parse failed: %s", exc)
        return postings

    def _parse_card(self, card) -> Optional[JobPosting]:
        provenance: dict[str, str] = {}

        # ── Title + URL ───────────────────────────────────────────────────────
        link_el = (
            card.select_one("a[class*='title']")
            or card.select_one("h2 a")
            or card.select_one("h3 a")
            or card.select_one("a[href*='/vacature/']")
        )
        if not link_el:
            return None

        title = normalize_whitespace(link_el.get_text())
        if not title:
            return None
        provenance["title"] = "from_listing"

        href = link_el.get("href", "")
        if href and not href.startswith("http"):
            href = _BASE_URL + href
        job_url = href
        provenance["url"] = "from_listing"

        # ── Company ───────────────────────────────────────────────────────────
        company: Optional[str] = None
        co_el = (
            card.select_one("[class*='company']")
            or card.select_one("[class*='employer']")
            or card.select_one("span[class*='org']")
        )
        if co_el:
            company = normalize_whitespace(co_el.get_text())
            provenance["company_name"] = "from_listing"

        # ── Location ──────────────────────────────────────────────────────────
        location: Optional[str] = None
        loc_el = (
            card.select_one("[class*='location']")
            or card.select_one("[class*='city']")
            or card.select_one("[class*='place']")
        )
        if loc_el:
            location = normalize_whitespace(loc_el.get_text())
            provenance["location"] = "from_listing"

        # ── Salary ────────────────────────────────────────────────────────────
        salary_raw: Optional[str] = None
        sal_el = (
            card.select_one("[class*='salary']")
            or card.select_one("[class*='salaris']")
        )
        if sal_el:
            salary_raw = normalize_whitespace(sal_el.get_text())
            provenance["salary_raw"] = "from_listing"

        # ── Date ──────────────────────────────────────────────────────────────
        date_raw: Optional[str] = None
        date_el = (
            card.select_one("time")
            or card.select_one("[class*='date']")
            or card.select_one("[class*='datum']")
        )
        if date_el:
            date_raw = date_el.get("datetime") or normalize_whitespace(date_el.get_text())

        # ── Snippet ───────────────────────────────────────────────────────────
        snippet: Optional[str] = None
        snip_el = (
            card.select_one("[class*='description']")
            or card.select_one("[class*='omschrijving']")
            or card.select_one("p[class*='text']")
        )
        if snip_el:
            snippet = clean_html(str(snip_el))
            provenance["description_clean"] = "from_listing"

        # ── Employment & remote type ───────────────────────────────────────────
        combined = " ".join(filter(None, [title, location, snippet]))
        emp_type = _infer_employment_type(combined)
        remote_type = _infer_remote_type(combined)
        if emp_type != EmploymentType.UNKNOWN:
            provenance["employment_type"] = "heuristically_inferred"
        if remote_type != RemoteType.UNKNOWN:
            provenance["remote_type"] = "heuristically_inferred"

        # ── Salary parsing ─────────────────────────────────────────────────────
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
            if has_salary:
                provenance["salary_min_monthly"] = "from_listing"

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
        """Fetch and parse a single NVB vacancy page."""
        try:
            resp = await self._rate_limited_request(url)
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            self.logger.warning("NVB listing fetch failed %s: %s", url, exc)
            return None

        if resp.status_code in (403, 429):
            self.logger.warning("NVB blocked listing %s (%d)", url, resp.status_code)
            return None
        if resp.status_code != 200:
            self.logger.debug("NVB unexpected status %d for %s", resp.status_code, url)
            return None

        try:
            return self._parse_detail_page(resp.text, url)
        except Exception as exc:
            self.logger.warning("NVB detail parse error for %s: %s", url, exc)
            return None

    def _parse_detail_page(self, html: str, url: str) -> Optional[JobPosting]:
        """Parse a full NVB vacancy page."""
        provenance: dict[str, str] = {}
        soup = BeautifulSoup(html, "lxml")

        # ── Title ─────────────────────────────────────────────────────────────
        title_el = (
            soup.select_one("h1[class*='vacancy-title']")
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
            soup.select_one("[class*='company-name']")
            or soup.select_one("[class*='employer-name']")
            or soup.select_one("[itemprop='hiringOrganization'] [itemprop='name']")
        )
        if co_el:
            company = normalize_whitespace(co_el.get_text())
            provenance["company_name"] = "from_listing"

        # ── Location ──────────────────────────────────────────────────────────
        location: Optional[str] = None
        loc_el = (
            soup.select_one("[class*='location']")
            or soup.select_one("[itemprop='jobLocation']")
        )
        if loc_el:
            location = normalize_whitespace(loc_el.get_text())
            provenance["location"] = "from_listing"

        # ── Salary ────────────────────────────────────────────────────────────
        salary_raw: Optional[str] = None
        sal_el = (
            soup.select_one("[class*='salary']")
            or soup.select_one("[itemprop='baseSalary']")
        )
        if sal_el:
            salary_raw = normalize_whitespace(sal_el.get_text())
            provenance["salary_raw"] = "from_listing"

        # ── Description ───────────────────────────────────────────────────────
        desc_raw: Optional[str] = None
        desc_el = (
            soup.select_one("div[class*='vacancy-description']")
            or soup.select_one("div[class*='job-description']")
            or soup.select_one("[itemprop='description']")
        )
        if desc_el:
            desc_raw = str(desc_el)
            provenance["description_raw"] = "from_listing"

        desc_clean = clean_html(desc_raw) if desc_raw else None

        # ── Date ──────────────────────────────────────────────────────────────
        date_raw: Optional[str] = None
        date_el = soup.select_one("time") or soup.select_one("[class*='date']")
        if date_el:
            date_raw = date_el.get("datetime") or normalize_whitespace(date_el.get_text())

        full_text = " ".join(filter(None, [title, location, desc_clean]))
        emp_type = _infer_employment_type(full_text)
        remote_type = _infer_remote_type(full_text)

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
