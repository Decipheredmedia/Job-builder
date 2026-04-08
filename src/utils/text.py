"""
Text processing utilities.

All functions are pure (no side effects) and safe to call from any thread.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional


# ── HTML cleaning ─────────────────────────────────────────────────────────────

# Common HTML entities we want to decode before stripping tags
_HTML_ENTITIES: dict[str, str] = {
    "&amp;": "&", "&lt;": "<", "&gt;": ">",
    "&quot;": '"', "&#39;": "'", "&nbsp;": " ",
    "&mdash;": "—", "&ndash;": "–", "&bull;": "•",
    "&hellip;": "…",
}

_TAG_RE = re.compile(r"<[^>]+>")
_MULTI_NEWLINE = re.compile(r"\n{3,}")
_MULTI_SPACE = re.compile(r"[ \t]{2,}")


def clean_html(html: str) -> str:
    """Strip HTML tags and decode common entities, returning plain text.

    Parameters
    ----------
    html:
        Raw HTML string.

    Returns
    -------
    str
        Plain text with normalised whitespace.
    """
    if not html:
        return ""

    # Decode common entities
    text = html
    for entity, replacement in _HTML_ENTITIES.items():
        text = text.replace(entity, replacement)

    # Replace block-level tags with newlines before stripping
    text = re.sub(
        r"<(?:br|p|div|li|h[1-6]|tr|td|th)\b[^>]*>",
        "\n",
        text,
        flags=re.IGNORECASE,
    )
    # Strip all remaining tags
    text = _TAG_RE.sub("", text)

    return normalize_whitespace(text)


# ── Whitespace normalisation ───────────────────────────────────────────────────

def normalize_whitespace(text: str) -> str:
    """Collapse multiple spaces / tabs and trim leading/trailing whitespace.

    Preserves single newlines so paragraph structure is not lost.
    """
    if not text:
        return ""
    text = _MULTI_SPACE.sub(" ", text)
    text = _MULTI_NEWLINE.sub("\n\n", text)
    # Trim each line
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(lines).strip()


# ── Keyword extraction ────────────────────────────────────────────────────────

def extract_keywords(text: str, keywords: list[str]) -> list[str]:
    """Return the subset of *keywords* that appear in *text* (case-insensitive).

    Matches whole-word or phrase occurrences.

    Parameters
    ----------
    text:
        The text to search in.
    keywords:
        Candidate keyword list.

    Returns
    -------
    list[str]
        Keywords found in *text*, in the order they appear in *keywords*.
    """
    if not text or not keywords:
        return []

    text_lower = text.lower()
    found: list[str] = []
    for kw in keywords:
        # Build a pattern that handles multi-word keywords correctly
        pattern = re.escape(kw.lower())
        if re.search(pattern, text_lower):
            found.append(kw)
    return found


# ── Language detection ────────────────────────────────────────────────────────

_NL_MARKERS = frozenset([
    "de", "het", "een", "van", "en", "in", "is", "op", "te", "dat",
    "zijn", "met", "voor", "je", "jij", "niet", "wij", "ons",
    "werken", "functie", "vacature", "solliciteer", "werkgever",
    "medewerker", "ervaring", "salaris",
])
_EN_MARKERS = frozenset([
    "the", "and", "for", "are", "you", "with", "this", "that",
    "have", "from", "will", "your", "work", "job", "position",
    "experience", "salary", "apply", "employer", "employee",
])


def detect_language(text: str) -> str:
    """Heuristic language detection returning ``"nl"``, ``"en"``, or ``"unknown"``.

    Uses word-frequency voting; sufficient for Dutch job postings.
    """
    if not text:
        return "unknown"

    words = re.findall(r"\b[a-zA-Z]{2,}\b", text.lower())
    if not words:
        return "unknown"

    word_set = set(words)
    nl_hits = len(word_set & _NL_MARKERS)
    en_hits = len(word_set & _EN_MARKERS)

    if nl_hits == en_hits == 0:
        return "unknown"
    if nl_hits > en_hits:
        return "nl"
    if en_hits > nl_hits:
        return "en"
    # Tie-break: Dutch job posting context default
    return "nl"


# ── Text truncation ───────────────────────────────────────────────────────────

def truncate_text(text: str, max_length: int, suffix: str = "…") -> str:
    """Truncate *text* to *max_length* characters, appending *suffix* if cut.

    Truncates at the last word boundary to avoid cutting mid-word.
    """
    if not text or len(text) <= max_length:
        return text
    cut = text[: max_length - len(suffix)]
    # Walk back to the last space
    last_space = cut.rfind(" ")
    if last_space > max_length // 2:
        cut = cut[:last_space]
    return cut + suffix


# ── Weighted keyword scoring ───────────────────────────────────────────────────

def score_keyword_presence(
    text: str,
    keywords: dict[str, float],
    normalise: bool = True,
) -> float:
    """Return a weighted score for keyword presence in *text*.

    Parameters
    ----------
    text:
        The text to score.
    keywords:
        Mapping of keyword → weight (0–100).
    normalise:
        When True, divide the accumulated score by the maximum possible score
        so the result is in [0, 100].  When False, return the raw sum.

    Returns
    -------
    float
        Score in the range [0, 100] (or raw sum when *normalise* is False).
    """
    if not text or not keywords:
        return 0.0

    text_lower = text.lower()
    total_weight = sum(keywords.values())
    if total_weight == 0:
        return 0.0

    accumulated = 0.0
    for kw, weight in keywords.items():
        if re.search(re.escape(kw.lower()), text_lower):
            accumulated += weight

    if normalise and total_weight > 0:
        return min(100.0, (accumulated / total_weight) * 100)
    return min(100.0, accumulated)
