"""
ATS (Applicant Tracking System) optimization utilities.

- Keyword extraction from job descriptions
- Keyword matching against candidate profile
- ATS-safe formatting rules
"""
from __future__ import annotations

import re
from typing import Optional

from src.models.candidate_profile import CandidateProfile
from src.models.job_posting import JobPosting


# ── Stopwords ─────────────────────────────────────────────────────────────────

_STOPWORDS_NL = frozenset([
    "de", "het", "een", "van", "en", "in", "is", "op", "te", "dat",
    "zijn", "met", "voor", "je", "jij", "niet", "wij", "ons", "ze",
    "ook", "maar", "om", "als", "naar", "er", "bij", "nog", "dan",
    "aan", "dit", "tot", "uit", "over", "ik", "we", "kan", "wordt",
    "door", "zo", "meer", "heeft", "ben", "was", "worden", "zal",
    "worden", "hun", "hem", "haar", "geen", "wel", "dus", "al",
    "al", "hoe", "wat", "wie", "waar", "wanneer", "waarom", "omdat",
    "zodat", "toch", "hier", "daar", "onze", "uw", "mijn", "jouw",
    "onze", "hun", "boven", "onder", "tussen", "binnen", "buiten",
    "steeds", "reeds", "altijd", "nooit", "soms", "vaak", "zeker",
])

_STOPWORDS_EN = frozenset([
    "the", "and", "for", "are", "you", "with", "this", "that",
    "have", "from", "will", "your", "work", "its", "our", "we",
    "has", "had", "not", "but", "they", "can", "been", "their",
    "all", "which", "about", "would", "there", "when", "who",
    "more", "also", "than", "other", "into", "some", "such",
    "these", "them", "then", "she", "him", "his", "her", "was",
    "were", "what", "how", "why", "any", "both", "each", "few",
    "most", "must", "much", "very", "just", "same", "own", "very",
])

_STOPWORDS = _STOPWORDS_NL | _STOPWORDS_EN


