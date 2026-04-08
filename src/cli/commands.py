"""
CLI commands for Job Hunter NL.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Optional

import typer
import yaml

app = typer.Typer(
    name="job-hunter",
    help="Job Hunter NL — Automated job searching for the Dutch labor market",
)

logger = logging.getLogger("cli")


def _load_filters_config() -> dict:
    """Load filters configuration from default path."""
    filters_path = Path("config/filters.yaml")
    if filters_path.exists():
        with open(filters_path) as f:
            return yaml.safe_load(f) or {}
    return {}


def _load_jobs_from_file(path: Path) -> list:
    """Load jobs list from a JSON file."""
    if not path.exists():
        typer.echo(f"[ERROR] Input file not found: {path}", err=True)
        raise typer.Exit(code=1)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


@app.command("collect-jobs")
def collect_jobs(
    query: str = typer.Option(
        ..., "--query", "-q", help="Search query, e.g. 'productiemedewerker'"
    ),
    location: str = typer.Option(
        "Nederland", "--location", "-l", help="Location filter"
    ),
    max_results: int = typer.Option(
        50, "--max-results", "-n", help="Max results per source"
    ),
    output: Optional[Path] = typer.Option(
        None, "--output", "-o", help="Output JSON path"
    ),
) -> None:
    """Collect job listings from all enabled sources."""
    from config.settings import get_settings
    from src.pipeline.scam_detector import ScamDetector

    settings = get_settings()
    settings.ensure_dirs()

    out_path = output or (settings.RAW_DIR / "jobs_raw.json")
    filters_config = _load_filters_config()

    typer.echo(f"[INFO] Collecting jobs for query='{query}' location='{location}'...")

    queries = [q.strip() for q in query.split(",") if q.strip()]
    all_jobs: list = []

    async def _collect() -> list:
        """Run all enabled source adapters concurrently."""
        from src.sources.indeed_nl import IndeedNLSource
        from src.sources.nationale_vacaturebank import NationaleVacaturebankSource
        from src.sources.werk_nl import WerkNLSource

        sources = [
            IndeedNLSource(settings, filters_config),
            NationaleVacaturebankSource(settings, filters_config),
            WerkNLSource(settings, filters_config),
        ]

        results: list = []
        for source in sources:
            for q in queries:
                try:
                    jobs = await source.search(q, location=location, max_results=max_results)
                    results.extend(jobs)
                    typer.echo(
                        f"  [OK] {source.SOURCE_NAME}: {len(jobs)} jobs for '{q}'"
                    )
                except Exception as exc:  # noqa: BLE001
                    typer.echo(
                        f"  [WARN] {source.SOURCE_NAME} failed for '{q}': {exc}",
                        err=True,
                    )
        return results

    try:
        all_jobs = asyncio.run(_collect())
    except Exception as exc:  # noqa: BLE001
        typer.echo(f"[ERROR] Collection failed: {exc}", err=True)
        raise typer.Exit(code=1)

    # Run scam detector on collected jobs
    if all_jobs:
        detector = ScamDetector()
        all_jobs = detector.analyze_batch(all_jobs)

    # Deduplicate by source_job_id
    seen_ids: set[str] = set()
    unique_jobs = []
    for job in all_jobs:
        job_id = f"{job.source}:{job.source_job_id}"
        if job_id not in seen_ids:
            seen_ids.add(job_id)
            unique_jobs.append(job)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump([j.model_dump(mode="json") for j in unique_jobs], f, ensure_ascii=False, indent=2, default=str)

    typer.echo(f"[DONE] {len(unique_jobs)} unique jobs saved → {out_path}")


@app.command("filter-jobs")
def filter_jobs(
    input: Path = typer.Option(
        Path("data/raw/jobs_raw.json"), "--input", "-i", help="Input JSON file"
    ),
    output: Optional[Path] = typer.Option(
        None, "--output", "-o", help="Output JSON path"
    ),
) -> None:
    """Apply filters to collected jobs."""
    from config.settings import get_settings
    from src.models.job_posting import JobPosting
    from src.pipeline.filter_engine import FilterEngine
    from src.pipeline.ranking import JobRanker

    settings = get_settings()
    settings.ensure_dirs()

    out_path = output or (settings.PROCESSED_DIR / "jobs_filtered.json")
    filters_config = _load_filters_config()

    raw_data = _load_jobs_from_file(input)
    if not raw_data:
        typer.echo("[WARN] No jobs found in input file.")
        raise typer.Exit(code=0)

    typer.echo(f"[INFO] Filtering {len(raw_data)} jobs...")

    jobs = [JobPosting.model_validate(d) for d in raw_data]

    engine = FilterEngine(filters_config)
    engine.apply_filters(jobs)

    ranker = JobRanker(filters_config)
    ranker.rank(jobs)

    accepted = [j for j in jobs if not j.is_rejected]
    rejected = [j for j in jobs if j.is_rejected]

    typer.echo(f"  Accepted: {len(accepted)}  Rejected: {len(rejected)}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(
            [j.model_dump(mode="json") for j in jobs],
            f,
            ensure_ascii=False,
            indent=2,
            default=str,
        )

    typer.echo(f"[DONE] Filtered jobs saved → {out_path}")


@app.command("export-jobs")
def export_jobs(
    input: Path = typer.Option(
        Path("data/processed/jobs_filtered.json"), "--input", "-i"
    ),
    output_dir: Path = typer.Option(Path("data/outputs"), "--output-dir"),
) -> None:
    """Export filtered jobs to CSV, HTML report, and JSON."""
    import csv
    from config.settings import get_settings
    from src.models.job_posting import JobPosting

    settings = get_settings()
    raw_data = _load_jobs_from_file(input)
    if not raw_data:
        typer.echo("[WARN] No jobs to export.")
        raise typer.Exit(code=0)

    jobs = [JobPosting.model_validate(d) for d in raw_data]
    accepted = [j for j in jobs if not j.is_rejected]

    output_dir.mkdir(parents=True, exist_ok=True)

    # ── CSV export ────────────────────────────────────────────────────────────
    csv_path = output_dir / "jobs_report.csv"
    fieldnames = [
        "title", "company_name", "location", "salary_min_monthly",
        "salary_max_monthly", "overall_rank_score", "scam_risk_score",
        "autonomy_score", "customer_contact_score", "url",
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for job in accepted:
            writer.writerow({f: getattr(job, f, "") for f in fieldnames})

    # ── HTML report ───────────────────────────────────────────────────────────
    html_path = output_dir / "jobs_report.html"
    rows_html = ""
    for job in accepted:
        salary_str = (
            f"€{job.salary_min_monthly:,.0f}"
            if job.salary_min_monthly
            else "–"
        )
        rows_html += (
            f"<tr>"
            f"<td><a href='{job.url}' target='_blank'>{job.title}</a></td>"
            f"<td>{job.company_name or '–'}</td>"
            f"<td>{job.location or '–'}</td>"
            f"<td>{salary_str}</td>"
            f"<td>{job.overall_rank_score:.0f}</td>"
            f"<td>{job.scam_risk_score:.0f}</td>"
            f"</tr>\n"
        )
    html_content = f"""<!DOCTYPE html>
