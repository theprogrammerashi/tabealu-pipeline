"""
Excel export — generates Sheet2 matching the EXACT template format.

Output format (from the template):
  Row 1: "FSA Audit Report (Employer ID- {id})"  [merged title]
  Row 2: Date | FSA Requested Amount | Date Fund Received | Amount Received |
         Funding Received Balance | Running Balance | Comments
  Row 3+: Data rows (FSA matched with Paid on same row)
  Last row: Totals

Updates the SAME file each run. Color-codes anomaly rows.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import duckdb
import portalocker
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side, numbers
from openpyxl.utils import get_column_letter

from app.core.config import settings

logger = logging.getLogger(__name__)

# ── Styles ──
FILL_HEADER = PatternFill(start_color="FF4472C4", end_color="FF4472C4", fill_type="solid")  # Blue header
FILL_TITLE = PatternFill(start_color="FFD9E2F3", end_color="FFD9E2F3", fill_type="solid")   # Light blue title
FILL_OVERPAID = PatternFill(start_color="FFFFC000", end_color="FFFFC000", fill_type="solid") # Amber
FILL_UNDERPAID = PatternFill(start_color="FFFF4444", end_color="FFFF4444", fill_type="solid") # Red
FILL_EXCESS = PatternFill(start_color="FF92D050", end_color="FF92D050", fill_type="solid")    # Green
FILL_TOTALS = PatternFill(start_color="FFD9E2F3", end_color="FFD9E2F3", fill_type="solid")   # Light blue

HEADER_FONT = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
TITLE_FONT = Font(name="Calibri", bold=True, size=12)
DATA_FONT = Font(name="Calibri", size=10)
BOLD_FONT = Font(name="Calibri", bold=True, size=10)
CURRENCY_FMT = '$#,##0.00'
DATE_FMT = 'M/D/YYYY'
THIN_BORDER = Border(
    left=Side(style="thin"), right=Side(style="thin"),
    top=Side(style="thin"), bottom=Side(style="thin"),
)

HEADERS = [
    "Date",
    "FSA Requested Amount",
    "Date Fund Received",
    "Amount Received",
    "Funding Received Balance",
    "Running Balance",
    "Comments",
]

STATUS_FILLS = {
    "OVERPAID": FILL_OVERPAID,
    "UNDERPAID": FILL_UNDERPAID,
    "MISSING_FSA": FILL_EXCESS,
    "EXCESS": FILL_EXCESS,
}


def export_employer_excel(conn: duckdb.DuckDBPyConnection, employer_id: int) -> dict:
    """
    Auto-fill Sheet2 for an employer matching the exact template format.
    File: exports/employer_{id}_sheet2.xlsx
    """
    # ── Fetch all transactions for this employer ──
    fsa_rows = conn.execute(
        """SELECT id, entered_date, amount
           FROM transactions
           WHERE employer_id = ? AND type = 'FSA_requested'
           ORDER BY entered_date""",
        [employer_id],
    ).fetchall()

    paid_rows = conn.execute(
        """SELECT id, entered_date, amount
           FROM transactions
           WHERE employer_id = ? AND type = 'Paid'
           ORDER BY entered_date""",
        [employer_id],
    ).fetchall()

    # Convert to list of dicts
    fsa_list = [{"id": r[0], "date": r[1], "amount": Decimal(str(r[2]))} for r in fsa_rows]
    paid_list = [{"id": r[0], "date": r[1], "amount": Decimal(str(r[2]))} for r in paid_rows]

    # ── Build matched rows for the spreadsheet ──
    sheet_rows = _build_sheet_rows(fsa_list, paid_list)

    # ── Create workbook ──
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet2"

    # Row 1: Title — "FSA Audit Report (Employer ID- {id})"
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(HEADERS))
    title_cell = ws.cell(row=1, column=1, value=f"FSA Audit Report (Employer ID- {employer_id})")
    title_cell.font = TITLE_FONT
    title_cell.fill = FILL_TITLE
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    for col in range(1, len(HEADERS) + 1):
        ws.cell(row=1, column=col).border = THIN_BORDER

    # Row 2: Headers
    for col_idx, header in enumerate(HEADERS, start=1):
        cell = ws.cell(row=2, column=col_idx, value=header)
        cell.font = HEADER_FONT
        cell.fill = FILL_HEADER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER

    # Row 3+: Data rows
    running_balance = Decimal("0.00")
    anomalies_found = 0
    row_num = 3
    total_fsa = Decimal("0.00")
    total_paid = Decimal("0.00")

    for sr in sheet_rows:
        fsa_date = sr.get("fsa_date")
        fsa_amount = sr.get("fsa_amount")
        paid_date = sr.get("paid_date")
        paid_amount = sr.get("paid_amount")
        comment = sr.get("comment", "")

        # Compute Funding Received Balance for this row
        if fsa_amount and paid_amount:
            frb = paid_amount - fsa_amount
        elif paid_amount and not fsa_amount:
            frb = paid_amount  # Excess receipt
        elif fsa_amount and not paid_amount:
            frb = fsa_amount  # Pending FSA (show amount)
        else:
            frb = Decimal("0.00")

        # Update running balance (only when payment received)
        if paid_amount:
            running_balance += (paid_amount - (fsa_amount or Decimal("0.00")))

        # Track totals
        if fsa_amount:
            total_fsa += fsa_amount
        if paid_amount:
            total_paid += paid_amount

        # Column A: Date (FSA request date)
        if fsa_date:
            ws.cell(row=row_num, column=1, value=fsa_date)
            ws.cell(row=row_num, column=1).number_format = DATE_FMT

        # Column B: FSA Requested Amount
        if fsa_amount:
            ws.cell(row=row_num, column=2, value=float(fsa_amount))
            ws.cell(row=row_num, column=2).number_format = CURRENCY_FMT

        # Column C: Date Fund Received
        if paid_date:
            ws.cell(row=row_num, column=3, value=paid_date)
            ws.cell(row=row_num, column=3).number_format = DATE_FMT

        # Column D: Amount Received
        if paid_amount:
            ws.cell(row=row_num, column=4, value=float(paid_amount))
            ws.cell(row=row_num, column=4).number_format = CURRENCY_FMT

        # Column E: Funding Received Balance
        if fsa_amount and paid_amount:
            ws.cell(row=row_num, column=5, value=float(frb))
        elif paid_amount and not fsa_amount:
            ws.cell(row=row_num, column=5, value=float(frb))
        elif fsa_amount and not paid_amount:
            ws.cell(row=row_num, column=5, value=float(frb))
        ws.cell(row=row_num, column=5).number_format = CURRENCY_FMT

        # Column F: Running Balance
        ws.cell(row=row_num, column=6, value=float(running_balance))
        ws.cell(row=row_num, column=6).number_format = CURRENCY_FMT

        # Column G: Comments
        ws.cell(row=row_num, column=7, value=comment)

        # Apply borders + font to all cells
        for col in range(1, len(HEADERS) + 1):
            cell = ws.cell(row=row_num, column=col)
            cell.font = DATA_FONT
            cell.border = THIN_BORDER

        # Apply color for anomaly rows
        fill = None
        if comment:
            if "over paid" in comment.lower() or "excess" in comment.lower():
                fill = FILL_OVERPAID if "over" in comment.lower() else FILL_EXCESS
                anomalies_found += 1
            elif "under paid" in comment.lower():
                fill = FILL_UNDERPAID
                anomalies_found += 1

        if fill:
            for col in range(1, len(HEADERS) + 1):
                ws.cell(row=row_num, column=col).fill = fill

        row_num += 1

    # ── Totals row ──
    row_num += 1  # Skip a blank row
    ws.cell(row=row_num, column=1, value="Total FSA requested")
    ws.cell(row=row_num, column=1).font = BOLD_FONT
    ws.cell(row=row_num, column=2, value=float(total_fsa))
    ws.cell(row=row_num, column=2).font = BOLD_FONT
    ws.cell(row=row_num, column=2).number_format = CURRENCY_FMT

    ws.cell(row=row_num, column=3, value="Total Fund received")
    ws.cell(row=row_num, column=3).font = BOLD_FONT
    ws.cell(row=row_num, column=4, value=float(total_paid))
    ws.cell(row=row_num, column=4).font = BOLD_FONT
    ws.cell(row=row_num, column=4).number_format = CURRENCY_FMT

    for col in range(1, len(HEADERS) + 1):
        ws.cell(row=row_num, column=col).fill = FILL_TOTALS
        ws.cell(row=row_num, column=col).border = THIN_BORDER

    # ── Column widths ──
    col_widths = [14, 22, 20, 18, 26, 18, 18]
    for i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # ── Save file ──
    export_dir = settings.exports_path
    file_path = export_dir / f"employer_{employer_id}_sheet2.xlsx"

    lock_path = str(file_path) + ".lock"
    with portalocker.Lock(lock_path, timeout=10):
        wb.save(str(file_path))

    data_rows = row_num - 4  # minus title, header, blank, totals
    logger.info("Excel updated: %s (%d rows, %d anomalies)", file_path, data_rows, anomalies_found)

    return {
        "employer_id": employer_id,
        "file_path": str(file_path),
        "rows_written": data_rows,
        "anomalies_found": anomalies_found,
    }


def _build_sheet_rows(
    fsa_list: list[dict], paid_list: list[dict]
) -> list[dict]:
    """
    Match FSA_requested rows to Paid rows chronologically.
    Returns a list of dicts, each representing one row in Sheet2.
    
    Logic (from the template):
    - Match each FSA to the next available Paid row (date >= FSA date, closest amount)
    - Unmatched Paid rows = "Excess receipt" (shown with only cols C+D filled)
    - Matched with paid > fsa = "Over paid"
    - Matched with paid < fsa = "Under paid"
    """
    sheet_rows: list[dict] = []
    used_paid_ids: set[str] = set()
    tolerance = Decimal("0.05")  # 5%

    # First pass: find Paid rows that come BEFORE any FSA request (excess receipts)
    first_fsa_date = fsa_list[0]["date"] if fsa_list else None

    for paid in paid_list:
        if first_fsa_date and paid["date"] < first_fsa_date:
            sheet_rows.append({
                "fsa_date": None,
                "fsa_amount": None,
                "paid_date": paid["date"],
                "paid_amount": paid["amount"],
                "comment": "Excess receipt",
            })
            used_paid_ids.add(paid["id"])

    # Second pass: match each FSA to best Paid
    for fsa in fsa_list:
        best_match = None
        best_diff = None

        for paid in paid_list:
            if paid["id"] in used_paid_ids:
                continue
            if paid["date"] < fsa["date"]:
                continue

            diff = abs(paid["amount"] - fsa["amount"])
            tol = fsa["amount"] * tolerance

            if diff <= tol or paid["amount"] == fsa["amount"]:
                if best_match is None or diff < best_diff:
                    best_match = paid
                    best_diff = diff

        if best_match:
            used_paid_ids.add(best_match["id"])
            delta = best_match["amount"] - fsa["amount"]

            if delta > 0:
                comment = "Over paid"
            elif delta < 0:
                comment = "Under paid"
            else:
                comment = ""

            sheet_rows.append({
                "fsa_date": fsa["date"],
                "fsa_amount": fsa["amount"],
                "paid_date": best_match["date"],
                "paid_amount": best_match["amount"],
                "comment": comment,
            })
        else:
            # FSA with no matching payment yet
            sheet_rows.append({
                "fsa_date": fsa["date"],
                "fsa_amount": fsa["amount"],
                "paid_date": None,
                "paid_amount": None,
                "comment": "",
            })

    # Third pass: any remaining unmatched Paid rows
    for paid in paid_list:
        if paid["id"] not in used_paid_ids:
            sheet_rows.append({
                "fsa_date": None,
                "fsa_amount": None,
                "paid_date": paid["date"],
                "paid_amount": paid["amount"],
                "comment": "",
            })

    # Sort by the earliest date in each row
    sheet_rows.sort(key=lambda r: r.get("fsa_date") or r.get("paid_date") or date.min)

    return sheet_rows
