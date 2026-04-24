"""Pydantic v2 schemas — request/response validation."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


# ── Transaction ──
class TransactionCreate(BaseModel):
    employer_id: int = Field(..., gt=0)
    entered_date: date
    amount: Decimal = Field(..., gt=0, max_digits=10, decimal_places=2)
    type: str  # "Paid" or "FSA_requested"


class TransactionResponse(BaseModel):
    id: str
    employer_id: int
    entered_date: date
    amount: float
    type: str
    raw_hash: str


class TransactionListResponse(BaseModel):
    items: list[TransactionResponse]
    total: int


# ── Employer ──
class EmployerResponse(BaseModel):
    id: int
    name: str


# ── Reconciliation ──
class ReconciliationResponse(BaseModel):
    id: str
    employer_id: int
    fsa_transaction_id: str
    paid_transaction_id: str | None
    status: str
    delta: float
    narration: str | None


# ── Summary ──
class EmployerSummaryResponse(BaseModel):
    employer_id: int
    employer_name: str
    running_balance: float
    anomaly_count: int
    total_transactions: int
    narration: str


# ── Pipeline (full automation) ──
class PipelineRequest(BaseModel):
    employer_id: int = Field(..., gt=0)


class PipelineResponse(BaseModel):
    employer_id: int
    transactions_synced: int
    transactions_skipped: int
    reconciliation_count: int
    anomalies_found: int
    excel_path: str
    running_balance: float
    sync_errors: list[str]


# ── Upload ──
class UploadResponse(BaseModel):
    filename: str
    records_imported: int
    records_skipped: int
    errors: list[str]


# ── Auth ──
class TokenRequest(BaseModel):
    username: str
    role: str = "admin"
    employer_id: int | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
