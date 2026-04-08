"""
Date string parser for Dutch and English job-posting dates.

Handles:
- Relative : "3 dagen geleden", "gisteren", "vandaag", "2 hours ago"
- Dutch long: "15 januari 2024", "3 maart"
- English   : "Jan 15, 2024", "March 3", "15 January 2024"
- ISO 8601  : "2024-01-15", "2024-01-15T09:30:00"
- Numeric   : "15/01/2024", "01-15-2024"
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Optional


# ── Dutch month name mapping ──────────────────────────────────────────────────

_NL_MONTHS: dict[str, int] = {
    "januari": 1, "februari": 2, "maart": 3, "april": 4,
    "mei": 5, "juni": 6, "juli": 7, "augustus": 8,
    "september": 9, "oktober": 10, "november": 11, "december": 12,
    # English full names
    "january": 1, "february": 2, "march": 3,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "october": 10,
    # English abbreviations
    "jan": 1, "feb": 2, "mar": 3, "apr": 4,
    "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

# Dutch relative time units
_NL_UNITS: dict[str, str] = {
    "seconde": "seconds", "seconden": "seconds",
    "minuut": "minutes",  "minuten": "minutes",
    "uur": "hours",       "uren": "hours",
    "dag": "days",        "dagen": "days",
    "week": "weeks",      "weken": "weeks",
    "maand": "days",      "maanden": "days",   # approx 30 days
    "jaar": "days",       "jaren": "days",     # approx 365 days
    # English
    "second": "seconds",  "seconds": "seconds",
    "minute": "minutes",  "minutes": "minutes",
    "hour": "hours",      "hours": "hours",
    "day": "days",        "days": "days",
    "week": "weeks",      "weeks": "weeks",
    "month": "days",      "months": "days",
    "year": "days",       "years": "days",
}

_NL_UNIT_MULTIPLIERS: dict[str, int] = {
    "maand": 30, "maanden": 30,
    "jaar": 365, "jaren": 365,
    "month": 30, "months": 30,
    "year": 365, "years": 365,
}


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def _parse_relative(text: str) -> Optional[datetime]:
    """Parse relative dates like '3 dagen geleden', '2 hours ago'."""
    text_l = text.lower().strip()

    # "vandaag" / "today"
    if text_l in ("vandaag", "today", "heute"):
        return _now().replace(hour=0, minute=0, second=0, microsecond=0)

    # "gisteren" / "yesterday"
    if text_l in ("gisteren", "yesterday", "gestern"):
        return (_now() - timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

    # "zojuist" / "just now"
    if text_l in ("zojuist", "just now", "soeben"):
        return _now()

    # "<n> <unit> geleden / ago"
    m = re.match(
        r"(\d+)\s+(\w+)\s+(?:geleden|ago|vor\w*)",
        text_l,
    )
    if m:
        amount = int(m.group(1))
        unit_raw = m.group(2)
        multiplier = _NL_UNIT_MULTIPLIERS.get(unit_raw)
        if multiplier:
            amount = amount * multiplier
            unit = "days"
        else:
            unit = _NL_UNITS.get(unit_raw)
        if unit:
            delta = timedelta(**{unit: amount})
            return _now() - delta

    return None


def _parse_named_month(text: str) -> Optional[datetime]:
    """Parse 'DD maand YYYY', 'maand DD, YYYY', 'DD maand' etc."""
    text_l = text.lower().strip()
    now = _now()

    # DD month YYYY
    m = re.match(
        r"(\d{1,2})\s+([a-záéíóú]+)\s+(\d{4})",
        text_l,
    )
    if m:
        day, month_name, year = int(m.group(1)), m.group(2), int(m.group(3))
        month = _NL_MONTHS.get(month_name)
        if month:
            try:
                return datetime(year, month, day, tzinfo=timezone.utc)
            except ValueError:
                pass

    # month DD, YYYY  (English style)
    m = re.match(
        r"([a-záéíóú]+)\s+(\d{1,2}),?\s+(\d{4})",
        text_l,
    )
    if m:
        month_name, day, year = m.group(1), int(m.group(2)), int(m.group(3))
        month = _NL_MONTHS.get(month_name)
        if month:
            try:
                return datetime(year, month, day, tzinfo=timezone.utc)
            except ValueError:
                pass

    # DD month  (no year — assume current or previous year)
    m = re.match(r"(\d{1,2})\s+([a-záéíóú]+)$", text_l)
    if m:
        day, month_name = int(m.group(1)), m.group(2)
        month = _NL_MONTHS.get(month_name)
        if month:
            try:
                dt = datetime(now.year, month, day, tzinfo=timezone.utc)
                # If the date is in the future, use the previous year
                if dt > now:
                    dt = dt.replace(year=now.year - 1)
                return dt
            except ValueError:
                pass

    return None


def _parse_numeric(text: str) -> Optional[datetime]:
    """Parse numeric date formats: DD/MM/YYYY, MM-DD-YYYY, YYYY-MM-DD."""
    # ISO  YYYY-MM-DD[THH:MM:SS[Z]]
    m = re.match(
        r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?",
        text.strip(),
    )
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hour = int(m.group(4) or 0)
        minute = int(m.group(5) or 0)
        second = int(m.group(6) or 0)
        try:
            return datetime(year, month, day, hour, minute, second,
                            tzinfo=timezone.utc)
        except ValueError:
            pass

    # DD/MM/YYYY or DD-MM-YYYY
    m = re.match(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})", text.strip())
    if m:
        a, b, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        # Disambiguate: if a > 12, must be DD/MM
        if a > 12:
            day, month = a, b
        else:
            # Assume DD/MM (European convention)
            day, month = a, b
        try:
            return datetime(year, month, day, tzinfo=timezone.utc)
        except ValueError:
            pass

    return None


def parse_date(raw: str) -> Optional[datetime]:
    """Parse a date string from a Dutch or English job posting.

    Returns a timezone-aware UTC :class:`datetime`, or *None* if the string
    could not be parsed.
    """
    if not raw or not raw.strip():
        return None

    text = raw.strip()

    for fn in (_parse_relative, _parse_named_month, _parse_numeric):
        result = fn(text)
        if result is not None:
            return result

    return None
