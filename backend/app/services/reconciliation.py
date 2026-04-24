"""
Reconciliation service — matches FSA_requested → Paid rows,
detects all 6 anomaly types, computes running balance.
All queries use DuckDB directly.
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import duckdb

logger = logging.getLogger(__name__)

# ── Thresholds ──
AMOUNT_TOLERANCE_PCT = Decimal("0.05")  # 5% tolerance for matching
DELAYED_BUSINESS_DAYS = 5
DOUBLE_PAID_WINDOW_DAYS = 3


def _business_days_between(d1: date, d2: date) -> int:
    """Count business days between two dates (Mon-Fri only)."""
    if d2 <= d1:
        return 0
    count = 0
    current = d1
    while current < d2:
        current += timedelta(days=1)
        if current.weekday() < 5:
            count += 1
    return count


def run_reconciliation(
    conn: duckdb.DuckDBPyConnection, employer_id: int
) -> list[dict]:
    """
    Full reconciliation for one employer:
    1. Clear old reconciliation rows
    2. Load FSA_requested and Paid rows
    3. Match each FSA → nearest Paid (date >= FSA date, amount within 5%)
    4. Detect: OVERPAID, UNDERPAID, DELAYED, DOUBLE_PAID, MISSING_FSA, PARTIAL
    5. Compute running balance
    6. Store results
    """
    # Step 1: Clear previous
    conn.execute(
        "DELETE FROM reconciliations WHERE employer_id = ?", [employer_id]
    )

    # Step 2: Load transactions
    fsa_rows = conn.execute(
        """SELECT id, employer_id, entered_date, amount, type
           FROM transactions
           WHERE employer_id = ? AND type = 'FSA_requested'
           ORDER BY entered_date""",
        [employer_id],
    ).fetchall()

    paid_rows = conn.execute(
        """SELECT id, employer_id, entered_date, amount, type
           FROM transactions
           WHERE employer_id = ? AND type = 'Paid'
           ORDER BY entered_date""",
        [employer_id],
    ).fetchall()

    # Convert to dicts for easier handling
    fsa_list = [
        {"id": r[0], "employer_id": r[1], "entered_date": r[2],
         "amount": Decimal(str(r[3])), "type": r[4]}
        for r in fsa_rows
    ]
    paid_list = [
        {"id": r[0], "employer_id": r[1], "entered_date": r[2],
         "amount": Decimal(str(r[3])), "type": r[4]}
        for r in paid_rows
    ]

    reconciliations: list[dict] = []
    used_paid_ids: set[str] = set()

    # Step 3: Detect DOUBLE_PAID candidates
    double_paid_ids: set[str] = set()
    for i, p1 in enumerate(paid_list):
        for j, p2 in enumerate(paid_list):
            if i >= j:
                continue
            if p1["amount"] == p2["amount"]:
                delta_days = abs((p2["entered_date"] - p1["entered_date"]).days)
                if delta_days <= DOUBLE_PAID_WINDOW_DAYS:
                    double_paid_ids.add(p1["id"])
                    double_paid_ids.add(p2["id"])

    # Step 4: Match each FSA → best Paid
    for fsa in fsa_list:
        best_match = None
        best_delta = None

        for paid in paid_list:
            if paid["id"] in used_paid_ids:
                continue
            if paid["entered_date"] < fsa["entered_date"]:
                continue

            diff = abs(paid["amount"] - fsa["amount"])
            tolerance = fsa["amount"] * AMOUNT_TOLERANCE_PCT

            if diff <= tolerance or paid["amount"] == fsa["amount"]:
                if best_match is None or diff < abs(best_delta):
                    best_match = paid
                    best_delta = paid["amount"] - fsa["amount"]

        if best_match:
            used_paid_ids.add(best_match["id"])
            delta = best_match["amount"] - fsa["amount"]
            status = _determine_status(fsa, best_match, delta, double_paid_ids)
            narration = _build_narration(fsa, best_match, status, delta)

            rec = {
                "id": str(uuid.uuid4()),
                "employer_id": employer_id,
                "fsa_transaction_id": fsa["id"],
                "paid_transaction_id": best_match["id"],
                "status": status,
                "delta": float(delta),
                "narration": narration,
            }
            reconciliations.append(rec)
        else:
            # Try PARTIAL match (2-3 paid rows summing to FSA)
            partial = _check_partial(fsa, paid_list, used_paid_ids)
            if partial:
                p_ids, total = partial
                for pid in p_ids:
                    used_paid_ids.add(pid)
                delta = total - fsa["amount"]
                rec = {
                    "id": str(uuid.uuid4()),
                    "employer_id": employer_id,
                    "fsa_transaction_id": fsa["id"],
                    "paid_transaction_id": None,
                    "status": "PARTIAL",
                    "delta": float(delta),
                    "narration": (
                        f"Partial match: {len(p_ids)} payments totaling "
                        f"${total:.2f} for FSA request ${fsa['amount']:.2f}"
                    ),
                }
                reconciliations.append(rec)
            else:
                # UNMATCHED — no paid row found
                rec = {
                    "id": str(uuid.uuid4()),
                    "employer_id": employer_id,
                    "fsa_transaction_id": fsa["id"],
                    "paid_transaction_id": None,
                    "status": "MISSING_FSA",
                    "delta": float(-fsa["amount"]),
                    "narration": (
                        f"No matching payment found for FSA request "
                        f"${fsa['amount']:.2f} on {fsa['entered_date']}"
                    ),
                }
                reconciliations.append(rec)

    # Step 5: Insert reconciliation rows
    now = datetime.now(timezone.utc).isoformat()
    for rec in reconciliations:
        conn.execute(
            """INSERT INTO reconciliations
               (id, employer_id, fsa_transaction_id, paid_transaction_id,
                status, delta, narration, computed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [rec["id"], rec["employer_id"], rec["fsa_transaction_id"],
             rec["paid_transaction_id"], rec["status"], rec["delta"],
             rec["narration"], now],
        )

    # Step 6: Compute running balance
    total_delta = sum(Decimal(str(r["delta"])) for r in reconciliations)
    _update_balance(conn, employer_id, total_delta)

    conn.commit()

    logger.info(
        "Reconciliation done: employer=%d, records=%d, balance=%s",
        employer_id, len(reconciliations), total_delta,
    )
    return reconciliations


