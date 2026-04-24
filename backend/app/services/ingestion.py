"""
Ingestion service — Tableau pull, manual Excel upload, dedup upsert into DuckDB.
"""
from __future__ import annotations

import hashlib
import io
import logging
import uuid
from datetime import date, timedelta
from decimal import Decimal

import duckdb
import openpyxl

from app.services.tableau_client import (
    TableauClient,
    RawTableauRow,
    parse_date,
    normalise_type,
)

logger = logging.getLogger(__name__)


def compute_raw_hash(
    employer_id: int, entered_date: date, amount: Decimal, tx_type: str
) -> str:
    """SHA-256 dedup key: same employer+date+amount+type = same hash."""
    payload = f"{employer_id}|{entered_date.isoformat()}|{amount:.2f}|{tx_type}"
    return hashlib.sha256(payload.encode()).hexdigest()


def ensure_employer_exists(conn: duckdb.DuckDBPyConnection, employer_id: int) -> None:
    """Create employer row if it doesn't exist."""
    existing = conn.execute(
        "SELECT id FROM employers WHERE id = ?", [employer_id]
    ).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO employers (id, name) VALUES (?, ?)",
            [employer_id, f"Employer {employer_id}"],
        )


def upsert_transactions(
    conn: duckdb.DuckDBPyConnection, rows: list[RawTableauRow]
) -> tuple[int, int, list[str]]:
    """
    Insert parsed rows into DuckDB. Skip duplicates (same raw_hash).
    Returns (inserted_count, skipped_count, errors).
    """
    inserted = 0
    skipped = 0
    errors: list[str] = []
    max_future = date.today() + timedelta(days=7)

    for row in rows:
        try:
            # Validate
            if row.amount <= 0:
                errors.append(f"Rejected $0 amount for employer {row.employer_id}")
                continue
            if row.entered_date > max_future:
                errors.append(f"Rejected future date {row.entered_date}")
                continue

            ensure_employer_exists(conn, row.employer_id)

            raw_hash = compute_raw_hash(
                row.employer_id, row.entered_date, row.amount, row.type
            )

            # Check if already exists (dedup)
            existing = conn.execute(
                "SELECT id FROM transactions WHERE raw_hash = ?", [raw_hash]
            ).fetchone()

            if existing:
                skipped += 1
                continue

            tx_id = str(uuid.uuid4())
            conn.execute(
                """INSERT INTO transactions
                   (id, employer_id, entered_date, amount, type, raw_hash)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                [tx_id, row.employer_id, row.entered_date,
                 float(row.amount), row.type, raw_hash],
            )
            inserted += 1

        except Exception as exc:
            logger.warning("Failed to insert row %s: %s", row, exc)
            errors.append(str(exc))

    conn.commit()
    return inserted, skipped, errors


def sync_from_tableau(
    conn: duckdb.DuckDBPyConnection, employer_id: int | None = None
) -> dict:
    """Pull data from Tableau Cloud → insert into DuckDB."""
    client = TableauClient()
    rows = client.fetch_transactions(employer_id=employer_id)
    inserted, skipped, errors = upsert_transactions(conn, rows)
    return {
        "synced_count": inserted,
        "skipped_count": skipped,
        "errors": errors,
    }


def upload_excel(
    conn: duckdb.DuckDBPyConnection, file_content: bytes, filename: str
) -> dict:
    """
    Parse a manually uploaded Excel file (Sheet1 format) and insert into DuckDB.
    Expected columns: Employer id | Entered date | Amount | Type
    """
    rows: list[RawTableauRow] = []
    errors: list[str] = []

    try:
        wb = openpyxl.load_workbook(io.BytesIO(file_content), read_only=True)
        ws = wb.active
        if ws is None:
            return {"filename": filename, "records_imported": 0,
                    "records_skipped": 0, "errors": ["No active sheet found"]}

        # Map column headers
        headers = [str(c.value or "").strip().lower() for c in next(ws.iter_rows(max_row=1))]
        col_map: dict[str, int] = {}
        for idx, h in enumerate(headers):
            if "employer" in h:
                col_map["employer_id"] = idx
            elif "date" in h or "entered" in h:
                col_map["entered_date"] = idx
            elif "amount" in h:
                col_map["amount"] = idx
            elif "type" in h:
                col_map["type"] = idx

        for row_num, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            try:
                emp_id = int(row[col_map["employer_id"]])

                raw_amt = str(row[col_map["amount"]] or "")
                raw_amt = raw_amt.replace("$", "").replace(",", "").strip()
                amount = Decimal(raw_amt)

                raw_date = row[col_map["entered_date"]]
                if isinstance(raw_date, str):
                    entered_date = parse_date(raw_date)
                else:
                    entered_date = raw_date.date() if hasattr(raw_date, "date") else raw_date

                tx_type = normalise_type(str(row[col_map["type"]] or "").strip())

                rows.append(RawTableauRow(
                    employer_id=emp_id, entered_date=entered_date,
                    amount=amount, type=tx_type,
                ))
            except Exception as exc:
                errors.append(f"Row {row_num}: {exc}")

        wb.close()
    except Exception as exc:
        return {"filename": filename, "records_imported": 0,
                "records_skipped": 0, "errors": [f"Parse error: {exc}"]}

    inserted, skipped, upsert_errors = upsert_transactions(conn, rows)
    errors.extend(upsert_errors)

    return {
        "filename": filename,
        "records_imported": inserted,
        "records_skipped": skipped,
        "errors": errors,
    }
