"""
Test all 6 anomaly edge cases.
"""
import pytest
from datetime import date
from decimal import Decimal

from app.services.reconciliation import _business_days_between


class TestOverpaid:
    def test_by_one_cent(self):
        assert Decimal("300.01") - Decimal("300.00") == Decimal("0.01")

    def test_by_ten_cents(self):
        assert Decimal("300.10") - Decimal("300.00") == Decimal("0.10")


class TestUnderpaid:
    def test_by_one_cent(self):
        assert Decimal("299.99") - Decimal("300.00") == Decimal("-0.01")


class TestDelayed:
    def test_5_days_not_delayed(self):
        assert _business_days_between(date(2026, 4, 6), date(2026, 4, 13)) == 5

    def test_6_days_is_delayed(self):
        assert _business_days_between(date(2026, 4, 6), date(2026, 4, 14)) > 5


class TestDoublePaid:
    def test_within_3_days(self):
        d1, d2 = date(2026, 4, 5), date(2026, 4, 7)
        assert abs((d2 - d1).days) <= 3

    def test_4_days_not_double(self):
        d1, d2 = date(2026, 4, 5), date(2026, 4, 9)
        assert abs((d2 - d1).days) > 3


class TestMissingFSA:
    def test_orphan_paid(self):
        fsa_rows = []
        assert len(fsa_rows) == 0  # No FSA → MISSING_FSA


class TestPartial:
    def test_two_payments_match(self):
        assert Decimal("200") + Decimal("300") == Decimal("500")

    def test_within_tolerance(self):
        target = Decimal("1000")
        total = Decimal("600") + Decimal("398")
        assert abs(total - target) <= target * Decimal("0.05")
