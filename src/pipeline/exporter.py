"""
Export filtered and ranked jobs to various output formats.

Outputs:
- jobs_filtered.csv         — accepted jobs with key fields
- jobs_filtered.json        — accepted jobs as JSON array
- jobs_report.html          — sortable DataTables report (all jobs, rejected grayed)
- jobs_rejected.json        — rejected jobs with rejection_reasons
- audit_report.json         — run statistics and per-source breakdown
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from jinja2 import Environment, select_autoescape

from src.models.job_posting import JobPosting
from src.utils.logger import get_logger

# ── Inline HTML template ──────────────────────────────────────────────────────
_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="nl">
<head>
<meta charset="UTF-8">
<title>Job Hunter NL — Report {{ date }}</title>
<link rel="stylesheet" href="https://cdn.datatables.net/1.13.7/css/jquery.dataTables.min.css">
<style>
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; margin: 20px; background: #f5f5f5; }
.container { max-width: 1400px; margin: 0 auto; }
h1 { color: #2c3e50; }
.stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin-bottom: 24px; }
.stat-card { background: white; padding: 16px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }
.stat-value { font-size: 2em; font-weight: bold; color: #3498db; }
.stat-label { color: #666; }
table.dataTable { background: white; }
.score-high { color: #27ae60; font-weight: bold; }
.score-med  { color: #f39c12; }
.score-low  { color: #e74c3c; }
.rejected   { opacity: 0.5; background: #fafafa !important; }
</style>
</head>
<body>
<div class="container">
<h1>🎯 Job Hunter NL — Report {{ date }}</h1>
<div class="stats">
  <div class="stat-card"><div class="stat-value">{{ stats.total }}</div><div class="stat-label">Total found</div></div>
  <div class="stat-card"><div class="stat-value">{{ stats.accepted }}</div><div class="stat-label">Accepted</div></div>
  <div class="stat-card"><div class="stat-value">{{ stats.rejected }}</div><div class="stat-label">Rejected</div></div>
  <div class="stat-card"><div class="stat-value">{{ stats.avg_salary }}</div><div class="stat-label">Avg salary (accepted)</div></div>
</div>
<table id="jobs" class="display" style="width:100%">
<thead><tr>
  <th>Rank</th><th>Title</th><th>Company</th><th>Location</th><th>Salary</th>
  <th>Score</th><th>Autonomy</th><th>Scam Risk</th><th>Source</th><th>Date</th><th>Link</th>
</tr></thead>
<tbody>
{% for job in jobs %}
<tr class="{{ 'rejected' if job.is_rejected else '' }}">
  <td>{{ loop.index }}</td>
  <td>{{ job.title | e }}</td>
  <td>{{ (job.company_name or '—') | e }}</td>
  <td>{{ (job.location or '—') | e }}</td>
  <td>
    {%- if job.salary_min_monthly and job.salary_max_monthly -%}
      €{{ '%.0f'|format(job.salary_min_monthly) }}–€{{ '%.0f'|format(job.salary_max_monthly) }}
    {%- elif job.salary_min_monthly -%}
      €{{ '%.0f'|format(job.salary_min_monthly) }}+
    {%- elif job.salary_max_monthly -%}
      ≤€{{ '%.0f'|format(job.salary_max_monthly) }}
    {%- else -%}—
    {%- endif -%}
  </td>
  <td class="{{ 'score-high' if job.overall_rank_score >= 70 else ('score-med' if job.overall_rank_score >= 40 else 'score-low') }}">
    {{ '%.0f'|format(job.overall_rank_score) }}
  </td>
  <td>{{ '%.0f'|format(job.autonomy_score) }}</td>
  <td class="{{ 'score-low' if job.scam_risk_score >= 60 else ('score-med' if job.scam_risk_score >= 30 else 'score-high') }}">
    {{ '%.0f'|format(job.scam_risk_score) }}
  </td>
  <td>{{ job.source | e }}</td>
  <td>{{ job.posting_date.strftime('%d-%m-%Y') if job.posting_date else '—' }}</td>
  <td><a href="{{ job.url | e }}" target="_blank" rel="noopener noreferrer">Open</a></td>
</tr>
{% endfor %}
</tbody>
</table>
</div>
<script src="https://code.jquery.com/jquery-3.7.1.min.js"></script>
<script src="https://cdn.datatables.net/1.13.7/js/jquery.dataTables.min.js"></script>
<script>
$(document).ready(function() {
  $('#jobs').DataTable({ order: [[5, 'desc']], pageLength: 50 });
});
</script>
</body>
</html>
"""

