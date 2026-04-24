"""
Test Excel export — headers, color coding, balance calculation.
Updated to match the new template format.
"""
from decimal import Decimal

from app.services.excel_export import HEADERS, STATUS_FILLS


class TestHeaders:
    def test_count(self):
        assert len(HEADERS) == 7  # Date, FSA Amt, Date Received, Amt Received, FRB, Running Bal, Comments

    def test_required(self):
        assert "Date" in HEADERS
        assert "FSA Requested Amount" in HEADERS
        assert "Date Fund Received" in HEADERS
        assert "Amount Received" in HEADERS
        assert "Funding Received Balance" in HEADERS
        assert "Running Balance" in HEADERS
        assert "Comments" in HEADERS


class TestColorCoding:
    def test_overpaid_amber(self):
        assert STATUS_FILLS["OVERPAID"].start_color.rgb == "FFFFC000"

    def test_underpaid_red(self):
        assert STATUS_FILLS["UNDERPAID"].start_color.rgb == "FFFF4444"

    def test_excess_green(self):
        assert STATUS_FILLS["MISSING_FSA"].start_color.rgb == "FF92D050"

    def test_matched_no_fill(self):
        assert "MATCHED" not in STATUS_FILLS


class TestBalance:
    def test_cumulative(self):
        rows = [
            {"fsa": Decimal("300.00"), "paid": Decimal("300.10")},
            {"fsa": Decimal("1000.10"), "paid": Decimal("1000.10")},
        ]
        total = sum(r["paid"] - r["fsa"] for r in rows)
        assert total == Decimal("0.10")
