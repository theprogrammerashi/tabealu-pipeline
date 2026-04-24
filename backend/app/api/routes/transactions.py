"""
Transaction routes — the core automation endpoints.
"""
from __future__ import annotations

import logging

import duckdb
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile

from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_current_user, TokenData
from app.schemas import (
    PipelineRequest,
    PipelineResponse,
    TransactionListResponse,
    TransactionResponse,
    UploadResponse,
)
from app.services.ingestion import sync_from_tableau, upload_excel
from app.services.reconciliation import run_reconciliation
from app.services.excel_export import export_employer_excel

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/transactions", tags=["transactions"])


@router.post("/run-pipeline", response_model=PipelineResponse)
def run_pipeline(
    body: PipelineRequest,
    conn: duckdb.DuckDBPyConnection = Depends(get_db),
    user: TokenData = Depends(get_current_user),
):
    """
    ★ MAIN ENDPOINT — Full automation in one call:
    1. Fetch data from Tableau Cloud (Sheet1)
    2. Upsert into DuckDB (dedup via SHA-256 hash)
    3. Run reconciliation (match FSA→Paid, detect 6 anomaly types)
    4. Compute running balance
    5. Auto-fill Excel Sheet2 with color-coded anomaly rows
    """
    eid = body.employer_id

    # Step 1+2: Sync from Tableau → DuckDB (graceful fallback if Tableau unavailable)
    try:
        sync = sync_from_tableau(conn, employer_id=eid)
    except Exception as exc:
        logger.warning("Tableau sync failed (using local data): %s", exc)
        sync = {"synced_count": 0, "skipped_count": 0, "errors": [f"Tableau sync skipped: {exc}"]}

    # Step 3+4: Reconcile
    recs = run_reconciliation(conn, eid)

    # Step 5: Excel auto-fill (updates same file)
    excel = export_employer_excel(conn, eid)

    # Get final balance
    bal = conn.execute(
        "SELECT running_balance FROM employer_balances WHERE employer_id = ?",
        [eid],
    ).fetchone()

    anomaly_count = sum(1 for r in recs if r["status"] != "MATCHED")

    return PipelineResponse(
        employer_id=eid,
        transactions_synced=sync["synced_count"],
        transactions_skipped=sync["skipped_count"],
        reconciliation_count=len(recs),
        anomalies_found=anomaly_count,
        excel_path=excel["file_path"],
        running_balance=float(bal[0]) if bal else 0.0,
        sync_errors=sync["errors"],
    )


@router.post("/sync-from-tableau")
def sync_tableau(
    employer_id: int | None = Query(None),
    conn: duckdb.DuckDBPyConnection = Depends(get_db),
    user: TokenData = Depends(get_current_user),
):
    """Pull Sheet1 data from Tableau Cloud into DuckDB."""
    return sync_from_tableau(conn, employer_id=employer_id)


@router.post("/upload", response_model=UploadResponse)
async def upload_file(
    file: UploadFile = File(...),
    employer_id: int | None = Query(None),
    conn: duckdb.DuckDBPyConnection = Depends(get_db),
    user: TokenData = Depends(get_current_user),
):
    """Upload an Excel file (Sheet1 format) as manual fallback."""
    if not file.filename or not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Only .xlsx files accepted")

    content = await file.read()

    # Save raw upload
    upload_dir = settings.uploads_path
    if employer_id:
        upload_dir = upload_dir / str(employer_id)
    upload_dir.mkdir(parents=True, exist_ok=True)
    with open(upload_dir / file.filename, "wb") as f:
        f.write(content)

    result = upload_excel(conn, content, file.filename)

    # Auto-reconcile + export if data was imported
    if result["records_imported"] > 0 and employer_id:
        run_reconciliation(conn, employer_id)
        export_employer_excel(conn, employer_id)

    return result


@router.post("/{employer_id}/reconcile")
def trigger_reconciliation(
    employer_id: int,
    conn: duckdb.DuckDBPyConnection = Depends(get_db),
    user: TokenData = Depends(get_current_user),
):
    """Re-run reconciliation + Excel export for an employer."""
    run_reconciliation(conn, employer_id)
    return export_employer_excel(conn, employer_id)


@router.get("/{employer_id}", response_model=TransactionListResponse)
def list_transactions(
    employer_id: int,
    type: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    conn: duckdb.DuckDBPyConnection = Depends(get_db),
    user: TokenData = Depends(get_current_user),
):
    """List transactions for an employer with optional filters."""
    query = "SELECT id, employer_id, entered_date, amount, type, raw_hash FROM transactions WHERE employer_id = ?"
    params: list = [employer_id]

    if type:
        query += " AND type = ?"
        params.append(type)
    if date_from:
        query += " AND entered_date >= ?"
        params.append(date_from)
    if date_to:
        query += " AND entered_date <= ?"
        params.append(date_to)

    query += " ORDER BY entered_date"
    rows = conn.execute(query, params).fetchall()

    items = [
        TransactionResponse(
            id=r[0], employer_id=r[1], entered_date=r[2],
            amount=float(r[3]), type=r[4], raw_hash=r[5],
        )
        for r in rows
    ]
    return TransactionListResponse(items=items, total=len(items))
