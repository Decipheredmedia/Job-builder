"""
Jinja2 template management and rendering.

Provides template strings for master CV, tailored CV, and cover letters
(Dutch and English), plus a TemplateRenderer that renders them.
"""
from __future__ import annotations

from jinja2 import Environment, BaseLoader

# ── Template strings ──────────────────────────────────────────────────────────

MASTER_CV_TEMPLATE = """\
# {{ profile.full_name }}

{{ profile.city or '' }}{% if profile.phone %} | {{ profile.phone }}{% endif %}{% if profile.email %} | {{ profile.email }}{% endif %}{% if profile.linkedin %} | {{ profile.linkedin }}{% endif %}

---

## Profiel / Profile
{{ profile.summary or '' }}

---

## Werkervaring / Work Experience
{% for exp in profile.work_experience %}
### {{ exp.job_title }} — {{ exp.company }}
*{{ exp.start_date }} – {{ exp.end_date if exp.end_date else 'heden' }}*

{% for line in exp.description %}- {{ line }}
{% endfor %}{% for ach in exp.achievements %}- ✓ {{ ach }}
{% endfor %}
{% endfor %}

---

## Opleiding / Education
{% for edu in profile.education %}
**{{ edu.degree }}**{% if edu.field_of_study %} — {{ edu.field_of_study }}{% endif %}
{{ edu.institution }}{% if edu.end_year %} ({{ edu.end_year }}){% endif %}
{% if edu.notes %}*{{ edu.notes }}*{% endif %}

{% endfor %}

---

## Vaardigheden / Skills
{% for skill in profile.skills %}- {{ skill }}
{% endfor %}

---

## Talen / Languages
{% for lang in profile.languages %}- {{ lang.name }}: {{ lang.level }}
{% endfor %}
{% if profile.certifications %}
---

## Certificaten / Certifications
{% for cert in profile.certifications %}- {{ cert.name }}{% if cert.issuer %} — {{ cert.issuer }}{% endif %}{% if cert.year %} ({{ cert.year }}){% endif %}
{% endfor %}
{% endif %}
"""

TAILORED_CV_TEMPLATE = """\
# {{ profile.full_name }}
*Sollicitatie voor: {{ job.title }} bij {{ job.company_name or 'het bedrijf' }}*

{{ profile.city or '' }}{% if profile.phone %} | {{ profile.phone }}{% endif %}{% if profile.email %} | {{ profile.email }}{% endif %}

---

## Profiel
{{ tailored_summary }}

**Kernkwaliteiten voor deze rol:** {{ matched_keywords | join(', ') }}

---

## Werkervaring
{% for exp in profile.work_experience %}
### {{ exp.job_title }} — {{ exp.company }}
*{{ exp.start_date }} – {{ exp.end_date if exp.end_date else 'heden' }}*

{% for line in exp.description %}- {{ line }}
{% endfor %}{% for ach in exp.achievements %}- ✓ {{ ach }}
{% endfor %}
{% endfor %}

---

## Opleiding
{% for edu in profile.education %}
**{{ edu.degree }}**{% if edu.field_of_study %} — {{ edu.field_of_study }}{% endif %} | {{ edu.institution }}{% if edu.end_year %} ({{ edu.end_year }}){% endif %}

{% endfor %}

---

## Vaardigheden
{{ matched_keywords | join(' • ') }}{% for skill in profile.skills %} • {{ skill }}{% endfor %}

---

## Talen
{% for lang in profile.languages %}{{ lang.name }} ({{ lang.level }})  {% endfor %}
{% if profile.certifications %}
---

## Certificaten / Certifications
{% for cert in profile.certifications %}- {{ cert.name }}{% if cert.issuer %} — {{ cert.issuer }}{% endif %}{% if cert.year %} ({{ cert.year }}){% endif %}
{% endfor %}
{% endif %}
"""

COVER_LETTER_NL_TEMPLATE = """\
{{ profile.city or '' }}, {{ date }}

**Sollicitatie: {{ job.title }}**
{% if job.company_name %}{{ job.company_name }}{% endif %}

---

Geachte heer/mevrouw,

{{ opening_paragraph }}

{{ body_paragraph_1 }}

{{ body_paragraph_2 }}

{{ closing_paragraph }}

Met vriendelijke groet,

**{{ profile.full_name }}**
{% if profile.phone %}T: {{ profile.phone }}
{% endif %}{% if profile.email %}E: {{ profile.email }}
{% endif %}{% if profile.linkedin %}LinkedIn: {{ profile.linkedin }}{% endif %}
"""

COVER_LETTER_EN_TEMPLATE = """\
{{ profile.city or '' }}, {{ date }}

**Application: {{ job.title }}**
{% if job.company_name %}{{ job.company_name }}{% endif %}

---

Dear Hiring Manager,

{{ opening_paragraph }}

{{ body_paragraph_1 }}

{{ body_paragraph_2 }}

{{ closing_paragraph }}

Kind regards,

**{{ profile.full_name }}**
{% if profile.phone %}T: {{ profile.phone }}
{% endif %}{% if profile.email %}E: {{ profile.email }}
{% endif %}{% if profile.linkedin %}LinkedIn: {{ profile.linkedin }}{% endif %}
"""


# ── Renderer ──────────────────────────────────────────────────────────────────

class TemplateRenderer:
    """Render Jinja2 templates to strings."""

    def __init__(self) -> None:
        self.env = Environment(loader=BaseLoader(), autoescape=False)

    def render(self, template_str: str, **context) -> str:
        """Render *template_str* with the given *context* keyword arguments."""
        template = self.env.from_string(template_str)
        return template.render(**context)

    def render_master_cv(self, profile) -> str:
        """Render the master ATS-optimized CV for *profile*."""
        return self.render(MASTER_CV_TEMPLATE, profile=profile)

    def render_tailored_cv(
        self,
        profile,
        job,
        tailored_summary: str,
        matched_keywords: list[str],
    ) -> str:
        """Render a job-tailored CV for *profile* targeting *job*."""
        return self.render(
            TAILORED_CV_TEMPLATE,
            profile=profile,
            job=job,
            tailored_summary=tailored_summary,
            matched_keywords=matched_keywords,
        )

    def render_cover_letter(
        self,
        profile,
        job,
        paragraphs: dict[str, str],
        language: str = "nl",
        date: str = "",
    ) -> str:
        """Render a cover letter in *language* ('nl' or 'en')."""
        template_str = COVER_LETTER_NL_TEMPLATE if language == "nl" else COVER_LETTER_EN_TEMPLATE
        return self.render(
            template_str,
            profile=profile,
            job=job,
            date=date,
            opening_paragraph=paragraphs.get("opening", ""),
            body_paragraph_1=paragraphs.get("body_1", ""),
            body_paragraph_2=paragraphs.get("body_2", ""),
            closing_paragraph=paragraphs.get("closing", ""),
        )
