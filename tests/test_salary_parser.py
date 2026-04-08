"""Tests for salary_parser.py"""
import pytest
from src.utils.salary_parser import parse_salary, ParsedSalary


class TestMonthlyParsing:
    def test_simple_monthly_euro(self):
        result = parse_salary("€2800 per maand")
        assert result.min_monthly == 2800.0
        assert result.confidence >= 0.9

    def test_dutch_formatted_monthly(self):
        result = parse_salary("€ 2.800,- per maand")
        assert result.min_monthly == 2800.0

    def test_monthly_range(self):
        result = parse_salary("€2500 - €3200 per maand")
        assert result.min_monthly == 2500.0
        assert result.max_monthly == 3200.0

    def test_monthly_shorthand(self):
        result = parse_salary("2800-3200/mnd")
        assert result.min_monthly == 2800.0

    def test_monthly_vanaf(self):
        result = parse_salary("vanaf €2600 per maand")
        assert result.min_monthly == 2600.0
        assert result.max_monthly is None

    def test_monthly_pm(self):
        result = parse_salary("€3000 p/m")
        assert result.min_monthly == pytest.approx(3000.0, abs=1.0)

    def test_monthly_per_month_english(self):
        result = parse_salary("€2800 per month")
        assert result.min_monthly == pytest.approx(2800.0, abs=1.0)


class TestHourlyParsing:
    def test_hourly_to_monthly(self):
        result = parse_salary("€15,50 per uur", hourly_to_monthly_hours=160)
        assert result.min_monthly == pytest.approx(2480.0, abs=1.0)
        assert result.method == "hourly"

    def test_hourly_range(self):
        result = parse_salary("€14 - €17 per uur")
        assert result.min_monthly is not None
        assert result.max_monthly is not None

    def test_hourly_shorthand(self):
        result = parse_salary("€16/uur")
        assert result.min_monthly is not None
        assert result.method == "hourly"


class TestYearlyParsing:
    def test_yearly_to_monthly(self):
        result = parse_salary("€38.000 per jaar")
        assert result.min_monthly == pytest.approx(3166.67, abs=1.0)
        assert result.method == "yearly"

    def test_yearly_range(self):
        result = parse_salary("€36.000 - €42.000 per jaar")
        assert result.min_monthly == pytest.approx(3000.0, abs=1.0)
        assert result.max_monthly == pytest.approx(3500.0, abs=1.0)

    def test_yearly_large_number(self):
        result = parse_salary("45000 per jaar")
        assert result.min_monthly == pytest.approx(3750.0, abs=1.0)


class TestEdgeCases:
    def test_empty_string(self):
        result = parse_salary("")
        assert result.min_monthly is None
        assert result.confidence == 0.0

    def test_no_salary_text(self):
        result = parse_salary("Geen salaris informatie beschikbaar")
        assert result.min_monthly is None

    def test_salary_with_13th_month(self):
        result = parse_salary("€3000 bruto per maand + 13e maand")
        assert result.min_monthly == 3000.0

    def test_k_notation(self):
        result = parse_salary("3k per maand")
        assert result is not None  # Should not crash

    def test_english_monthly(self):
        result = parse_salary("€2,800 per month")
        assert result.min_monthly == pytest.approx(2800.0, abs=1.0)

    def test_returns_parsed_salary_type(self):
        result = parse_salary("€2500 per maand")
        assert isinstance(result, ParsedSalary)

    def test_currency_detected(self):
        result = parse_salary("€2500 per maand")
        assert result.currency == "EUR"
