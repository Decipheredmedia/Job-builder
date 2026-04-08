"""
URL manipulation utilities for job scraping.
"""
from __future__ import annotations

from urllib.parse import (
    ParseResult,
    parse_qs,
    urlencode,
    urljoin,
    urlparse,
    urlunparse,
)


def normalize_url(url: str) -> str:
    """Normalise a URL for consistent storage and deduplication.

    Steps applied:
    1. Strip leading/trailing whitespace.
    2. Force scheme to lowercase.
    3. Force hostname to lowercase.
    4. Remove default port (80 for http, 443 for https).
    5. Remove URL fragment (#...).
    6. Remove common tracking query parameters.
    7. Sort remaining query parameters for canonical form.
    """
    if not url:
        return url

    url = url.strip()
    parsed: ParseResult = urlparse(url)

    scheme = parsed.scheme.lower()
    netloc = parsed.hostname or ""

    # Remove port if it's the default for the scheme
    port = parsed.port
    if port and not (
        (scheme == "http" and port == 80) or
        (scheme == "https" and port == 443)
    ):
        netloc = f"{netloc}:{port}"

    # Strip tracking / session parameters
    _STRIP_PARAMS = frozenset([
        "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
        "ref", "referrer", "source", "fbclid", "gclid", "msclkid",
        "mc_eid", "mc_cid", "yclid",
    ])
    qs = parse_qs(parsed.query, keep_blank_values=False)
    filtered_qs = {k: v for k, v in qs.items() if k.lower() not in _STRIP_PARAMS}
    # Sort for canonical form
    new_query = urlencode(
        sorted((k, v[0]) for k, v in filtered_qs.items())
    )

    normalised = urlunparse((
        scheme,
        netloc,
        parsed.path.rstrip("/") or "/",  # normalise trailing slash
        "",                               # params (rarely used)
        new_query,
        "",                               # fragment stripped
    ))
    return normalised


def extract_domain(url: str) -> str:
    """Return the hostname (domain) from *url*, lowercased.

    Returns an empty string if the URL cannot be parsed.

    Examples
    --------
    >>> extract_domain("https://www.indeed.nl/vacatures?q=python")
    'www.indeed.nl'
    """
    if not url:
        return ""
    try:
        return urlparse(url.strip()).hostname or ""
    except Exception:
        return ""


def build_search_url(base: str, params: dict[str, str | int | float]) -> str:
    """Build a URL by appending *params* as a query string to *base*.

    Existing query parameters in *base* are preserved and *params* are merged
    (values in *params* overwrite existing values for the same key).

    Parameters
    ----------
    base:
        The base URL (may already contain query parameters).
    params:
        Additional query parameters to append / overwrite.
    """
    parsed = urlparse(base)
    existing = parse_qs(parsed.query, keep_blank_values=False)
    # Flatten to single values
    merged: dict[str, str] = {k: v[0] for k, v in existing.items()}
    for k, v in params.items():
        merged[k] = str(v)

    new_query = urlencode(sorted(merged.items()))
    return urlunparse((
        parsed.scheme,
        parsed.netloc,
        parsed.path,
        "",
        new_query,
        "",
    ))


def is_same_job(url1: str, url2: str) -> bool:
    """Return True if *url1* and *url2* point to the same job posting.

    Normalises both URLs before comparison so that trivial differences (e.g.
    trailing slashes, UTM parameters, different schemes) are ignored.
    """
    if not url1 or not url2:
        return False
    return normalize_url(url1) == normalize_url(url2)