def _determine_status(
    fsa: dict, paid: dict, delta: Decimal, double_paid_ids: set
) -> str:
    """Determine reconciliation status for a matched pair."""
    if paid["id"] in double_paid_ids:
        return "DOUBLE_PAID"

    bdays = _business_days_between(fsa["entered_date"], paid["entered_date"])
    if bdays > DELAYED_BUSINESS_DAYS:
        return "DELAYED"

    if delta > 0:
        return "OVERPAID"
    elif delta < 0:
        return "UNDERPAID"

    return "MATCHED"


def _build_narration(fsa: dict, paid: dict, status: str, delta: Decimal) -> str:
    """Generate a plain-English narration for this match."""
    if status == "MATCHED":
        return (
            f"Matched: FSA ${fsa['amount']:.2f} on {fsa['entered_date']} "
            f"paid ${paid['amount']:.2f} on {paid['entered_date']}"
        )
    if status == "OVERPAID":
        return (
            f"Overpaid by ${delta:.2f}: FSA requested ${fsa['amount']:.2f} "
            f"on {fsa['entered_date']}, paid ${paid['amount']:.2f} on {paid['entered_date']}"
        )
    if status == "UNDERPAID":
        return (
            f"Underpaid by ${abs(delta):.2f}: FSA requested ${fsa['amount']:.2f} "
            f"on {fsa['entered_date']}, paid ${paid['amount']:.2f} on {paid['entered_date']}"
        )
    if status == "DELAYED":
        bdays = _business_days_between(fsa["entered_date"], paid["entered_date"])
        return (
            f"Payment delayed by {bdays} business days: requested {fsa['entered_date']}, "
            f"paid {paid['entered_date']}"
        )
    if status == "DOUBLE_PAID":
        return (
            f"Possible double payment: ${paid['amount']:.2f} on {paid['entered_date']}"
        )
    return f"Status: {status}"


def _check_partial(
    fsa: dict, paid_list: list[dict], used_ids: set
) -> tuple[list[str], Decimal] | None:
    """Check if 2-3 unused Paid rows sum to the FSA amount (within 5%)."""
    available = [
        p for p in paid_list
        if p["id"] not in used_ids and p["entered_date"] >= fsa["entered_date"]
    ]
    if len(available) < 2:
        return None

    target = fsa["amount"]
    tolerance = target * AMOUNT_TOLERANCE_PCT

    for i in range(len(available)):
        for j in range(i + 1, len(available)):
            total = available[i]["amount"] + available[j]["amount"]
            if abs(total - target) <= tolerance:
                return ([available[i]["id"], available[j]["id"]], total)
            for k in range(j + 1, min(len(available), j + 5)):
                total3 = total + available[k]["amount"]
                if abs(total3 - target) <= tolerance:
                    return (
                        [available[i]["id"], available[j]["id"], available[k]["id"]],
                        total3,
                    )
    return None


def _update_balance(
    conn: duckdb.DuckDBPyConnection, employer_id: int, balance: Decimal
) -> None:
    """Upsert employer running balance."""
    now = datetime.now(timezone.utc).isoformat()
    existing = conn.execute(
        "SELECT employer_id FROM employer_balances WHERE employer_id = ?",
        [employer_id],
    ).fetchone()

    if existing:
        conn.execute(
            """UPDATE employer_balances
               SET running_balance = ?, last_computed = ?
               WHERE employer_id = ?""",
            [float(balance), now, employer_id],
        )
    else:
        conn.execute(
            """INSERT INTO employer_balances (employer_id, running_balance, last_computed)
               VALUES (?, ?, ?)""",
            [employer_id, float(balance), now],
        )
