"""Tests for filter_engine.py — salary, customer contact, and autonomy scoring."""
import pytest
import yaml
from src.pipeline.filter_engine import FilterEngine
from src.models.job_posting import JobPosting, EmploymentType


@pytest.fixture
def filters_config():
    with open("config/filters.yaml") as f:
        return yaml.safe_load(f)


@pytest.fixture
def filter_engine(filters_config):
    return FilterEngine(filters_config)


@pytest.fixture
def sample_job():
    return JobPosting(
        source="test",
        source_job_id="test_001",
        url="https://example.com/job/1",
        title="Magazijnmedewerker",
        company_name="Test Logistics B.V.",
        location="Rotterdam",
        employment_type=EmploymentType.FULLTIME,
        salary_min_monthly=2800.0,
        has_salary=True,
        description_clean=(
            "Zelfstandig werken in magazijn. Orderpicking, reachtruck rijden. "
            "Eigen tempo, geen micromanagement."
        ),
    )


class TestSalaryFilter:
    def test_job_above_minimum_passes(self, filter_engine, sample_job):
        sample_job.salary_min_monthly = 3000.0
        filter_engine.apply_filters([sample_job])
        assert not any("salary" in r.lower() for r in sample_job.rejection_reasons)

    def test_job_below_minimum_rejected(self, filter_engine, sample_job):
        sample_job.salary_min_monthly = 1500.0
        filter_engine.apply_filters([sample_job])
        assert any("salary" in r.lower() for r in sample_job.rejection_reasons)

    def test_no_salary_keep_low_rank(self, filter_engine, sample_job):
        sample_job.salary_min_monthly = None
        sample_job.has_salary = False
        filter_engine.apply_filters([sample_job])
        # With keep_low_rank, job should NOT be rejected for missing salary
        assert not any("no_salary" in r for r in sample_job.rejection_reasons)


class TestCustomerContactScoring:
    def test_customer_service_job_high_score(self, filter_engine, sample_job):
        sample_job.title = "Klantenservice Medewerker"
        sample_job.description_clean = (
            "Dagelijks klantencontact via telefoon en email. "
            "Customer service taken. Klantgericht werken."
        )
        filter_engine.apply_filters([sample_job])
        assert sample_job.customer_contact_score >= 30

    def test_warehouse_job_low_score(self, filter_engine, sample_job):
        filter_engine.apply_filters([sample_job])
        assert sample_job.customer_contact_score < 40

    def test_customer_contact_score_set(self, filter_engine, sample_job):
        filter_engine.apply_filters([sample_job])
        assert sample_job.customer_contact_score >= 0


class TestAutonomyScoring:
    def test_autonomous_job_high_score(self, filter_engine, sample_job):
        sample_job.description_clean = (
            "Zelfstandig werken, eigen tempo, geen micromanagement. "
            "Onafhankelijk opereren. Zelfstandige functie."
        )
        filter_engine.apply_filters([sample_job])
        assert sample_job.autonomy_score >= 30

    def test_supervised_job_lower_score(self, filter_engine, sample_job):
        sample_job.description_clean = (
            "Constant toezicht van leidinggevende. Strikt schema. "
            "KPI-driven omgeving. Micromanagement cultuur."
        )
        filter_engine.apply_filters([sample_job])
        assert sample_job.autonomy_score < 60


class TestLocationFilter:
    def test_dutch_location_accepted(self, filter_engine, sample_job):
        sample_job.location = "Amsterdam"
        filter_engine.apply_filters([sample_job])
        assert not any("location" in r for r in sample_job.rejection_reasons)

    def test_german_location_rejected(self, filter_engine, sample_job):
        sample_job.location = "Berlin, Germany"
        filter_engine.apply_filters([sample_job])
        assert any("location" in r for r in sample_job.rejection_reasons)