<html lang="nl">
<head><meta charset="UTF-8"><title>Job Hunter NL — Report</title>
<style>
  body {{ font-family: Arial, sans-serif; margin: 2em; }}
  table {{ border-collapse: collapse; width: 100%; }}
  th, td {{ border: 1px solid #ccc; padding: 8px; text-align: left; }}
  th {{ background: #4a90d9; color: white; }}
  tr:nth-child(even) {{ background: #f9f9f9; }}
</style></head>
<body>
<h1>Job Hunter NL — {len(accepted)} Accepted Jobs</h1>
<table>
  <thead><tr>
    <th>Title</th><th>Company</th><th>Location</th>
    <th>Salary</th><th>Rank</th><th>Scam Risk</th>
  </tr></thead>
  <tbody>{rows_html}</tbody>
</table>
</body></html>"""
    html_path.write_text(html_content, encoding="utf-8")

    # ── JSON export ───────────────────────────────────────────────────────────
    json_path = output_dir / "jobs_accepted.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(
            [j.model_dump(mode="json") for j in accepted],
            f,
            ensure_ascii=False,
            indent=2,
            default=str,
        )

    typer.echo(f"[DONE] Exported {len(accepted)} jobs:")
    typer.echo(f"  CSV  → {csv_path}")
    typer.echo(f"  HTML → {html_path}")
    typer.echo(f"  JSON → {json_path}")


@app.command("update-cv")
def update_cv(
    profile: Path = typer.Option(
        ..., "--profile", "-p", help="Path to candidate_profile.yaml"
    ),
    cv: Optional[Path] = typer.Option(None, "--cv", help="Path to existing master CV"),
    output_dir: Path = typer.Option(Path("data/outputs"), "--output-dir"),
) -> None:
    """Generate ATS-optimized master CV from candidate profile."""
    from src.documents.cv_updater import CVUpdater

    if not profile.exists():
        typer.echo(f"[ERROR] Profile not found: {profile}", err=True)
        raise typer.Exit(code=1)

    updater = CVUpdater()
    candidate = updater.load_profile(profile)
    typer.echo(f"[INFO] Generating master CV for {candidate.full_name}...")

    cv_content = updater.generate_master_cv(candidate)

    safe_name = candidate.full_name.lower().replace(" ", "_")
    saved = updater.save_cv(cv_content, output_dir, f"{safe_name}_master_cv")

    typer.echo("[DONE] Master CV saved:")
    for fmt, path in saved.items():
        typer.echo(f"  {fmt:10s} → {path}")


@app.command("tailor-cv")
def tailor_cv(
    job: Path = typer.Option(..., "--job", "-j", help="Path to job JSON file"),
    profile: Path = typer.Option(
        Path("data/templates/candidate_profile_example.yaml"),
        "--profile",
        "-p",
    ),
    output_dir: Path = typer.Option(Path("data/outputs"), "--output-dir"),
) -> None:
    """Generate tailored CV for a specific job."""
    from src.documents.cv_updater import CVUpdater
    from src.models.job_posting import JobPosting

    if not job.exists():
        typer.echo(f"[ERROR] Job file not found: {job}", err=True)
        raise typer.Exit(code=1)
    if not profile.exists():
        typer.echo(f"[ERROR] Profile not found: {profile}", err=True)
        raise typer.Exit(code=1)

    with open(job, encoding="utf-8") as f:
        job_data = json.load(f)
    job_obj = JobPosting.model_validate(job_data)

    updater = CVUpdater()
    candidate = updater.load_profile(profile)

    typer.echo(f"[INFO] Tailoring CV for '{job_obj.title}' at '{job_obj.company_name}'...")
    tailored = updater.tailor_cv_for_job(candidate, job_obj)

    output_dir.mkdir(parents=True, exist_ok=True)
    safe_name = candidate.full_name.lower().replace(" ", "_")
    safe_job = job_obj.source_job_id.replace("/", "_")
    out_path = output_dir / f"{safe_name}_tailored_{safe_job}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(tailored.model_dump(mode="json"), f, ensure_ascii=False, indent=2, default=str)

    typer.echo(f"[DONE] Tailored CV saved → {out_path}")
    typer.echo(f"  Matched keywords: {', '.join(tailored.matched_keywords[:10])}")


@app.command("generate-cover-letter")
def generate_cover_letter(
    job: Path = typer.Option(..., "--job", "-j", help="Path to job JSON file"),
    profile: Path = typer.Option(
        Path("data/templates/candidate_profile_example.yaml"),
        "--profile",
        "-p",
    ),
    output_dir: Path = typer.Option(Path("data/outputs"), "--output-dir"),
) -> None:
    """Generate professional cover letter for a specific job."""
    from src.documents.cover_letter_generator import CoverLetterGenerator
    from src.documents.cv_updater import CVUpdater
    from src.models.job_posting import JobPosting

    if not job.exists():
        typer.echo(f"[ERROR] Job file not found: {job}", err=True)
        raise typer.Exit(code=1)
    if not profile.exists():
        typer.echo(f"[ERROR] Profile not found: {profile}", err=True)
        raise typer.Exit(code=1)

    with open(job, encoding="utf-8") as f:
        job_data = json.load(f)
    job_obj = JobPosting.model_validate(job_data)

    updater = CVUpdater()
    candidate = updater.load_profile(profile)

    generator = CoverLetterGenerator()
    typer.echo(
        f"[INFO] Generating cover letter for '{job_obj.title}' at '{job_obj.company_name}'..."
    )
    letter = generator.generate(candidate, job_obj)

    output_dir.mkdir(parents=True, exist_ok=True)
    safe_name = candidate.full_name.lower().replace(" ", "_")
    safe_job = job_obj.source_job_id.replace("/", "_")
    base = f"{safe_name}_cover_letter_{safe_job}"

    txt_path = output_dir / f"{base}.txt"
    txt_path.write_text(letter.body, encoding="utf-8")

    json_path = output_dir / f"{base}.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(letter.model_dump(mode="json"), f, ensure_ascii=False, indent=2, default=str)

    typer.echo(f"[DONE] Cover letter ({letter.language.upper()}) saved:")
    typer.echo(f"  Text → {txt_path}")
    typer.echo(f"  JSON → {json_path}")
    typer.echo(f"  Words: {letter.word_count}")


@app.command("run-all")
def run_all(
    query: str = typer.Option(
        "productiemedewerker,magazijnmedewerker,orderpicker",
        "--query",
        "-q",
    ),
    location: str = typer.Option("Nederland", "--location", "-l"),
    profile: Path = typer.Option(
        Path("data/templates/candidate_profile_example.yaml"),
        "--profile",
        "-p",
    ),
    output_dir: Path = typer.Option(Path("data/outputs"), "--output-dir"),
    max_results: int = typer.Option(50, "--max-results"),
) -> None:
    """Run the complete pipeline: collect → filter → rank → export."""
    from config.settings import get_settings
    from src.documents.cover_letter_generator import CoverLetterGenerator
    from src.documents.cv_updater import CVUpdater
    from src.models.job_posting import JobPosting
    from src.pipeline.filter_engine import FilterEngine
    from src.pipeline.ranking import JobRanker
    from src.pipeline.scam_detector import ScamDetector

    settings = get_settings()
    settings.ensure_dirs()
    output_dir.mkdir(parents=True, exist_ok=True)

    filters_config = _load_filters_config()
    queries = [q.strip() for q in query.split(",") if q.strip()]

    typer.echo("=" * 60)
    typer.echo("Job Hunter NL — Full Pipeline")
    typer.echo("=" * 60)

    # ── Step 1: Collect ───────────────────────────────────────────────────────
    typer.echo(f"\n[1/5] Collecting jobs for: {', '.join(queries)}")

    async def _collect_all() -> list:
        from src.sources.indeed_nl import IndeedNLSource
        from src.sources.nationale_vacaturebank import NationaleVacaturebankSource
        from src.sources.werk_nl import WerkNLSource

        sources = [
            IndeedNLSource(settings, filters_config),
            NationaleVacaturebankSource(settings, filters_config),
            WerkNLSource(settings, filters_config),
        ]
        results: list = []
        for source in sources:
            for q in queries:
                try:
                    jobs = await source.search(q, location=location, max_results=max_results)
                    results.extend(jobs)
                    typer.echo(f"  {source.SOURCE_NAME}: {len(jobs)} jobs for '{q}'")
                except Exception as exc:  # noqa: BLE001
                    typer.echo(f"  [WARN] {source.SOURCE_NAME}/{q}: {exc}", err=True)
        return results

    try:
        raw_jobs = asyncio.run(_collect_all())
    except Exception as exc:  # noqa: BLE001
        typer.echo(f"[ERROR] Collection failed: {exc}", err=True)
        raise typer.Exit(code=1)

    # Deduplicate
    seen: set[str] = set()
    jobs: list[JobPosting] = []
    for job in raw_jobs:
        jid = f"{job.source}:{job.source_job_id}"
        if jid not in seen:
            seen.add(jid)
            jobs.append(job)

    typer.echo(f"  Total unique jobs collected: {len(jobs)}")

    # Save raw
    raw_path = settings.RAW_DIR / "jobs_raw.json"
    with open(raw_path, "w", encoding="utf-8") as f:
        json.dump([j.model_dump(mode="json") for j in jobs], f, ensure_ascii=False, indent=2, default=str)

    # ── Step 2: Scam detection ────────────────────────────────────────────────
    typer.echo("\n[2/5] Running scam detection...")
    detector = ScamDetector()
    detector.analyze_batch(jobs)
    high_risk = sum(1 for j in jobs if j.scam_risk_score >= 60)
    typer.echo(f"  High-risk jobs flagged: {high_risk}")

    # ── Step 3: Filter ────────────────────────────────────────────────────────
    typer.echo("\n[3/5] Applying filters...")
    engine = FilterEngine(filters_config)
    engine.apply_filters(jobs)
    accepted = [j for j in jobs if not j.is_rejected]
    typer.echo(f"  Accepted: {len(accepted)} / {len(jobs)}")

    # ── Step 4: Rank ──────────────────────────────────────────────────────────
    typer.echo("\n[4/5] Ranking jobs...")
    ranker = JobRanker(filters_config)
    ranker.rank(jobs)

    # Save processed
    processed_path = settings.PROCESSED_DIR / "jobs_filtered.json"
    with open(processed_path, "w", encoding="utf-8") as f:
        json.dump([j.model_dump(mode="json") for j in jobs], f, ensure_ascii=False, indent=2, default=str)

    # ── Step 5: Export ────────────────────────────────────────────────────────
    typer.echo("\n[5/5] Exporting results...")

    import csv

    csv_path = output_dir / "jobs_report.csv"
    fieldnames = [
        "title", "company_name", "location", "salary_min_monthly",
        "salary_max_monthly", "overall_rank_score", "scam_risk_score",
        "autonomy_score", "customer_contact_score", "url",
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for job in accepted:
            writer.writerow({f: getattr(job, f, "") for f in fieldnames})

    typer.echo(f"  CSV → {csv_path}")

    # Generate CV if profile exists
    if profile.exists():
        try:
            updater = CVUpdater()
            candidate = updater.load_profile(profile)
            cv_content = updater.generate_master_cv(candidate)
            safe_name = candidate.full_name.lower().replace(" ", "_")
            updater.save_cv(cv_content, output_dir, f"{safe_name}_master_cv")
            typer.echo(f"  Master CV → {output_dir}/{safe_name}_master_cv.md")

            # Generate cover letters for top 3 accepted jobs
            if accepted:
                generator = CoverLetterGenerator()
                top_jobs = sorted(accepted, key=lambda j: j.overall_rank_score, reverse=True)[:3]
                for top_job in top_jobs:
                    try:
                        letter = generator.generate(candidate, top_job)
                        safe_job = top_job.source_job_id.replace("/", "_")
                        lpath = output_dir / f"{safe_name}_cover_{safe_job}.txt"
                        lpath.write_text(letter.body, encoding="utf-8")
                        typer.echo(f"  Cover letter → {lpath}")
                    except Exception as exc:  # noqa: BLE001
                        typer.echo(f"  [WARN] Cover letter failed for {top_job.title}: {exc}", err=True)
        except Exception as exc:  # noqa: BLE001
            typer.echo(f"  [WARN] Document generation failed: {exc}", err=True)
    else:
        typer.echo(f"  [SKIP] Profile not found: {profile}")

    typer.echo("\n" + "=" * 60)
    typer.echo(f"Pipeline complete! {len(accepted)} jobs accepted.")
    typer.echo(f"Results in: {output_dir}")
    typer.echo("=" * 60)
