"""
Seed script — inserts the exact Excel screenshot sample data,
runs reconciliation, and generates the Excel output.

Usage: cd backend && python -m scripts.seed_data
"""
import sys
import os
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from app.core.database import init_database, get_connection
from app.services.ingestion import upsert_transactions
from app.services.reconciliation import run_reconciliation
from app.services.excel_export import export_employer_excel
from app.services.tableau_client import RawTableauRow


SAMPLE_DATA = [
    RawTableauRow(employer_id=1, entered_date=date(2026, 1, 4),  amount=Decimal("450.00"),  type="Paid"),
    RawTableauRow(employer_id=1, entered_date=date(2026, 4, 5),  amount=Decimal("300.00"),  type="FSA_requested"),
    RawTableauRow(employer_id=1, entered_date=date(2026, 4, 5),  amount=Decimal("300.10"),  type="Paid"),
    RawTableauRow(employer_id=1, entered_date=date(2026, 4, 6),  amount=Decimal("1000.10"), type="FSA_requested"),
    RawTableauRow(employer_id=1, entered_date=date(2026, 4, 7),  amount=Decimal("1000.10"), type="Paid"),
]


def main():
    print("=" * 50)
    print("  FSA TRACKER - Seeding Sample Data")
    print("=" * 50)

    # Init DB
    init_database()
    conn = get_connection()

    # Insert data
    inserted, skipped, errors = upsert_transactions(conn, SAMPLE_DATA)
    print(f"\n[OK] Inserted: {inserted} | Skipped (duplicates): {skipped}")
    if errors:
        print(f"  Errors: {errors}")

    # Reconcile
    recs = run_reconciliation(conn, employer_id=1)
    print(f"\n[OK] Reconciliation: {len(recs)} records")
    for r in recs:
        print(f"  [{r['status']}] delta=${r['delta']:.2f} - {r['narration']}")

    # Excel export
    result = export_employer_excel(conn, employer_id=1)
    print(f"\n[OK] Excel exported: {result['file_path']}")
    print(f"  Rows: {result['rows_written']} | Anomalies: {result['anomalies_found']}")

    # Show balance
    bal = conn.execute(
        "SELECT running_balance FROM employer_balances WHERE employer_id = 1"
    ).fetchone()
    print(f"\n[OK] Running balance: ${bal[0]:.2f}")

    conn.close()
    print("\n" + "=" * 50)
    print("  Done! Check the Excel file at:")
    print(f"  {result['file_path']}")
    print("=" * 50)


if __name__ == "__main__":
    main()
