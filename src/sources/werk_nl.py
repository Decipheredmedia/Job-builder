"""
Werk.nl (UWV government job platform) source adapter.

Werk.nl is operated by the Dutch government (UWV) and is generally more
reliable and less aggressive about blocking scrapers than commercial boards.

Search endpoint: https://www.werk.nl/werkzoekenden/vacature-zoeken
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

_BASE_URL = "https://www.werk.nl"
_SEARCH_URL = "https://www.werk.nl/werkzoekenden/vacature-zoeken"

_EMPLOYMENT_MAP: dict[str, EmploymentType] = {
    "voltijd": EmploymentType.FULLTIME,
    "fulltime": EmploymentType.FULLTIME,
    "full-time": EmploymentType.FULLTIME,
    "deeltijd": EmploymentType.PARTTIME,
    "parttime": EmploymentType.PARTTIME,
    "part-time": EmploymentType.PARTTIME,
    "freelance": EmploymentType.FREELANCE,
    "zzp": EmploymentType.FREELANCE,
    "tijdelijk": EmploymentType.TEMPORARY,
    "uitzendbureau": EmploymentType.TEMPORARY,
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

# Province lookup for Dutch location strings
_PROVINCE_PATTERNS: dict[str, str] = {
    "amsterdam": "Noord-Holland",
    "rotterdam": "Zuid-Holland",
    "den haag": "Zuid-Holland",
    "'s-gravenhage": "Zuid-Holland",
    "utrecht": "Utrecht",
    "eindhoven": "Noord-Brabant",
    "groningen": "Groningen",
    "tilburg": "Noord-Brabant",
    "almere": "Flevoland",
    "breda": "Noord-Brabant",
    "nijmegen": "Gelderland",
    "arnhem": "Gelderland",
    "haarlem": "Noord-Holland",
    "enschede": "Overijssel",
    "apeldoorn": "Gelderland",
    "zwolle": "Overijssel",
    "maastricht": "Limburg",
    "leiden": "Zuid-Holland",
    "dordrecht": "Zuid-Holland",
    "zoetermeer": "Zuid-Holland",
    "amersfoort": "Utrecht",
    "delft": "Zuid-Holland",
    "deventer": "Overijssel",
    "alkmaar": "Noord-Holland",
    "venlo": "Limburg",
    "leeuwarden": "Friesland",
    "middelburg": "Zeeland",
    "den bosch": "Noord-Brabant",
    "'s-hertogenbosch": "Noord-Brabant",
}


def _make_job_id(url: str) -> str:
    """Derive a deterministic ID from the vacancy URL."""
    # Werk.nl vacancy URLs contain a UUID or numeric ID
    m = re.search(r"/vacature(?:s)?/([a-f0-9\-]{8,}|\d{5,})", url, re.IGNORECASE)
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


def _infer_province(location: str) -> Optional[str]:
    """Heuristically derive Dutch province from a location string."""
    if not location:
        return None
    lower = location.lower()
    for city, province in _PROVINCE_PATTERNS.items():
        if city in lower:
            return province
    return None


class WerkNLSource(BaseSource):
    """Adapter for werk.nl (UWV government job platform)."""

    SOURCE_NAME = "werk_nl"
    RELIABILITY_SCORE = 0.80

    async def search(
        self, query: str, location: str = "Nederland", max_results: int = 50
    ) -> list[JobPosting]:
        """Search Werk.nl and return up to *max_results* postings."""
        results: list[JobPosting] = []
        page = 1

        while len(results) < max_results:
            params: dict = {
                "zoekterm": query,
                "woonplaats": location,
                "pagina": page,
            }
            url = f"{_SEARCH_URL}?{urllib.parse.urlencode(params)}"
            try:
                resp = await self._rate_limited_request(url)
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                self.logger.warning("Werk.nl request failed: %s", exc)
                break

            if resp.status_code in (403, 429):
                self.logger.warning(
                    "Werk.nl returned %d — rate limited or blocked.", resp.status_code
                )
                break
            if resp.status_code != 200:
                self.logger.warning(
                    "Werk.nl returned unexpected status %d for %s", resp.status_code, url
                )
                break

            page_jobs = self._parse_search_page(resp.text)
            if not page_jobs:
                self.logger.debug("No more results on Werk.nl page %d", page)
                break

            results.extend(page_jobs)
            page += 1

        self.logger.info(
            "Werk.nl: found %d postings for query=%r location=%r",
            len(results),
            query,
            location,
        )
        return results[:max_results]

    def _parse_search_page(self, html: str) -> list[JobPosting]:
        postings: list[JobPosting] = []
        try:
            soup = BeautifulSoup(html, "lxml")

            # Werk.nl uses server-rendered or SPA HTML; try multiple selectors
            cards = (
                soup.select("article[class*='vacancy']")
                or soup.select("div[class*='vacancy-card']")
                or soup.select("li[class*='vacancy']")
                or soup.select("div[class*='job-result']")
                or soup.select("div[data-vacancy-id]")
            )
            self.logger.debug("Werk.nl: found %d result cards", len(cards))

            for card in cards:
                try:
                    posting = self._parse_card(card)
                    if posting:
                        postings.append(posting)
                except Exception as exc:
                    self.logger.debug("Werk.nl card parse error (skipping): %s", exc)
        except Exception as exc:
            self.logger.warning("Werk.nl search page parse failed: %s", exc)
        return postings

    def _parse_card(self, card) -> Optional[JobPosting]:
        provenance: dict[str, str] = {}

        # ── Title + URL ───────────────────────────────────────────────────────
        link_el = (
            card.select_one("a[class*='title']")
            or card.select_one("h2 a")
            or card.select_one("h3 a")
            or card.select_one("a[href*='vacature']")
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
            or card.select_one("[class*='werkgever']")
        )
        if co_el:
            company = normalize_whitespace(co_el.get_text())
            provenance["company_name"] = "from_listing"

        # ── Location ──────────────────────────────────────────────────────────
        location: Optional[str] = None
        loc_el = (
            card.select_one("[class*='location']")
            or card.select_one("[class*='place']")
            or card.select_one("[class*='woonplaats']")
        )
        if loc_el:
            location = normalize_whitespace(loc_el.get_text())
            provenance["location"] = "from_listing"

        province = _infer_province(location) if location else None
        if province:
            provenance["province"] = "heuristically_inferred"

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
        date_el = card.select_one("time") or card.select_one("[class*='date']")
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

        # ── Employment type (also check dedicated meta fields on Werk.nl) ──────
        type_el = card.select_one("[class*='dienstverband']") or card.select_one("[class*='employment-type']")
        type_text = normalize_whitespace(type_el.get_text()) if type_el else ""
        combined = " ".join(filter(None, [title, location, type_text, snippet]))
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
            province=province,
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
        """Fetch and parse a single Werk.nl vacancy page."""
        try:
            resp = await self._rate_limited_request(url)
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            self.logger.warning("Werk.nl listing fetch failed %s: %s", url, exc)
            return None

        if resp.status_code in (403, 429):
            self.logger.warning("Werk.nl blocked listing %s (%d)", url, resp.status_code)
            return None
        if resp.status_code != 200:
            self.logger.debug("Werk.nl unexpected status %d for %s", resp.status_code, url)
            return None

        try:
            return self._parse_detail_page(resp.text, url)
        except Exception as exc:
            self.logger.warning("Werk.nl detail parse error for %s: %s", url, exc)
            return None

    def _parse_detail_page(self, html: str, url: str) -> Optional[JobPosting]:
        """Parse a full Werk.nl vacancy page."""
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
            or soup.select_one("[class*='werkgever']")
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
            or soup.select_one("[class*='woonplaats']")
        )
        if loc_el:
            location = normalize_whitespace(loc_el.get_text())
            provenance["location"] = "from_listing"

        province = _infer_province(location) if location else None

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
            province=province,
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
