"""
FastAPI app — Employer FSA Tracker.
Pure automation: Tableau Cloud → DuckDB → Reconciliation → Excel auto-fill.
Everything runs locally. No external services needed except Tableau Cloud.
"""
from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.core.config import settings
from app.core.database import init_database
from app.core.security import create_access_token
from app.api.routes import employers, transactions
from app.schemas import TokenRequest, TokenResponse

# ── Logging ──
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

# ── Rate limiter ──
limiter = Limiter(key_func=get_remote_address, default_limits=["100/minute"])

# ── Create app ──
app = FastAPI(
    title="Employer FSA Tracker",
    description=(
        "Automated FSA card transaction tracking: "
        "fetches from Tableau Cloud, reconciles FSA→Paid, "
        "detects anomalies, auto-fills Excel Sheet2."
    ),
    version="1.0.0",
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Initialize database on startup ──
@app.on_event("startup")
def startup():
    init_database()
    logger.info("FSA Tracker ready — DB at %s", settings.db_file)


# ── Routers ──
app.include_router(employers.router)
app.include_router(transactions.router)

# ── Root — redirect to docs ──
@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/docs")


# ── Health check ──
@app.get("/health", tags=["health"])
def health():
    return {"status": "ok", "db": str(settings.db_file)}


# ── Dev token generator ──
@app.post("/api/v1/auth/token", response_model=TokenResponse, tags=["auth"])
def generate_token(body: TokenRequest):
    """Generate a JWT (optional — app works without auth for personal use)."""
    token = create_access_token(
        subject=body.username, role=body.role, employer_id=body.employer_id,
    )
    return TokenResponse(access_token=token)


# ── Download latest Excel export ──
@app.get("/api/v1/exports/{employer_id}/download", tags=["exports"])
def download_export(employer_id: int):
    """Download the auto-filled Excel Sheet2 for an employer."""
    file_path = settings.exports_path / f"employer_{employer_id}_sheet2.xlsx"
    if not file_path.exists():
        return JSONResponse(
            status_code=404,
            content={"detail": f"No export found. Run the pipeline first for employer {employer_id}."},
        )
    return FileResponse(
        path=str(file_path),
        filename=file_path.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
