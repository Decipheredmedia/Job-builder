"""Tests for CV generation and ATS optimization."""
import pytest
import yaml
from pathlib import Path
from src.documents.cv_updater import CVUpdater
from src.documents.ats_optimizer import ATSOptimizer
from src.models.candidate_profile import CandidateProfile
from src.models.job_posting import JobPosting


@pytest.fixture
def profile():
    profile_path = Path("data/templates/candidate_profile_example.yaml")
    with open(profile_path) as f:
        data = yaml.safe_load(f)
    return CandidateProfile(**data)


@pytest.fixture
def job():
    return JobPosting(
        source="test",
        source_job_id="test_cv_001",
        url="https://example.com/job/cv_test",
        title="Senior Magazijnmedewerker",
        company_name="Kuehne+Nagel",
        location="Rotterdam",
        language="nl",
        description_clean=(
            "Wij zoeken een ervaren magazijnmedewerker met reachtruck certificaat. "
            "Zelfstandig werken. WMS ervaring vereist. SAP kennis is een pre. "
            "Orderpicking en voorraadbeheer. VCA certificaat gewenst."
        ),
        requirements=["reachtruck", "WMS", "SAP", "orderpicking", "zelfstandig"],
    )


@pytest.fixture
def updater():
    return CVUpdater()


@pytest.fixture
def ats():
    return ATSOptimizer()


class TestMasterCVGeneration:
    def test_generates_markdown_output(self, updater, profile):
        result = updater.generate_master_cv(profile)
        assert "markdown" in result
        assert len(result["markdown"]) > 100

    def test_cv_contains_full_name(self, updater, profile):
        result = updater.generate_master_cv(profile)
        assert profile.full_name in result["markdown"]

    def test_cv_has_required_sections(self, updater, profile):
        result = updater.generate_master_cv(profile)
        md = result["markdown"].lower()
        assert "werkervaring" in md or "work experience" in md
        assert "opleiding" in md or "education" in md
        assert "vaardigheden" in md or "skills" in md

    def test_cv_contains_work_experience(self, updater, profile):
        result = updater.generate_master_cv(profile)
        for exp in profile.work_experience:
            assert exp.company in result["markdown"]

    def test_html_output_is_valid(self, updater, profile):
        result = updater.generate_master_cv(profile)
        assert "html" in result
        html = result["html"]
        assert "<" in html and ">" in html
        assert profile.full_name in html

    def test_plain_text_output(self, updater, profile):
        result = updater.generate_master_cv(profile)
        assert "plain" in result
        assert profile.full_name in result["plain"]


class TestTailoredCV:
    def test_tailor_cv_returns_model(self, updater, profile, job):
        tailored = updater.tailor_cv_for_job(profile, job)
        assert tailored is not None
        assert tailored.job_id == job.source_job_id

    def test_tailored_cv_has_matched_keywords(self, updater, profile, job):
        tailored = updater.tailor_cv_for_job(profile, job)
        assert len(tailored.matched_keywords) > 0

    def test_tailored_cv_has_sections(self, updater, profile, job):
        tailored = updater.tailor_cv_for_job(profile, job)
        assert len(tailored.sections) > 0


class TestATSOptimizer:
    def test_extract_job_keywords(self, ats, job):
        keywords = ats.extract_job_keywords(job)
        assert len(keywords) > 0

    def test_keyword_coverage_structure(self, ats, profile, job):
        keywords = ats.extract_job_keywords(job)
        coverage = ats.compute_keyword_coverage(profile, keywords)
        assert "matched" in coverage
        assert "missing" in coverage
        assert "coverage_pct" in coverage
        assert 0 <= coverage["coverage_pct"] <= 100

    def test_ats_score_on_generated_cv(self, ats, updater, profile):
        cv = updater.generate_master_cv(profile)
        score_data = ats.score_cv_ats_compatibility(cv["markdown"])
        assert "score" in score_data
        assert 0 <= score_data["score"] <= 100
        assert "issues" in score_data
        assert "recommendations" in score_data

    def test_load_profile_from_yaml(self, updater):
        profile_path = Path("data/templates/candidate_profile_example.yaml")
        loaded = updater.load_profile(profile_path)
        assert loaded is not None
        assert loaded.full_name != ""
