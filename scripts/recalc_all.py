"""
Force recompute — re-runs reconciliation + Excel export for all employers.
Usage: cd backend && python -m scripts.recalc_all
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from app.core.database import get_connection
from app.services.reconciliation import run_reconciliation
from app.services.excel_export import export_employer_excel


def main():
    conn = get_connection()

    employers = conn.execute("SELECT id, name FROM employers").fetchall()
    if not employers:
        print("No employers found. Run seed_data.py first.")
        return

    for emp_id, name in employers:
        print(f"\nProcessing Employer {emp_id} ({name})...")
        recs = run_reconciliation(conn, emp_id)
        result = export_employer_excel(conn, emp_id)
        anomalies = sum(1 for r in recs if r["status"] != "MATCHED")
        print(f"  Reconciled: {len(recs)} | Anomalies: {anomalies}")
        print(f"  Excel: {result['file_path']}")

    conn.close()
    print("\nDone!")


if __name__ == "__main__":
    main()