# CSV columns to export (order matters)
_CSV_COLUMNS: list[str] = [
    "rank",
    "title",
    "company_name",
    "location",
    "province",
    "employment_type",
    "remote_type",
    "salary_min_monthly",
    "salary_max_monthly",
    "salary_raw",
    "overall_rank_score",
    "autonomy_score",
    "customer_contact_score",
    "scam_risk_score",
    "language",
    "source",
    "posting_date",
    "scrape_date",
    "url",
]


def _to_isoformat(dt: Optional[datetime]) -> Optional[str]:
    """Return ISO-8601 string or None."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _job_to_dict(job: JobPosting, rank: int = 0) -> dict[str, Any]:
    """Serialise a :class:`JobPosting` to a plain dict suitable for JSON/CSV."""
    return {
        "rank": rank,
        "title": job.title,
        "company_name": job.company_name,
        "location": job.location,
        "province": job.province,
        "employment_type": job.employment_type,
        "full_time_boolean": job.full_time_boolean,
        "remote_type": job.remote_type,
        "salary_min_monthly": job.salary_min_monthly,
        "salary_max_monthly": job.salary_max_monthly,
        "salary_raw": job.salary_raw,
        "salary_currency": job.salary_currency,
        "has_salary": job.has_salary,
        "language": job.language,
        "overall_rank_score": round(job.overall_rank_score, 2),
        "autonomy_score": round(job.autonomy_score, 2),
        "customer_contact_score": round(job.customer_contact_score, 2),
        "scam_risk_score": round(job.scam_risk_score, 2),
        "quality_score": round(job.quality_score, 2),
        "relevance_score": round(job.relevance_score, 2),
        "is_rejected": job.is_rejected,
        "rejection_reasons": job.rejection_reasons,
        "matched_filters": job.matched_filters,
        "suspicious_flags": job.suspicious_flags,
        "duplicate_cluster_id": job.duplicate_cluster_id,
        "source": job.source,
        "source_job_id": job.source_job_id,
        "url": job.url,
        "posting_date": _to_isoformat(job.posting_date),
        "scrape_date": _to_isoformat(job.scrape_date),
    }


class JobExporter:
    """Writes pipeline results to multiple output formats."""

    def __init__(self, output_dir: Path) -> None:
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.logger = get_logger("pipeline.exporter")
        self._jinja_env = Environment(autoescape=select_autoescape(["html"]))

    # ── Public API ────────────────────────────────────────────────────────────

    def export_all(self, jobs: list[JobPosting]) -> dict[str, Path]:
        """Export to all formats and return a mapping of format→file path."""
        accepted = [j for j in jobs if not j.is_rejected]
        rejected = [j for j in jobs if j.is_rejected]

        paths: dict[str, Path] = {}
        paths["csv"] = self._export_csv(accepted)
        paths["json"] = self._export_json(accepted)
        paths["html"] = self._export_html(jobs)
        paths["rejected_json"] = self._export_rejected(rejected)
        paths["audit"] = self._export_audit(jobs)

        self.logger.info(
            "Exported %d accepted / %d rejected jobs to %s",
            len(accepted),
            len(rejected),
            self.output_dir,
        )
        for fmt, path in paths.items():
            self.logger.debug("  %s → %s", fmt, path)
        return paths

    # ── Format-specific exporters ─────────────────────────────────────────────

    def _export_csv(self, jobs: list[JobPosting]) -> Path:
        """Write accepted jobs to jobs_filtered.csv."""
        path = self.output_dir / "jobs_filtered.csv"
        if not jobs:
            path.write_text("", encoding="utf-8")
            return path

        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=_CSV_COLUMNS, extrasaction="ignore")
            writer.writeheader()
            for rank, job in enumerate(jobs, start=1):
                row = _job_to_dict(job, rank=rank)
                row["posting_date"] = (
                    job.posting_date.strftime("%Y-%m-%d") if job.posting_date else ""
                )
                row["scrape_date"] = (
                    job.scrape_date.strftime("%Y-%m-%d") if job.scrape_date else ""
                )
                writer.writerow(row)
        return path

    def _export_json(self, jobs: list[JobPosting]) -> Path:
        """Write accepted jobs to jobs_filtered.json."""
        path = self.output_dir / "jobs_filtered.json"
        data = [_job_to_dict(job, rank=i + 1) for i, job in enumerate(jobs)]
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def _export_html(self, jobs: list[JobPosting]) -> Path:
        """Write full report (accepted + rejected) to jobs_report.html."""
        path = self.output_dir / "jobs_report.html"

        accepted = [j for j in jobs if not j.is_rejected]
        rejected = [j for j in jobs if j.is_rejected]

        # Average salary among accepted jobs that have salary data
        salaries = [j.salary_midpoint for j in accepted if j.salary_midpoint is not None]
        avg_salary_str = f"€{sum(salaries)/len(salaries):,.0f}" if salaries else "—"

        stats = {
            "total": len(jobs),
            "accepted": len(accepted),
            "rejected": len(rejected),
            "avg_salary": avg_salary_str,
        }

        template = self._jinja_env.from_string(_HTML_TEMPLATE)
        html = template.render(
            date=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            jobs=jobs,
            stats=stats,
        )
        path.write_text(html, encoding="utf-8")
        return path

    def _export_rejected(self, jobs: list[JobPosting]) -> Path:
        """Write rejected jobs with their reasons to jobs_rejected.json."""
        path = self.output_dir / "jobs_rejected.json"
        data = [
            {
                **_job_to_dict(job),
                "rejection_reasons": job.rejection_reasons,
            }
            for job in jobs
        ]
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def _export_audit(self, jobs: list[JobPosting]) -> Path:
        """Write a machine-readable audit report to audit_report.json."""
        path = self.output_dir / "audit_report.json"

        accepted = [j for j in jobs if not j.is_rejected]
        rejected = [j for j in jobs if j.is_rejected]

        # Per-source breakdown
        sources: dict[str, dict[str, int]] = {}
        for job in jobs:
            entry = sources.setdefault(job.source, {"total": 0, "accepted": 0, "rejected": 0})
            entry["total"] += 1
            if job.is_rejected:
                entry["rejected"] += 1
            else:
                entry["accepted"] += 1

        # Rejection reason frequency
        reason_freq: dict[str, int] = {}
        for job in rejected:
            for reason in job.rejection_reasons:
                reason_freq[reason] = reason_freq.get(reason, 0) + 1
        top_reasons = sorted(reason_freq.items(), key=lambda x: x[1], reverse=True)

        # Scam flags frequency
        flag_freq: dict[str, int] = {}
        for job in jobs:
            for flag in job.suspicious_flags:
                flag_freq[flag] = flag_freq.get(flag, 0) + 1

        salaries = [j.salary_midpoint for j in accepted if j.salary_midpoint is not None]

        audit: dict[str, Any] = {
            "generated_at": _to_isoformat(datetime.now(timezone.utc)),
            "summary": {
                "total_jobs": len(jobs),
                "accepted_jobs": len(accepted),
                "rejected_jobs": len(rejected),
                "acceptance_rate": round(len(accepted) / max(len(jobs), 1) * 100, 1),
                "jobs_with_salary": sum(1 for j in accepted if j.has_salary),
                "avg_salary_midpoint": round(sum(salaries) / len(salaries), 2) if salaries else None,
                "avg_rank_score": round(
                    sum(j.overall_rank_score for j in accepted) / max(len(accepted), 1), 2
                ),
                "high_scam_risk_count": sum(1 for j in jobs if j.scam_risk_score >= 60),
            },
            "sources": sources,
            "top_rejection_reasons": [
                {"reason": r, "count": c} for r, c in top_reasons[:20]
            ],
            "scam_flag_frequency": [
                {"flag": f, "count": c}
                for f, c in sorted(flag_freq.items(), key=lambda x: x[1], reverse=True)
            ],
        }

        path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        return path
