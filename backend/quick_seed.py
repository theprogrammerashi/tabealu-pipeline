"""Quick seed from the actual Sheet1 data (employer 10012)."""
import sys
sys.path.insert(0, ".")

from datetime import date
from decimal import Decimal
from app.core.database import init_database, get_connection
from app.services.ingestion import upsert_transactions
from app.services.reconciliation import run_reconciliation
from app.services.excel_export import export_employer_excel
from app.services.tableau_client import RawTableauRow

init_database()

# Delete old data to re-seed fresh
conn = get_connection()
conn.execute("DELETE FROM reconciliations")
conn.execute("DELETE FROM employer_balances")
conn.execute("DELETE FROM transactions")
conn.execute("DELETE FROM employers")
conn.commit()
conn.close()

conn = get_connection()

# Exact data from Screenshot 1 (FSA_sampledata_10012.xlsx)
data = [
    RawTableauRow(10012, date(2026, 4, 1),  Decimal("450"),     "Paid"),
    RawTableauRow(10012, date(2026, 4, 5),  Decimal("300"),     "FSA_requested"),
    RawTableauRow(10012, date(2026, 4, 5),  Decimal("300.10"),  "Paid"),
    RawTableauRow(10012, date(2026, 4, 6),  Decimal("1000"),    "FSA_requested"),
    RawTableauRow(10012, date(2026, 4, 7),  Decimal("1000"),    "Paid"),
    RawTableauRow(10012, date(2026, 4, 12), Decimal("200"),     "FSA_requested"),
    RawTableauRow(10012, date(2026, 4, 14), Decimal("150.50"),  "FSA_requested"),
    RawTableauRow(10012, date(2026, 4, 15), Decimal("350.50"),  "Paid"),
    RawTableauRow(10012, date(2026, 4, 21), Decimal("1109"),    "FSA_requested"),
    RawTableauRow(10012, date(2026, 4, 23), Decimal("1108"),    "Paid"),
]

ins, skip, err = upsert_transactions(conn, data)
print(f"Inserted: {ins}, Skipped: {skip}")

recs = run_reconciliation(conn, 10012)
for r in recs:
    print(f"  {r['status']}: delta={r['delta']}")

result = export_employer_excel(conn, 10012)
print(f"Excel: {result['file_path']}")
print(f"Rows: {result['rows_written']}, Anomalies: {result['anomalies_found']}")

bal = conn.execute("SELECT running_balance FROM employer_balances WHERE employer_id=10012").fetchone()
print(f"Balance: {bal[0]}")
conn.close()
print("Done! Open the Excel file to check.")