class ATSOptimizer:
    """ATS optimization: keyword extraction, coverage scoring, compatibility checks."""

    # Dutch and English ATS-critical section headers
    ATS_HEADERS_NL = [
        "Werkervaring", "Opleiding", "Vaardigheden",
        "Talen", "Certificaten", "Profiel", "Samenvatting",
    ]
    ATS_HEADERS_EN = [
        "Work Experience", "Education", "Skills",
        "Languages", "Certifications", "Profile", "Summary",
    ]

    # Strong action verbs (Dutch)
    ACTION_VERBS_NL = [
        "beheerde", "coördineerde", "verbeterde", "implementeerde", "leidde",
        "optimaliseerde", "reduceerde", "verhoogde", "zorgde", "organiseerde",
        "verwerkte", "controleerde", "analyseerde", "rapporteerde", "trainde",
        "onderhield", "voerde uit", "behaalde", "ontwikkelde", "verzorgde",
        "coachte", "begeleidde", "initieerde", "realiseerde", "zorgde voor",
    ]
    # Strong action verbs (English)
    ACTION_VERBS_EN = [
        "managed", "coordinated", "improved", "implemented", "led",
        "optimized", "reduced", "increased", "ensured", "organized",
        "processed", "monitored", "analyzed", "reported", "trained",
        "maintained", "executed", "achieved", "developed", "delivered",
        "coached", "supervised", "initiated", "streamlined", "oversaw",
    ]

    # Regex for extracting candidate date patterns
    _DATE_PATTERN = re.compile(
        r"\b(\d{4}[-/]\d{1,2}|"          # 2023-01, 2023/1
        r"(?:jan|feb|mrt|apr|mei|jun|"
        r"jul|aug|sep|okt|nov|dec|"
        r"january|february|march|april|may|june|"
        r"july|august|september|october|november|december)"
        r"[\s.]*\d{4})\b",
        re.IGNORECASE,
    )
    # Detect table/column structures (ATS unfriendly)
    _TABLE_PATTERN = re.compile(r"\|.*\||\t.*\t", re.MULTILINE)

    # ── Public API ─────────────────────────────────────────────────────────────

    def extract_job_keywords(self, job: JobPosting) -> list[str]:
        """Extract important keywords from job posting for CV tailoring.

        Combines job title, description and explicit requirements. Returns
        a de-duplicated list ranked by relevance (title words first, then
        requirements, then description terms).
        """
        seen: set[str] = set()
        keywords: list[str] = []

        def _add(kw: str) -> None:
            normalised = kw.strip().lower()
            if normalised and normalised not in seen and len(normalised) > 2:
                seen.add(normalised)
                keywords.append(kw.strip())

        # 1. Words from the job title carry the highest weight
        for word in self._tokenise(job.title):
            _add(word)

        # 2. Explicit requirements list (already structured)
        for req in job.requirements:
            for phrase in self._extract_phrases(req):
                _add(phrase)

        # 3. Body text — use cleaned description if available
        body = job.description_clean or job.description_raw or ""
        for phrase in self._extract_phrases(body):
            _add(phrase)

        return keywords

    def compute_keyword_coverage(
        self,
        profile: CandidateProfile,
        job_keywords: list[str],
    ) -> dict:
        """Return keyword coverage stats for *profile* against *job_keywords*.

        Returns
        -------
        dict with keys:
            - ``matched``: keywords present in profile text
            - ``missing``: keywords not found in profile
            - ``coverage_pct``: float 0–100
        """
        if not job_keywords:
            return {"matched": [], "missing": [], "coverage_pct": 0.0}

        profile_text = self._profile_to_text(profile).lower()

        matched: list[str] = []
        missing: list[str] = []
        for kw in job_keywords:
            pattern = re.escape(kw.lower())
            if re.search(pattern, profile_text):
                matched.append(kw)
            else:
                missing.append(kw)

        coverage_pct = round(len(matched) / len(job_keywords) * 100, 1) if job_keywords else 0.0
        return {"matched": matched, "missing": missing, "coverage_pct": coverage_pct}

    def suggest_keyword_insertions(
        self,
        profile: CandidateProfile,
        job: JobPosting,
    ) -> list[str]:
        """Return keywords that could truthfully be added based on existing experience.

        Checks whether synonyms or related terms already present in the profile
        are good proxies for missing job keywords.  Only returns suggestions
        that are semantically supported by the profile — no fabrication.
        """
        job_keywords = self.extract_job_keywords(job)
        coverage = self.compute_keyword_coverage(profile, job_keywords)
        missing = coverage["missing"]

        profile_text = self._profile_to_text(profile).lower()
        suggestions: list[str] = []

        for kw in missing:
            kw_lower = kw.lower()
            # Check if a synonym / related form is already in the profile
            if self._has_semantic_match(kw_lower, profile_text):
                suggestions.append(kw)

        return suggestions

    def score_cv_ats_compatibility(self, cv_text: str) -> dict:
        """Score a CV's ATS compatibility.

        Checks for:
        - Standard section headers
        - Table / column structures (ATS parsers often fail)
        - Parseable date formats
        - Presence of basic contact info
        - Action verb usage

        Returns
        -------
        dict with keys:
            - ``score``: int 0–100
            - ``issues``: list of identified problems
            - ``recommendations``: list of actionable fixes
        """
        issues: list[str] = []
        recommendations: list[str] = []
        score = 100

        # 1. Check for at least some standard section headers
        all_headers = self.ATS_HEADERS_NL + self.ATS_HEADERS_EN
        found_headers = [h for h in all_headers if h.lower() in cv_text.lower()]
        if len(found_headers) < 2:
            issues.append("Geen of te weinig standaard sectietitels gevonden.")
            recommendations.append(
                "Gebruik standaard koppen zoals 'Werkervaring', 'Opleiding', 'Vaardigheden'."
            )
            score -= 20

        # 2. Table / column detection — look for proper markdown table rows
        # (pipe-delimited cells with at least 3 pipes, not contact-info separator lines)
        table_rows = [
            line for line in cv_text.splitlines()
            if line.count("|") >= 3 and re.match(r"^\|.+\|$", line.strip())
        ]
        if table_rows or re.search(r"\t[^\t]+\t[^\t]+\t", cv_text):
            issues.append("Tabel- of kolomstructuur gedetecteerd — ATS-systemen missen dit.")
            recommendations.append("Vervang tabellen door eenvoudige oplijsting zonder tabs/pipes.")
            score -= 20

        # 3. Date formats
        dates_found = self._DATE_PATTERN.findall(cv_text)
        if not dates_found:
            issues.append("Geen herkenbare datumnotatie gevonden in de CV.")
            recommendations.append(
                "Voeg datums toe in formaat 'YYYY-MM' (bijv. 2021-03) of 'Maart 2021'."
            )
            score -= 15

        # 4. Contact info
        has_email = bool(re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z]{2,}", cv_text))
        has_phone = bool(re.search(r"\+?[\d\s\-]{9,15}", cv_text))
        if not has_email:
            issues.append("Geen e-mailadres gevonden.")
            recommendations.append("Voeg een e-mailadres toe bovenaan de CV.")
            score -= 10
        if not has_phone:
            issues.append("Geen telefoonnummer gevonden.")
            recommendations.append("Voeg een telefoonnummer toe bovenaan de CV.")
            score -= 5

        # 5. Action verbs — match verb forms and their nominal/stem variants
        all_verbs = self.ACTION_VERBS_NL + self.ACTION_VERBS_EN
        # Build stems (first 6 chars) for fuzzy matching
        verb_stems = {v[:6].lower() for v in all_verbs}
        cv_words = set(re.findall(r"\b[a-zA-ZÀ-ÿ]{4,}\b", cv_text.lower()))
        verbs_used = [w for w in cv_words if w[:6] in verb_stems or w in {v.lower() for v in all_verbs}]
        if len(verbs_used) < 3:
            issues.append(f"Weinig actieve werkwoorden gevonden ({len(verbs_used)}).")
            recommendations.append(
                "Gebruik meer actieve werkwoorden zoals 'beheerde', 'optimaliseerde', 'implementeerde'."
            )
            score -= 10

        # 6. Length check
        word_count = len(cv_text.split())
        if word_count < 150:
            issues.append(f"CV is erg kort ({word_count} woorden).")
            recommendations.append("Een goede CV bevat minimaal 300–600 woorden.")
            score -= 10
        elif word_count > 1200:
            issues.append(f"CV is erg lang ({word_count} woorden).")
            recommendations.append("Beperk de CV tot 1–2 pagina's (max ~800 woorden).")
            score -= 5

        score = max(0, score)
        return {
            "score": score,
            "issues": issues,
            "recommendations": recommendations,
        }

    # ── Private helpers ────────────────────────────────────────────────────────

    def _tokenise(self, text: str) -> list[str]:
        """Return meaningful tokens from *text*, filtering stopwords."""
        words = re.findall(r"\b[a-zA-ZÀ-ÿ]{3,}\b", text)
        return [w for w in words if w.lower() not in _STOPWORDS]

    def _extract_phrases(self, text: str) -> list[str]:
        """Extract single significant words and bi-grams from *text*."""
        phrases: list[str] = []

        # Single important words (4+ chars, non-stopword)
        words = re.findall(r"\b[a-zA-ZÀ-ÿ]{4,}\b", text)
        meaningful = [w for w in words if w.lower() not in _STOPWORDS]
        phrases.extend(meaningful)

        # Bi-grams of consecutive meaningful words
        for i in range(len(meaningful) - 1):
            bigram = f"{meaningful[i]} {meaningful[i + 1]}"
            phrases.append(bigram)

        # Also pull capitalised compound phrases (e.g. "SAP WMS", "VCA Basis")
        caps_phrases = re.findall(r"\b[A-Z][A-Z0-9]+(?:\s[A-Z][A-Z0-9]+)*\b", text)
        phrases.extend(caps_phrases)

        return phrases

    def _profile_to_text(self, profile: CandidateProfile) -> str:
        """Flatten *profile* to a single searchable text blob."""
        parts: list[str] = []
        if profile.summary:
            parts.append(profile.summary)
        for exp in profile.work_experience:
            parts.append(exp.job_title)
            parts.append(exp.company)
            parts.extend(exp.description)
            parts.extend(exp.achievements)
        for edu in profile.education:
            parts.append(edu.degree)
            if edu.field_of_study:
                parts.append(edu.field_of_study)
        parts.extend(profile.skills)
        for lang in profile.languages:
            parts.append(lang.name)
        for cert in profile.certifications:
            parts.append(cert.name)
        parts.extend(profile.target_roles)
        parts.extend(profile.strengths)
        return " ".join(parts)

    def _has_semantic_match(self, keyword: str, profile_text: str) -> bool:
        """Return True if the profile text contains a synonym or stem match for *keyword*."""
        # Stem check: if first 5 chars of keyword are in profile text
        stem = keyword[:5] if len(keyword) >= 5 else keyword
        if stem in profile_text:
            return True

        # Simple synonym map for common logistics/warehouse terms
        _SYNONYMS: dict[str, list[str]] = {
            "reachtruck": ["reach truck", "retractruck", "smaltgang"],
            "heftruck": ["forklift", "heftruckchauffeur", "vorkheftruck"],
            "warehouse": ["magazijn", "dc", "distributiecentrum", "pakhuis"],
            "logistics": ["logistiek", "distributie", "supply chain"],
            "wms": ["warehouse management", "voorraadbeheer", "sap wm"],
            "picking": ["orderpick", "voice-pick", "picklijst"],
            "inventory": ["voorraad", "voorraadbeheer", "stock"],
            "forklift": ["heftruck", "reachtruck"],
        }
        for key, synonyms in _SYNONYMS.items():
            if key in keyword:
                for syn in synonyms:
                    if syn in profile_text:
                        return True
        return False
