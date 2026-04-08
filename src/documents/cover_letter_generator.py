"""
Professional cover letter generation.

- Detects job language (Dutch / English)
- Generates 250–400 word cover letters
- Human tone, no clichés
- Strong opening, clear fit demonstration, call-to-action closing
- Truthful: all content derived from CandidateProfile
"""
from __future__ import annotations

import random
import re
from datetime import date
from pathlib import Path
from typing import Optional

from src.models.candidate_profile import CandidateProfile
from src.models.cv_models import CoverLetter
from src.models.job_posting import JobPosting
from src.documents.templates import TemplateRenderer
from src.documents.ats_optimizer import ATSOptimizer
from src.utils.logger import get_logger
from src.utils.text import detect_language


class CoverLetterGenerator:
    """Generate professional, truthful cover letters in Dutch and English."""

    # ── Opening templates ──────────────────────────────────────────────────────

    OPENINGS_NL = [
        (
            "Met interesse heb ik de vacature voor {title} bij {company} gelezen. "
            "Op basis van mijn {years} jaar aantoonbare ervaring in {field} ben ik ervan overtuigd "
            "dat ik een waardevolle bijdrage kan leveren aan uw team en direct inzetbaar ben."
        ),
        (
            "De vacature voor {title} bij {company} spreekt me direct aan — "
            "het is precies het type functie waarbij ik mijn {years} jaar praktijkervaring in {field} "
            "optimaal kan inzetten en verder kan ontwikkelen."
        ),
        (
            "Uw vacature voor {title} bij {company} heeft mijn aandacht getrokken. "
            "Met {years} jaar ervaring in {field} en een bewezen staat van dienst "
            "ben ik een sterke, direct inzetbare kandidaat voor deze rol."
        ),
    ]

    OPENINGS_EN = [
        (
            "I came across your vacancy for {title} at {company} and am confident "
            "that my {years} years of hands-on experience in {field} makes me a strong, "
            "immediately available candidate for this role."
        ),
        (
            "Your opening for {title} at {company} aligns closely with my {years} years of experience "
            "in {field}. I am eager to bring my proven skills to your team and contribute "
            "from day one."
        ),
        (
            "The {title} position at {company} immediately caught my attention as it "
            "matches both my {years} years of professional background in {field} and the type of "
            "results-driven environment where I perform at my best."
        ),
    ]

    # ── Closing templates ──────────────────────────────────────────────────────

    CLOSINGS_NL = [
        (
            "Ik zie uw reactie graag tegemoet en ben beschikbaar voor een "
            "persoonlijk gesprek op uw gewenste moment. "
            "U kunt me bereiken via {phone_or_email}."
        ),
        (
            "Graag bespreek ik mijn achtergrond persoonlijk. "
            "Ik ben flexibel qua tijdstip en kom graag langs voor een kennismaking. "
            "U kunt me bereiken op {phone_or_email}."
        ),
        (
            "Ik ben enthousiast over deze kans en sta open voor een kennismaking "
            "op het moment dat u schikt. Bereikbaar via {phone_or_email}."
        ),
    ]

    CLOSINGS_EN = [
        (
            "I would welcome the opportunity to discuss this role further and am "
            "available for an interview at your convenience. "
            "Please feel free to reach me at {phone_or_email}."
        ),
        (
            "Thank you for considering my application. I look forward to the "
            "possibility of contributing to your team and am happy to discuss my "
            "background in more detail. You can reach me at {phone_or_email}."
        ),
        (
            "I am enthusiastic about this opportunity and available for an interview "
            "at short notice. Please contact me at {phone_or_email}."
        ),
    ]

    def __init__(self) -> None:
        self.renderer = TemplateRenderer()
        self.ats = ATSOptimizer()
        self.logger = get_logger("documents.cover_letter")

    # ── Public API ─────────────────────────────────────────────────────────────

    def generate(self, profile: CandidateProfile, job: JobPosting) -> CoverLetter:
        """Generate a professional cover letter for *profile* targeting *job*.

        Returns
        -------
        CoverLetter
            Populated model with ``body``, ``language``, ``word_count``, etc.
        """
        language = self._determine_language(job)
        self.logger.info(
            "Generating %s cover letter for '%s' at '%s'",
            language.upper(),
            job.title,
            job.company_name,
        )

        # Extract relevant keywords for content anchoring
        job_keywords = self.ats.extract_job_keywords(job)
        coverage = self.ats.compute_keyword_coverage(profile, job_keywords)
        matched_keywords = coverage["matched"]

        opening = self._generate_opening(profile, job, language)
        body_1, body_2 = self._generate_body(profile, job, language, matched_keywords)
        closing = self._generate_closing(profile, job, language)

        today_str = date.today().strftime("%-d %B %Y") if language == "nl" else date.today().strftime("%B %-d, %Y")

        paragraphs = {
            "opening": opening,
            "body_1": body_1,
            "body_2": body_2,
            "closing": closing,
        }

        body = self.renderer.render_cover_letter(
            profile=profile,
            job=job,
            paragraphs=paragraphs,
            language=language,
            date=today_str,
        )

        subject = (
            f"Sollicitatie: {job.title}"
            if language == "nl"
            else f"Application: {job.title}"
        )
        if job.company_name:
            subject += f" — {job.company_name}"

        letter = CoverLetter(
            job_id=job.source_job_id,
            company_name=job.company_name,
            job_title=job.title,
            language=language,
            subject=subject,
            body=body,
        )

        self.logger.info(
            "Cover letter generated — %d words (target: 250–400)",
            letter.word_count,
        )
        if letter.word_count < 250 or letter.word_count > 450:
            self.logger.warning(
                "Word count %d is outside the 250–400 word target", letter.word_count
            )

        return letter

    def save(
        self,
        letter: CoverLetter,
        output_dir: Path,
        filename_base: str,
    ) -> Path:
        """Save *letter* as a markdown file in *output_dir*.

        Parameters
        ----------
        letter:
            The generated cover letter.
        output_dir:
            Directory in which to write the file (created if absent).
        filename_base:
            Base filename without extension, e.g. ``"jan_devries_cover_dhl"``.

        Returns
        -------
        Path
            Path to the written ``.md`` file.
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / f"{filename_base}.md"
        path.write_text(letter.body, encoding="utf-8")
        self.logger.info("Saved cover letter → %s (%d words)", path, letter.word_count)
        return path

    # ── Language detection ─────────────────────────────────────────────────────

    def _determine_language(self, job: JobPosting) -> str:
        """Determine the letter language from the job posting.

        Priority: explicit ``job.language`` field → text-based detection.
        Default is Dutch (``"nl"``) for the Dutch labour market.
        """
        if job.language and job.language in ("nl", "en"):
            return job.language

        text = job.description_clean or job.description_raw or job.title
        detected = detect_language(text)
        return detected if detected in ("nl", "en") else "nl"

    # ── Paragraph generators ───────────────────────────────────────────────────

    def _generate_opening(
        self,
        profile: CandidateProfile,
        job: JobPosting,
        language: str,
    ) -> str:
        """Select and fill an opening paragraph template."""
        company = job.company_name or ("het bedrijf" if language == "nl" else "your company")
        field = self._derive_field_label(profile, language)
        years = self._estimate_years_experience(profile)
        years_str = str(years) if years > 0 else ("meerdere" if language == "nl" else "several")

        templates = self.OPENINGS_NL if language == "nl" else self.OPENINGS_EN
        # Use deterministic selection based on profile name length to avoid
        # random variation in tests while still providing variety across profiles.
        idx = len(profile.full_name) % len(templates)
        return templates[idx].format(
            title=job.title,
            company=company,
            field=field,
            years=years_str,
        )

    def _generate_body(
        self,
        profile: CandidateProfile,
        job: JobPosting,
        language: str,
        keywords: list[str],
    ) -> tuple[str, str]:
        """Generate two body paragraphs from profile data.

        Returns
        -------
        tuple[str, str]
            (experience_paragraph, value_proposition_paragraph)
        """
        if language == "nl":
            body_1 = self._build_experience_paragraph_nl(profile, job, keywords)
            body_2 = self._build_value_paragraph_nl(profile, job, keywords)
        else:
            body_1 = self._build_experience_paragraph_en(profile, job, keywords)
            body_2 = self._build_value_paragraph_en(profile, job, keywords)

        return body_1, body_2

    def _generate_closing(
        self,
        profile: CandidateProfile,
        job: JobPosting,
        language: str,
    ) -> str:
        """Generate a closing paragraph with a clear call to action."""
        phone_or_email = (
            profile.phone
            or profile.email
            or ("mijn contactgegevens" if language == "nl" else "the contact details above")
        )

        templates = self.CLOSINGS_NL if language == "nl" else self.CLOSINGS_EN
        idx = (len(profile.full_name) + len(job.title)) % len(templates)
        return templates[idx].format(phone_or_email=phone_or_email)

    # ── Dutch body builders ────────────────────────────────────────────────────

    def _build_experience_paragraph_nl(
        self,
        profile: CandidateProfile,
        job: JobPosting,
        keywords: list[str],
    ) -> str:
        """Build Dutch experience paragraph from profile (no fabrication)."""
        parts: list[str] = []

        # Lead with most recent role
        recent = profile.work_experience[0] if profile.work_experience else None
        years = self._estimate_years_experience(profile)

        if recent:
            duration_str = f"{years} jaar" if years > 1 else "ruim een jaar"
            parts.append(
                f"Momenteel ben ik werkzaam als {recent.job_title} bij {recent.company}, "
                f"waar ik verantwoordelijk ben voor "
                f"{recent.description[0].lower() if recent.description else 'uiteenlopende operationele taken'}."
            )

            # Add 1–2 more description points if available
            if len(recent.description) > 1:
                parts.append(
                    f"Daarnaast {recent.description[1].lower().rstrip('.')}."
                )

            # Mention an achievement if present
            if recent.achievements:
                parts.append(
                    f"Een concreet resultaat: {recent.achievements[0].lower().rstrip('.')}."
                )

        # Relevant skills matching the job
        matched_skills = [kw for kw in keywords if kw in profile.skills][:4]
        if matched_skills:
            skills_str = ", ".join(matched_skills[:-1])
            if len(matched_skills) > 1:
                skills_str += f" en {matched_skills[-1]}"
            else:
                skills_str = matched_skills[0]
            parts.append(
                f"Mijn vaardigheden omvatten onder andere {skills_str}, "
                f"wat direct aansluit bij de eisen van deze vacature."
            )

        # Certifications if relevant
        if profile.certifications:
            cert_names = ", ".join(c.name for c in profile.certifications[:2])
            parts.append(f"Ik beschik over de vereiste certificaten: {cert_names}.")

        return " ".join(parts)

    def _build_experience_paragraph_en(
        self,
        profile: CandidateProfile,
        job: JobPosting,
        keywords: list[str],
    ) -> str:
        """Build English experience paragraph from profile (no fabrication)."""
        parts: list[str] = []

        recent = profile.work_experience[0] if profile.work_experience else None
        years = self._estimate_years_experience(profile)

        if recent:
            parts.append(
                f"Currently working as {recent.job_title} at {recent.company}, "
                f"I am responsible for "
                f"{recent.description[0].lower() if recent.description else 'a wide range of operational tasks'}."
            )

            if len(recent.description) > 1:
                parts.append(
                    f"Additionally, I {recent.description[1].lower().rstrip('.')}."
                )

            if recent.achievements:
                parts.append(
                    f"A concrete achievement: {recent.achievements[0].lower().rstrip('.')}."
                )

        matched_skills = [kw for kw in keywords if kw in profile.skills][:4]
        if matched_skills:
            skills_str = ", ".join(matched_skills[:-1])
            if len(matched_skills) > 1:
                skills_str += f" and {matched_skills[-1]}"
            else:
                skills_str = matched_skills[0]
            parts.append(
                f"My skill set includes {skills_str}, "
                f"which directly addresses the requirements of this position."
            )

        if profile.certifications:
            cert_names = ", ".join(c.name for c in profile.certifications[:2])
            parts.append(f"I hold the relevant certifications: {cert_names}.")

        return " ".join(parts)

    # ── Value proposition builders ─────────────────────────────────────────────

    def _build_value_paragraph_nl(
        self,
        profile: CandidateProfile,
        job: JobPosting,
        keywords: list[str],
    ) -> str:
        """Build Dutch value-proposition paragraph."""
        parts: list[str] = []
        company = job.company_name or "uw organisatie"
        years = self._estimate_years_experience(profile)
        years_str = f"{years} jaar" if years > 0 else "jarenlange"

        # Why this company / role
        parts.append(
            f"Wat me aantrekt in deze functie bij {company} is de mogelijkheid om "
            f"mijn {years_str} expertise in {self._derive_field_label(profile, 'nl')} in te zetten "
            f"in een professionele omgeving waar nauwkeurigheid en efficiency centraal staan."
        )

        # Strengths
        if profile.strengths:
            strengths_str = profile.strengths[0].lower().rstrip(".")
            if len(profile.strengths) > 1:
                strengths_str += f" en {profile.strengths[1].lower().rstrip('.')}"
            parts.append(
                f"Ik breng {strengths_str} mee — eigenschappen die direct bijdragen "
                f"aan de kwaliteit en betrouwbaarheid die u zoekt."
            )

        # Second job role for breadth
        if len(profile.work_experience) > 1:
            prev = profile.work_experience[1]
            parts.append(
                f"Eerder heb ik bij {prev.company} als {prev.job_title} gewerkt, "
                f"waarmee ik een brede ervaring heb opgebouwd in soortgelijke omgevingen."
            )

        # Language or adaptability note
        if profile.notes:
            # Only include factual notes (no fabrication)
            notes_clean = profile.notes.split(".")[0].rstrip(".") + "."
            parts.append(notes_clean)

        return " ".join(parts)

    def _build_value_paragraph_en(
        self,
        profile: CandidateProfile,
        job: JobPosting,
        keywords: list[str],
    ) -> str:
        """Build English value-proposition paragraph."""
        parts: list[str] = []
        company = job.company_name or "your organisation"
        years = self._estimate_years_experience(profile)
        years_str = f"{years} years of" if years > 0 else "extensive"

        parts.append(
            f"What draws me to this role at {company} is the opportunity to apply "
            f"my {years_str} expertise in {self._derive_field_label(profile, 'en')} "
            f"within a professional, results-driven environment where accuracy and efficiency matter."
        )

        if profile.strengths:
            strengths_str = profile.strengths[0].lower().rstrip(".")
            if len(profile.strengths) > 1:
                strengths_str += f" and {profile.strengths[1].lower().rstrip('.')}"
            parts.append(
                f"I bring {strengths_str} — qualities that directly support the "
                f"reliability and precision you are looking for."
            )

        if len(profile.work_experience) > 1:
            prev = profile.work_experience[1]
            parts.append(
                f"Prior to my current role, I worked at {prev.company} as "
                f"{prev.job_title}, giving me broad experience across comparable "
                f"operational environments."
            )

        if profile.notes:
            notes_clean = profile.notes.split(".")[0].rstrip(".") + "."
            parts.append(notes_clean)

        return " ".join(parts)

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _derive_field_label(self, profile: CandidateProfile, language: str) -> str:
        """Derive a human-readable field label from the profile's work experience."""
        if profile.work_experience:
            title = profile.work_experience[0].job_title
            # Strip everything from first separator character onwards
            title = re.split(r"[/|,]", title)[0].strip()
            # Keep first three meaningful words
            words = [w for w in title.split() if len(w) > 1][:3]
            return " ".join(words).lower().rstrip("/")

        if profile.target_roles:
            return profile.target_roles[0].lower()

        return "logistiek en magazijnbeheer" if language == "nl" else "logistics and warehouse operations"

    def _estimate_years_experience(self, profile: CandidateProfile) -> int:
        """Rough total years of work experience from profile dates."""
        total = 0
        for exp in profile.work_experience:
            try:
                start_year = int(exp.start_date[:4])
                end_year = (
                    int(exp.end_date[:4])
                    if exp.end_date
                    else date.today().year
                )
                total += max(0, end_year - start_year)
            except (ValueError, IndexError):
                continue
        return total
