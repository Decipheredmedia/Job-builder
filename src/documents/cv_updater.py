"""
CV update and tailoring system.

Reads master CV (markdown / JSON / YAML), rewrites it ATS-optimized,
generates tailored versions per job posting.
"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path
from typing import Optional

import yaml

from src.models.candidate_profile import CandidateProfile
from src.models.cv_models import CVSection, TailoredCV
from src.models.job_posting import JobPosting
from src.documents.ats_optimizer import ATSOptimizer
from src.documents.templates import TemplateRenderer
from src.utils.logger import get_logger
from src.utils.text import detect_language


class CVUpdater:
    """Generate, tailor, and persist CV documents in multiple formats."""

    def __init__(self) -> None:
        self.ats = ATSOptimizer()
        self.renderer = TemplateRenderer()
        self.logger = get_logger("documents.cv_updater")

    # ── Loading ────────────────────────────────────────────────────────────────

    def load_profile(self, profile_path: Path) -> CandidateProfile:
        """Load a CandidateProfile from a YAML or JSON file.

        Parameters
        ----------
        profile_path:
            Path to a ``.yaml``, ``.yml``, or ``.json`` file whose structure
            matches :class:`~src.models.candidate_profile.CandidateProfile`.

        Returns
        -------
        CandidateProfile
        """
        suffix = profile_path.suffix.lower()
        raw_text = profile_path.read_text(encoding="utf-8")

        if suffix in (".yaml", ".yml"):
            data = yaml.safe_load(raw_text)
        elif suffix == ".json":
            data = json.loads(raw_text)
        else:
            raise ValueError(f"Unsupported profile format: {suffix!r} (use .yaml or .json)")

        self.logger.debug("Loaded profile from %s", profile_path)
        return CandidateProfile.model_validate(data)

    def load_master_cv(self, cv_path: Path) -> str:
        """Load an existing CV file as plain text.

        Parameters
        ----------
        cv_path:
            Path to a markdown, text, or HTML CV file.

        Returns
        -------
        str
            Raw file contents.
        """
        self.logger.debug("Loading master CV from %s", cv_path)
        return cv_path.read_text(encoding="utf-8")

    # ── Generation ─────────────────────────────────────────────────────────────

    def generate_master_cv(self, profile: CandidateProfile) -> dict[str, str]:
        """Generate an ATS-optimized master CV in multiple formats.

        Parameters
        ----------
        profile:
            The candidate profile to render.

        Returns
        -------
        dict with keys ``"markdown"``, ``"html"``, and ``"plain"``.
        """
        md = self.renderer.render_master_cv(profile)
        html = self.markdown_to_html(md)
        plain = self._md_to_plain(md)

        ats_result = self.ats.score_cv_ats_compatibility(md)
        self.logger.info(
            "Master CV generated — ATS score: %d/100 (%d issue(s))",
            ats_result["score"],
            len(ats_result["issues"]),
        )
        if ats_result["issues"]:
            for issue in ats_result["issues"]:
                self.logger.warning("ATS issue: %s", issue)

        return {"markdown": md, "html": html, "plain": plain}

    def tailor_cv_for_job(self, profile: CandidateProfile, job: JobPosting) -> TailoredCV:
        """Generate a job-specific tailored CV.

        Steps:
        1. Extract keywords from the job posting.
        2. Compute keyword coverage against the profile.
        3. Reorder / emphasise matching skills.
        4. Tailor the summary to the role.
        5. Build :class:`~src.models.cv_models.CVSection` list.
        6. Render in the job's language.

        Parameters
        ----------
        profile:
            The candidate's master profile.
        job:
            The target job posting.

        Returns
        -------
        TailoredCV
        """
        self.logger.info("Tailoring CV for '%s' at '%s'", job.title, job.company_name)

        # Step 1 – keyword extraction
        job_keywords = self.ats.extract_job_keywords(job)

        # Step 2 – coverage
        coverage = self.ats.compute_keyword_coverage(profile, job_keywords)
        matched_keywords = coverage["matched"]
        self.logger.info(
            "Keyword coverage: %.1f%% (%d/%d)",
            coverage["coverage_pct"],
            len(matched_keywords),
            len(job_keywords),
        )

        # Step 3 – tailored summary
        tailored_summary = self._tailor_summary(profile, job, matched_keywords)

        # Step 4 – build structured sections
        sections = self._build_sections(profile, matched_keywords)

        # Step 5 – render markdown
        language = job.language or detect_language(
            job.description_clean or job.description_raw or job.title
        )
        md = self.renderer.render_tailored_cv(
            profile=profile,
            job=job,
            tailored_summary=tailored_summary,
            matched_keywords=matched_keywords[:10],  # top 10 for header
        )

        return TailoredCV(
            job_id=job.source_job_id,
            profile_name=profile.full_name,
            sections=sections,
            matched_keywords=matched_keywords,
            format="markdown",
        )

    # ── Summary tailoring ──────────────────────────────────────────────────────

    def _tailor_summary(
        self,
        profile: CandidateProfile,
        job: JobPosting,
        keywords: list[str],
    ) -> str:
        """Rewrite the profile summary to highlight relevance to *job*.

        Only uses information present in the profile — no fabrication.
        Inserts matched keywords naturally where they are semantically apt.
        """
        base_summary = profile.summary or ""

        if not base_summary:
            # Build a minimal summary from structured data
            roles = ", ".join(profile.target_roles[:3]) if profile.target_roles else job.title
            skills_str = ", ".join(profile.skills[:5]) if profile.skills else ""
            years = self._estimate_years_experience(profile)
            parts = [f"Ervaren professional met {years} jaar ervaring."]
            if roles:
                parts.append(f"Werkzaam in: {roles}.")
            if skills_str:
                parts.append(f"Kernvaardigheden: {skills_str}.")
            return " ".join(parts)

        # Ensure the summary mentions the job title if not already there
        summary = base_summary
        job_title_lower = job.title.lower()
        summary_lower = summary.lower()

        # Find top matched keywords not yet mentioned
        keywords_to_inject = [
            kw for kw in keywords[:5]
            if kw.lower() not in summary_lower
        ]

        if keywords_to_inject and len(summary) < 600:
            kw_phrase = ", ".join(keywords_to_inject[:3])
            language = job.language or "nl"
            if language == "en":
                summary += f" Key competencies for this role: {kw_phrase}."
            else:
                summary += f" Kerncompetenties voor deze functie: {kw_phrase}."

        return summary

    # ── Section builder ────────────────────────────────────────────────────────

    def _build_sections(
        self,
        profile: CandidateProfile,
        matched_keywords: list[str],
    ) -> list[CVSection]:
        """Build ordered CV sections with ATS-optimized content.

        Skills section is front-loaded with matched keywords so ATS parsers
        encounter them early. Work experience descriptions are preserved as-is
        (factual, from profile) to avoid fabrication.
        """
        sections: list[CVSection] = []

        # Profile / Summary
        if profile.summary:
            sections.append(CVSection(title="Profiel", content=[profile.summary]))

        # Work experience
        if profile.work_experience:
            exp_lines: list[str] = []
            for exp in profile.work_experience:
                header = f"{exp.job_title} — {exp.company} ({exp.start_date}–{exp.end_date or 'heden'})"
                exp_lines.append(header)
                exp_lines.extend(f"  • {line}" for line in exp.description)
                exp_lines.extend(f"  ✓ {ach}" for ach in exp.achievements)
            sections.append(CVSection(title="Werkervaring", content=exp_lines))

        # Skills — matched keywords first, then remaining profile skills
        skill_set = {s.lower() for s in profile.skills}
        ordered_skills = [kw for kw in matched_keywords if kw.lower() in skill_set]
        remaining_skills = [s for s in profile.skills if s.lower() not in {k.lower() for k in ordered_skills}]
        all_skills = ordered_skills + remaining_skills
        if all_skills:
            sections.append(CVSection(title="Vaardigheden", content=all_skills))

        # Education
        if profile.education:
            edu_lines: list[str] = []
            for edu in profile.education:
                line = edu.degree
                if edu.field_of_study:
                    line += f" — {edu.field_of_study}"
                line += f" | {edu.institution}"
                if edu.end_year:
                    line += f" ({edu.end_year})"
                edu_lines.append(line)
            sections.append(CVSection(title="Opleiding", content=edu_lines))

        # Languages
        if profile.languages:
            lang_lines = [f"{lang.name}: {lang.level}" for lang in profile.languages]
            sections.append(CVSection(title="Talen", content=lang_lines))

        # Certifications
        if profile.certifications:
            cert_lines: list[str] = []
            for cert in profile.certifications:
                line = cert.name
                if cert.issuer:
                    line += f" — {cert.issuer}"
                if cert.year:
                    line += f" ({cert.year})"
                cert_lines.append(line)
            sections.append(CVSection(title="Certificaten", content=cert_lines))

        return sections

    # ── Format conversion ──────────────────────────────────────────────────────

    def markdown_to_html(self, md: str) -> str:
        """Convert markdown CV text to HTML.

        Uses markdown-it-py when available; falls back to a lightweight
        regex-based conversion that handles the subset used in CV templates.
        """
        try:
            from markdown_it import MarkdownIt
            mdi = MarkdownIt()
            return mdi.render(md)
        except ImportError:
            pass

        # Fallback: regex-based conversion for CV markdown subset
        return self._regex_md_to_html(md)

    def _regex_md_to_html(self, md: str) -> str:
        """Lightweight regex markdown → HTML for CV templates."""
        html = md

        # Headers
        html = re.sub(r"^### (.+)$", r"<h3>\1</h3>", html, flags=re.MULTILINE)
        html = re.sub(r"^## (.+)$", r"<h2>\1</h2>", html, flags=re.MULTILINE)
        html = re.sub(r"^# (.+)$", r"<h1>\1</h1>", html, flags=re.MULTILINE)

        # Bold and italic
        html = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html)
        html = re.sub(r"\*(.+?)\*", r"<em>\1</em>", html)

        # Horizontal rule
        html = re.sub(r"^---$", r"<hr>", html, flags=re.MULTILINE)

        # Unordered list items
        html = re.sub(r"^- (.+)$", r"<li>\1</li>", html, flags=re.MULTILINE)
        # Wrap consecutive <li> blocks in <ul>
        html = re.sub(r"((?:<li>.*</li>\n?)+)", r"<ul>\n\1</ul>\n", html)

        # Paragraphs: blank-line-separated blocks that aren't already tagged
        paragraphs = re.split(r"\n{2,}", html)
        result_parts: list[str] = []
        for para in paragraphs:
            para = para.strip()
            if not para:
                continue
            if re.match(r"<(?:h[1-6]|ul|li|hr)", para):
                result_parts.append(para)
            else:
                result_parts.append(f"<p>{para}</p>")

        return "\n".join(result_parts)

    def _md_to_plain(self, md: str) -> str:
        """Strip markdown formatting to produce plain text."""
        text = md
        # Remove headers markers
        text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
        # Remove bold/italic markers
        text = re.sub(r"\*{1,2}(.+?)\*{1,2}", r"\1", text)
        # Remove horizontal rules
        text = re.sub(r"^---$", "", text, flags=re.MULTILINE)
        # Remove list markers
        text = re.sub(r"^[-*]\s+", "", text, flags=re.MULTILINE)
        # Collapse multiple blank lines
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    # ── Persistence ────────────────────────────────────────────────────────────

    def save_cv(
        self,
        content: dict[str, str],
        output_dir: Path,
        filename_base: str,
    ) -> dict[str, Path]:
        """Save CV content dict to *output_dir* in all available formats.

        Parameters
        ----------
        content:
            Dict returned by :meth:`generate_master_cv` with keys
            ``"markdown"``, ``"html"``, ``"plain"``.
        output_dir:
            Directory in which to write the files (created if absent).
        filename_base:
            Base name without extension, e.g. ``"jan_devries_cv"``.

        Returns
        -------
        dict mapping format string → :class:`~pathlib.Path`.
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        saved: dict[str, Path] = {}

        ext_map = {"markdown": ".md", "html": ".html", "plain": ".txt"}
        for fmt, text in content.items():
            if not text:
                continue
            ext = ext_map.get(fmt, f".{fmt}")
            path = output_dir / f"{filename_base}{ext}"
            path.write_text(text, encoding="utf-8")
            saved[fmt] = path
            self.logger.info("Saved %s CV → %s", fmt, path)

        return saved

    # ── Utilities ──────────────────────────────────────────────────────────────

    def _estimate_years_experience(self, profile: CandidateProfile) -> int:
        """Rough estimate of total work experience years from profile."""
        if not profile.work_experience:
            return 0
        total = 0
        for exp in profile.work_experience:
            try:
                start_year = int(exp.start_date[:4])
                if exp.end_date:
                    end_year = int(exp.end_date[:4])
                else:
                    end_year = datetime.date.today().year
                total += max(0, end_year - start_year)
            except (ValueError, IndexError):
                continue
        return total
