"""Tests for cover letter generation."""
import pytest
import yaml
from pathlib import Path
from src.documents.cover_letter_generator import CoverLetterGenerator
from src.models.candidate_profile import CandidateProfile
from src.models.job_posting import JobPosting


@pytest.fixture
def profile():
    profile_path = Path("data/templates/candidate_profile_example.yaml")
    with open(profile_path) as f:
        data = yaml.safe_load(f)
    return CandidateProfile(**data)


@pytest.fixture
def dutch_job():
    return JobPosting(
        source="indeed_nl",
        source_job_id="ind_001",
        url="https://nl.indeed.com/job/001",
        title="Magazijnmedewerker met reachtruck",
        company_name="PostNL Logistics B.V.",
        location="Rotterdam",
        language="nl",
        description_clean=(
            "Wij zoeken een zelfstandige magazijnmedewerker. "
            "Ervaring met reachtruck vereist. Zelfstandig werken in ons DC."
        ),
        salary_min_monthly=2900.0,
    )


@pytest.fixture
def english_job():
    return JobPosting(
        source="linkedin_jobs",
        source_job_id="li_001",
        url="https://linkedin.com/jobs/001",
        title="Warehouse Operator",
        company_name="Amazon Logistics Netherlands",
        location="Tilburg",
        language="en",
        description_clean=(
            "We are looking for a warehouse operator. "
            "Forklift experience preferred. Independent work."
        ),
        salary_min_monthly=2800.0,
    )


@pytest.fixture
def generator():
    return CoverLetterGenerator()


class TestCoverLetterLanguage:
    def test_generates_dutch_letter_for_dutch_job(self, generator, profile, dutch_job):
        letter = generator.generate(profile, dutch_job)
        assert letter.language == "nl"

    def test_generates_english_letter_for_english_job(self, generator, profile, english_job):
        letter = generator.generate(profile, english_job)
        assert letter.language == "en"


class TestCoverLetterContent:
    def test_letter_word_count_in_range(self, generator, profile, dutch_job):
        letter = generator.generate(profile, dutch_job)
        word_count = len(letter.body.split())
        assert 150 <= word_count <= 600, f"Word count {word_count} out of expected range"

    def test_letter_contains_candidate_name(self, generator, profile, dutch_job):
        letter = generator.generate(profile, dutch_job)
        assert profile.full_name in letter.body

    def test_letter_contains_company_name(self, generator, profile, dutch_job):
        letter = generator.generate(profile, dutch_job)
        assert dutch_job.company_name in letter.body

    def test_letter_contains_job_title_or_role(self, generator, profile, dutch_job):
        letter = generator.generate(profile, dutch_job)
        assert (
            dutch_job.title in letter.body
            or "magazijn" in letter.body.lower()
            or "reachtruck" in letter.body.lower()
        )

    def test_no_unreplaced_placeholders(self, generator, profile, dutch_job):
        letter = generator.generate(profile, dutch_job)
        assert "{{" not in letter.body
        assert "}}" not in letter.body
        assert "[INSERT" not in letter.body.upper()
        assert "TODO" not in letter.body.upper()

    def test_letter_has_greeting(self, generator, profile, dutch_job):
        letter = generator.generate(profile, dutch_job)
        assert "geachte" in letter.body.lower() or "dear" in letter.body.lower()

    def test_letter_has_closing(self, generator, profile, dutch_job):
        letter = generator.generate(profile, dutch_job)
        assert any(
            word in letter.body.lower()
            for word in ["groet", "regards", "sincerely", "vriendelijk"]
        )

    def test_english_letter_no_dutch_greeting(self, generator, profile, english_job):
        letter = generator.generate(profile, english_job)
        assert "geachte" not in letter.body.lower()

    def test_word_count_field_matches_body(self, generator, profile, dutch_job):
        letter = generator.generate(profile, dutch_job)
        actual_count = len(letter.body.split())
        assert abs(letter.word_count - actual_count) <= 5
