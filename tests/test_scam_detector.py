"""Tests for scam_detector.py"""
import pytest
from src.pipeline.scam_detector import ScamDetector
from src.models.job_posting import JobPosting


@pytest.fixture
def detector():
    return ScamDetector()


@pytest.fixture
def clean_job():
    return JobPosting(
        source="nationale_vacaturebank",
        source_job_id="nv_123",
        url="https://www.nationalevacaturebank.nl/vacature/123",
        title="Magazijnmedewerker",
        company_name="DHL Supply Chain B.V.",
        location="Rotterdam, Zuid-Holland",
        salary_min_monthly=2800.0,
        salary_max_monthly=3200.0,
        has_salary=True,
        description_clean=(
            "Wij zoeken een betrouwbare magazijnmedewerker voor ons distributiecentrum "
            "in Rotterdam. U werkt zelfstandig in het magazijn, verwerkt inkomende en "
            "uitgaande goederen, en bedient de reachtruck. Minimaal 1 jaar ervaring "
            "vereist. MBO niveau 2 werk- en denkniveau. VCA certificaat is een pre. "
            "Fulltime functie, 40 uur per week. Wij zoeken iemand die zelfstandig kan werken."
        ),
    )


class TestScamDetector:
    def test_clean_job_low_score(self, detector, clean_job):
        result = detector.analyze(clean_job)
        assert result.scam_risk_score < 30

    def test_commission_only_detected(self, detector, clean_job):
        clean_job.description_clean += " Verdien zoveel als je wil! Uncapped earnings. OTE €100k+."
        result = detector.analyze(clean_job)
        assert result.scam_risk_score >= 30
        assert any(
            "commission" in f.lower() or "verdien" in f.lower() or "uncapped" in f.lower()
            for f in result.suspicious_flags
        )

    def test_missing_company_raises_score(self, detector, clean_job):
        clean_job.company_name = None
        result = detector.analyze(clean_job)
        assert result.scam_risk_score > 10

    def test_short_description_raises_score(self, detector, clean_job):
        clean_job.description_clean = "We need workers. Apply now. Good pay."
        result = detector.analyze(clean_job)
        assert result.scam_risk_score >= 15

    def test_pressure_tactics_detected(self, detector, clean_job):
        clean_job.description_clean += " Start morgen! Vandaag beginnen. Urgently needed!"
        result = detector.analyze(clean_job)
        assert result.scam_risk_score >= 20

    def test_suspicious_email_detected(self, detector, clean_job):
        clean_job.description_clean += " Stuur je CV naar vacature@gmail.com of bel ons."
        result = detector.analyze(clean_job)
        assert result.scam_risk_score >= 20

    def test_flags_are_explanatory(self, detector, clean_job):
        clean_job.company_name = None
        clean_job.description_clean = "Quick. Email hotmail. Start now!"
        result = detector.analyze(clean_job)
        for flag in result.suspicious_flags:
            assert len(flag) > 10

    def test_analyze_returns_job(self, detector, clean_job):
        result = detector.analyze(clean_job)
        assert result is clean_job

    def test_analyze_batch(self, detector, clean_job):
        jobs = [clean_job]
        results = detector.analyze_batch(jobs)
        assert len(results) == 1
        assert results[0].scam_risk_score >= 0
