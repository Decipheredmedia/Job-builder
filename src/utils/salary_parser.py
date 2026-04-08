"""
Salary string parser — normalises arbitrary Dutch/English salary text to
monthly EUR values.

Handles:
- Monthly  : "€2800 per maand", "2800-3200/mnd", "€ 2.800,-"
- Hourly   : "€15,50 per uur"  →  × hourly_to_monthly_hours
- Yearly   : "€38.000 per jaar" →  ÷ 12
- Ranges   : "€2500 – €3200", "2500 tot 3200"
- One-sided: "vanaf €2600", "tot maximaal €3500", "up to €3500"
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional


# ── Result type ───────────────────────────────────────────────────────────────

@dataclass
class ParsedSalary:
    min_monthly: Optional[float]
    max_monthly: Optional[float]
    currency: str
    raw: str
    confidence: float   # 0.0 – 1.0
    method: str         # "monthly" | "hourly" | "yearly" | "range" | "one_sided"


# ── Number normalisation ──────────────────────────────────────────────────────

def _normalise_number(text: str) -> Optional[float]:
    """Convert Dutch / European formatted numbers to float.

    Examples:
        "2.800"   → 2800.0   (thousands separator)
        "2.800,50"→ 2800.50
        "2800,50" → 2800.50
        "2800.50" → 2800.50
        "2800,-"  → 2800.0
    """
    text = text.strip().rstrip(",-").strip()
    # Remove currency symbols and whitespace
    text = re.sub(r"[€$£\s]", "", text)
    if not text:
        return None

    # Dutch/European: 1.234,56  or  1.234  (dot = thousands, comma = decimal)
    # English:        1,234.56  or  1,234
    dot_pos = text.rfind(".")
    comma_pos = text.rfind(",")

    if dot_pos == -1 and comma_pos == -1:
        # Plain integer
        try:
            return float(text)
        except ValueError:
            return None

    if dot_pos > comma_pos:
        # Could be:
        #   English decimal  : "2800.50"  → dot has <3 trailing digits
        #   Dutch thousands  : "2.800"    → dot has exactly 3 trailing digits
        trailing_after_dot = text[dot_pos + 1:]
        if len(trailing_after_dot) == 3 and trailing_after_dot.isdigit():
            # Dutch thousands separator (e.g. "38.000" → 38000)
            normalised = text.replace(".", "")
        else:
            # English decimal (e.g. "2800.50") – remove any commas first
            normalised = text.replace(",", "")
    else:
        # Dutch format:  1.234,56  →  remove dots, replace comma with dot
        normalised = text.replace(".", "").replace(",", ".")

    try:
        return float(normalised)
    except ValueError:
        return None


# ── Patterns ──────────────────────────────────────────────────────────────────

# A number token that tolerates Dutch formatting
_NUM = r"(?:€\s*)?[\d][0-9.,]*(?:,-)?(?:\s*k)?"

# Capture a single salary value (with optional k-suffix for thousands)
_NUM_CAPTURE = r"([\d][0-9.,]*(?:,-)?(?:\s*k)?)"

# Period keywords
_MONTHLY_KW  = r"(?:per\s+maand|p[/.]?m\.?|/mnd|per\s+month|monthly|maand)"
_HOURLY_KW   = r"(?:per\s+uur|p[/.]?u\.?|/uur|per\s+hour|hourly|uur)"
_YEARLY_KW   = r"(?:per\s+jaar|p[/.]?j\.?|/jaar|per\s+year|yearly|jaarlijks|jaar)"

_RANGE_SEP   = r"(?:\s*[-–—tot]\s*|\s+tot\s+|\s+to\s+)"

# Leading "from" or "up-to" words
_FROM_KW     = r"(?:vanaf|from|ab|min\.?\s*)"
_UPTO_KW     = r"(?:tot\s+(?:maximaal\s+)?|up\s+to|max(?:imaal)?\.?\s*)"


def _apply_k(value: float, raw_token: str) -> float:
    """Multiply by 1000 when the token ends with 'k'."""
    if raw_token.lower().rstrip().endswith("k"):
        return value * 1000
    return value


# ── Core parser ───────────────────────────────────────────────────────────────

def parse_salary(
    raw: str,
    hourly_to_monthly_hours: int = 160,
) -> ParsedSalary:
    """Parse *raw* salary text and return a :class:`ParsedSalary`.

    Parameters
    ----------
    raw:
        The raw salary string from a job posting.
    hourly_to_monthly_hours:
        Number of working hours per month used to convert hourly rates.
        Default 160 (40 h/week × 4 weeks).
    """
    if not raw or not raw.strip():
        return ParsedSalary(
            min_monthly=None,
            max_monthly=None,
            currency="EUR",
            raw=raw,
            confidence=0.0,
            method="unparseable",
        )

    text = raw.strip()
    text_lower = text.lower()

    # Detect currency
    currency = "EUR"
    if "$" in text:
        currency = "USD"
    elif "£" in text:
        currency = "GBP"

    # ── 1. Range patterns ─────────────────────────────────────────────────────
    range_pat = re.compile(
        rf"€?\s*{_NUM_CAPTURE}\s*{_RANGE_SEP}€?\s*{_NUM_CAPTURE}",
        re.IGNORECASE,
    )
    m = range_pat.search(text)
    if m:
        lo_raw, hi_raw = m.group(1), m.group(2)
        lo = _normalise_number(lo_raw)
        hi = _normalise_number(hi_raw)
        if lo is not None and hi is not None:
            lo = _apply_k(lo, lo_raw)
            hi = _apply_k(hi, hi_raw)
            method, factor, confidence = _detect_period(text_lower, lo, hi)
            return ParsedSalary(
                min_monthly=round(lo * factor, 2),
                max_monthly=round(hi * factor, 2),
                currency=currency,
                raw=raw,
                confidence=confidence,
                method=method,
            )

    # ── 2. One-sided "from" ───────────────────────────────────────────────────
    from_pat = re.compile(
        rf"(?i){_FROM_KW}€?\s*{_NUM_CAPTURE}"
    )
    m = from_pat.search(text)
    if m:
        val_raw = m.group(1)
        val = _normalise_number(val_raw)
        if val is not None:
            val = _apply_k(val, val_raw)
            method, factor, confidence = _detect_period(text_lower, val, None)
            confidence = max(0.0, confidence - 0.1)  # slightly less certain
            return ParsedSalary(
                min_monthly=round(val * factor, 2),
                max_monthly=None,
                currency=currency,
                raw=raw,
                confidence=confidence,
                method="one_sided",
            )

    # ── 3. One-sided "up to" ──────────────────────────────────────────────────
    upto_pat = re.compile(
        rf"(?i){_UPTO_KW}€?\s*{_NUM_CAPTURE}"
    )
    m = upto_pat.search(text)
    if m:
        val_raw = m.group(1)
        val = _normalise_number(val_raw)
        if val is not None:
            val = _apply_k(val, val_raw)
            method, factor, confidence = _detect_period(text_lower, val, None)
            confidence = max(0.0, confidence - 0.1)
            return ParsedSalary(
                min_monthly=None,
                max_monthly=round(val * factor, 2),
                currency=currency,
                raw=raw,
                confidence=confidence,
                method="one_sided",
            )

    # ── 4. Single value ───────────────────────────────────────────────────────
    single_pat = re.compile(rf"€?\s*{_NUM_CAPTURE}")
    m = single_pat.search(text)
    if m:
        val_raw = m.group(1)
        val = _normalise_number(val_raw)
        if val is not None:
            val = _apply_k(val, val_raw)
            method, factor, confidence = _detect_period(text_lower, val, None)
            return ParsedSalary(
                min_monthly=round(val * factor, 2),
                max_monthly=None,
                currency=currency,
                raw=raw,
                confidence=confidence,
                method=method,
            )

    # ── No match ──────────────────────────────────────────────────────────────
    return ParsedSalary(
        min_monthly=None,
        max_monthly=None,
        currency=currency,
        raw=raw,
        confidence=0.0,
        method="unparseable",
    )


def _detect_period(
    text_lower: str,
    val1: float,
    val2: Optional[float],
) -> tuple[str, float, float]:
    """
    Determine the pay period (monthly/hourly/yearly) and return
    ``(method, factor_to_monthly, confidence)``.

    Confidence is reduced when we have to guess from the value magnitude.
    """
    # Explicit period keywords take priority
    if re.search(_HOURLY_KW, text_lower):
        return "hourly", _hourly_factor(text_lower), 0.95

    if re.search(_MONTHLY_KW, text_lower):
        return "monthly", 1.0, 0.95

    if re.search(_YEARLY_KW, text_lower):
        return "yearly", 1 / 12, 0.95

    # Heuristic from value magnitude
    ref = val2 if val2 is not None else val1
    if ref < 100:
        # Looks like an hourly rate (€8 – €50 range)
        return "hourly", _hourly_factor(text_lower), 0.60
    if ref < 1000:
        # Ambiguous — treat as monthly but with low confidence
        return "monthly", 1.0, 0.40
    if ref > 10_000:
        # Almost certainly yearly
        return "yearly", 1 / 12, 0.70
    # 1000–10000: typical monthly range
    return "monthly", 1.0, 0.75


def _hourly_factor(text_lower: str) -> float:
    """Return the hours-per-month factor embedded in the text, or default 160."""
    m = re.search(r"(\d+)\s*uur\s*/\s*week", text_lower)
    if m:
        return int(m.group(1)) * 4.33
    m = re.search(r"(\d+)\s*h(?:ours?)?\s*/\s*week", text_lower)
    if m:
        return int(m.group(1)) * 4.33
    return 160.0
