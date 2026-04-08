"""
Validation helper functions for job postings.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

# ── NL province / city set (non-exhaustive fast-lookup) ──────────────────────

_NL_INDICATORS = frozenset([
    # Country names
    "nederland", "netherlands", "nl", "holland",
    # Provinces
    "groningen", "friesland", "drenthe", "overijssel", "flevoland",
    "gelderland", "utrecht", "noord-holland", "zuid-holland", "zeeland",
    "noord-brabant", "limburg",
    # Major cities
    "amsterdam", "rotterdam", "den haag", "'s-gravenhage", "utrecht",
    "eindhoven", "tilburg", "groningen", "almere", "breda", "nijmegen",
    "enschede", "haarlem", "arnhem", "zaanstad", "amersfoort", "apeldoorn",
    "s-hertogenbosch", "'s-hertogenbosch", "den bosch",
    "zwolle", "zoetermeer", "leiden", "maastricht", "dordrecht",
    "ede", "deventer", "delft", "alkmaar", "venlo", "leeuwarden",
    "emmen", "westland", "sittard", "helmond", "hilversum", "hengelo",
    # Common abbreviations
    "a'dam", "r'dam",
])

# Part-time indicator patterns
_PART_TIME_PATTERNS = [
    re.compile(r"\b(\d+)\s*[-–]\s*(\d+)\s*uur\b", re.IGNORECASE),
    re.compile(r"\b(\d+)\s*uur\s+per\s+week\b", re.IGNORECASE),
    re.compile(r"\bdeeltijd\b", re.IGNORECASE),
    re.compile(r"\bpart[\s-]?time\b", re.IGNORECASE),
    re.compile(r"\b(\d+)\s*h(?:rs?)?\s*/\s*w(?:eek)?\b", re.IGNORECASE),
]

_FULL_TIME_HOURS_RE = re.compile(
    r"\b(?:32|36|38|40)\s*[-–]\s*(?:36|38|40)\s*uur\b|\b40\s*uur\b",
    re.IGNORECASE,
)


def is_valid_url(url: str) -> bool:
    """Return True if *url* is a well-formed HTTP(S) URL."""
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url.strip())
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def is_netherlands_location(location: str) -> bool:
    """Return True if *location* string refers to a Dutch city / region.

    Uses a static keyword lookup and a Dutch postal-code pattern.
    """
    if not location:
        return False
    loc_lower = location.lower().strip()

    # Direct token match
    for token in re.split(r"[\s,;/]+", loc_lower):
        token = token.strip("().:-")
        if token in _NL_INDICATORS:
            return True

    # Dutch postal code: 4 digits + 2 letters (e.g. 1234 AB)
    if re.search(r"\b\d{4}\s?[A-Z]{2}\b", location, re.IGNORECASE):
        return True

    return False


def validate_salary_range(min_sal: float, max_sal: float) -> bool:
    """Return True when the salary range is logically consistent.

    Rules:
    - Both values must be positive.
    - *max_sal* must be ≥ *min_sal*.
    - Range must not be implausibly wide (max < 5× min).
    """
    if min_sal <= 0 or max_sal <= 0:
        return False
    if max_sal < min_sal:
        return False
    if max_sal > min_sal * 5:
        return False
    return True


def is_likely_part_time(text: str, employment_type: str = "") -> bool:
    """Heuristic check for part-time indicators.

    Returns True when the job description or employment-type label contains
    clear part-time signals (and *no* counter-indicating full-time signals).
    """
    combined = f"{employment_type} {text}".lower()

    # Explicit part-time keywords
    for pat in _PART_TIME_PATTERNS:
        m = pat.search(combined)
        if m:
            groups = m.groups()
            # Interpret "X - Y uur" where Y <= 32 as part-time
            if len(groups) == 2:
                try:
                    hi = int(groups[1])
                    if hi <= 32:
                        return True
                except (TypeError, ValueError):
                    pass
            else:
                return True

    # Explicit part-time label
    if re.search(r"\bdeeltijd\b|\bpart[\s-]?time\b", combined):
        return True

    # Counter-signal: explicitly 40 hours
    if _FULL_TIME_HOURS_RE.search(combined):
        return False
    if re.search(r"\bvoltijd\b|\bfull[\s-]?time\b|\b40\s*uur\b", combined):
        return False

    return False
