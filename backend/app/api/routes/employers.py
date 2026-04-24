"""
Employer routes — summary, reconciliation view.
"""
from __future__ import annotations

import duckdb
from fastapi import APIRouter, Depends, HTTPException

from app.core.database import get_db
from app.core.security import get_current_user, TokenData
from app.schemas import EmployerSummaryResponse, ReconciliationResponse

router = APIRouter(prefix="/api/v1/employer", tags=["employers"])


@router.get("/{employer_id}/summary", response_model=EmployerSummaryResponse)
def get_employer_summary(
    employer_id: int,
    conn: duckdb.DuckDBPyConnection = Depends(get_db),
    user: TokenData = Depends(get_current_user),
):
    """Get employer summary: balance, anomaly count, narration."""
    # Employer name
    emp = conn.execute(
        "SELECT name FROM employers WHERE id = ?", [employer_id]
    ).fetchone()
    if not emp:
        raise HTTPException(status_code=404, detail="Employer not found")

    # Balance
    bal = conn.execute(
        "SELECT running_balance FROM employer_balances WHERE employer_id = ?",
        [employer_id],
    ).fetchone()
    balance = float(bal[0]) if bal else 0.0

    # Anomaly count
    anomaly_count = conn.execute(
        """SELECT COUNT(*) FROM reconciliations
           WHERE employer_id = ? AND status != 'MATCHED'""",
        [employer_id],
    ).fetchone()[0]

    # Total transactions
    total_tx = conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE employer_id = ?",
        [employer_id],
    ).fetchone()[0]

    # Build narration
    sign = "+" if balance >= 0 else "-"
    if anomaly_count == 0:
        narration = (
            f"Employer {employer_id} ({emp[0]}): All transactions matched. "
            f"Running balance: ${abs(balance):.2f}."
        )
    else:
        narration = (
            f"Employer {employer_id} ({emp[0]}): {anomaly_count} anomaly(ies) detected. "
            f"Running balance: {sign}${abs(balance):.2f}."
        )

    return EmployerSummaryResponse(
        employer_id=employer_id,
        employer_name=emp[0],
        running_balance=balance,
        anomaly_count=anomaly_count,
        total_transactions=total_tx,
        narration=narration,
    )


@router.get("/{employer_id}/reconciliation")
def get_reconciliation(
    employer_id: int,
    conn: duckdb.DuckDBPyConnection = Depends(get_db),
    user: TokenData = Depends(get_current_user),
):
    """Get all reconciliation rows for an employer."""
    rows = conn.execute(
        """SELECT id, employer_id, fsa_transaction_id, paid_transaction_id,
                  status, delta, narration
           FROM reconciliations
           WHERE employer_id = ?
           ORDER BY computed_at""",
        [employer_id],
    ).fetchall()

    items = [
        ReconciliationResponse(
            id=r[0], employer_id=r[1], fsa_transaction_id=r[2],
            paid_transaction_id=r[3], status=r[4],
            delta=float(r[5]), narration=r[6],
        )
        for r in rows
    ]
    return {"items": items, "total": len(items)}
