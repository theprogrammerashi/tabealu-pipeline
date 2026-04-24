"""
Test reconciliation logic + running balance using the EXACT Excel screenshot data.
"""
import pytest
from datetime import date
from decimal import Decimal

import duckdb

from app.services.reconciliation import _business_days_between, run_reconciliation
from app.services.ingestion import upsert_transactions, ensure_employer_exists
from app.services.tableau_client import RawTableauRow


# ── Fixture: exact data from the Excel screenshot ──
FIXTURE = [
    RawTableauRow(1, date(2026, 1, 4),  Decimal("450.00"),  "Paid"),
    RawTableauRow(1, date(2026, 4, 5),  Decimal("300.00"),  "FSA_requested"),
    RawTableauRow(1, date(2026, 4, 5),  Decimal("300.10"),  "Paid"),           # OVERPAID +$0.10
    RawTableauRow(1, date(2026, 4, 6),  Decimal("1000.10"), "FSA_requested"),
    RawTableauRow(1, date(2026, 4, 7),  Decimal("1000.10"), "Paid"),           # MATCHED
]


def _setup_db() -> duckdb.DuckDBPyConnection:
    """Create an in-memory DuckDB with schema + fixture data."""
    conn = duckdb.connect(":memory:")
    conn.execute("""
        CREATE TABLE employers (id INTEGER PRIMARY KEY, name VARCHAR, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE transactions (id VARCHAR PRIMARY KEY, employer_id INTEGER, entered_date DATE,
            amount DECIMAL(10,2), type VARCHAR, raw_hash VARCHAR UNIQUE, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE reconciliations (id VARCHAR PRIMARY KEY, employer_id INTEGER, fsa_transaction_id VARCHAR,
            paid_transaction_id VARCHAR, status VARCHAR, delta DECIMAL(10,2) DEFAULT 0,
            narration TEXT, computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE employer_balances (employer_id INTEGER PRIMARY KEY, running_balance DECIMAL(10,2) DEFAULT 0,
            last_computed TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
    """)
    upsert_transactions(conn, FIXTURE)
    return conn


class TestBusinessDays:
    def test_same_day(self):
        assert _business_days_between(date(2026, 4, 5), date(2026, 4, 5)) == 0

    def test_one_day(self):
        assert _business_days_between(date(2026, 4, 7), date(2026, 4, 8)) == 1

    def test_over_weekend(self):
        # Fri Apr 3 → Mon Apr 6 = 1 business day
        assert _business_days_between(date(2026, 4, 3), date(2026, 4, 6)) == 1


class TestReconciliationWithFixture:
    def test_overpaid_detected(self):
        """$300.10 paid vs $300.00 FSA → OVERPAID, delta=+0.10"""
        conn = _setup_db()
        recs = run_reconciliation(conn, employer_id=1)

        overpaid = [r for r in recs if r["status"] == "OVERPAID"]
        assert len(overpaid) == 1
        assert abs(Decimal(str(overpaid[0]["delta"])) - Decimal("0.10")) < Decimal("0.01")
        conn.close()

    def test_matched_detected(self):
        """$1000.10 paid == $1000.10 FSA → MATCHED, delta=0"""
        conn = _setup_db()
        recs = run_reconciliation(conn, employer_id=1)

        matched = [r for r in recs if r["status"] == "MATCHED"]
        assert len(matched) == 1
        assert Decimal(str(matched[0]["delta"])) == Decimal("0.00")
        conn.close()

    def test_running_balance(self):
        """After all rows, running_balance should be +$0.10"""
        conn = _setup_db()
        run_reconciliation(conn, employer_id=1)

        bal = conn.execute(
            "SELECT running_balance FROM employer_balances WHERE employer_id = 1"
        ).fetchone()
        assert bal is not None
        assert abs(Decimal(str(bal[0])) - Decimal("0.10")) < Decimal("0.01")
        conn.close()

    def test_total_reconciliation_count(self):
        """Should have 2 reconciliation records (2 FSA requests matched)."""
        conn = _setup_db()
        recs = run_reconciliation(conn, employer_id=1)
        assert len(recs) == 2
        conn.close()
