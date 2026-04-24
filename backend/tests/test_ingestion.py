"""
Tests for ingestion: date parsing, type normalisation, hash dedup, amount parsing.
"""
import pytest
from datetime import date
from decimal import Decimal

from app.services.tableau_client import parse_date, normalise_type
from app.services.ingestion import compute_raw_hash


class TestDateParsing:
    def test_us_format(self):
        assert parse_date("1/4/2026") == date(2026, 1, 4)

    def test_iso_format(self):
        assert parse_date("2026-04-05") == date(2026, 4, 5)

    def test_dash_format(self):
        assert parse_date("04-05-2026") == date(2026, 4, 5)

    def test_invalid_raises(self):
        with pytest.raises(ValueError):
            parse_date("not-a-date")


class TestTypeNormalisation:
    def test_paid(self):
        assert normalise_type("Paid") == "Paid"
        assert normalise_type("paid") == "Paid"

    def test_fsa_requested(self):
        assert normalise_type("FSA requested") == "FSA_requested"
        assert normalise_type("FSA_requested") == "FSA_requested"

    def test_unknown_raises(self):
        with pytest.raises(ValueError):
            normalise_type("Refund")


class TestRawHash:
    def test_deterministic(self):
        h1 = compute_raw_hash(1, date(2026, 4, 5), Decimal("300.00"), "Paid")
        h2 = compute_raw_hash(1, date(2026, 4, 5), Decimal("300.00"), "Paid")
        assert h1 == h2

    def test_different_amount(self):
        h1 = compute_raw_hash(1, date(2026, 4, 5), Decimal("300.00"), "Paid")
        h2 = compute_raw_hash(1, date(2026, 4, 5), Decimal("300.10"), "Paid")
        assert h1 != h2

    def test_different_type(self):
        h1 = compute_raw_hash(1, date(2026, 4, 5), Decimal("300.00"), "Paid")
        h2 = compute_raw_hash(1, date(2026, 4, 5), Decimal("300.00"), "FSA_requested")
        assert h1 != h2


class TestAmountParsing:
    def test_dollar_comma(self):
        raw = "$1,000.10"
        cleaned = raw.replace("$", "").replace(",", "").strip()
        assert Decimal(cleaned) == Decimal("1000.10")
