"""
DuckDB database manager — local file database, no server needed.
Creates tables on first run. Thread-safe via connection-per-request.
"""
from __future__ import annotations

import duckdb
import logging
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)

# SQL to create all tables (runs once on startup)
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS employers (
    id              INTEGER PRIMARY KEY,
    name            VARCHAR(255) NOT NULL,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS transactions (
    id              VARCHAR(36) PRIMARY KEY,
    employer_id     INTEGER NOT NULL REFERENCES employers(id),
    entered_date    DATE NOT NULL,
    amount          DECIMAL(10,2) NOT NULL,
    type            VARCHAR(20) NOT NULL,       -- 'Paid' or 'FSA_requested'
    raw_hash        VARCHAR(64) UNIQUE NOT NULL, -- SHA-256 dedup key
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reconciliations (
    id                  VARCHAR(36) PRIMARY KEY,
    employer_id         INTEGER NOT NULL REFERENCES employers(id),
    fsa_transaction_id  VARCHAR(36) NOT NULL REFERENCES transactions(id),
    paid_transaction_id VARCHAR(36) REFERENCES transactions(id),
    status              VARCHAR(20) NOT NULL,   -- MATCHED, OVERPAID, etc.
    delta               DECIMAL(10,2) NOT NULL DEFAULT 0,
    narration           TEXT,
    computed_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS employer_balances (
    employer_id     INTEGER PRIMARY KEY REFERENCES employers(id),
    running_balance DECIMAL(10,2) NOT NULL DEFAULT 0,
    last_computed   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def get_connection() -> duckdb.DuckDBPyConnection:
    """
    Get a DuckDB connection to the local database file.
    DuckDB supports multiple readers + single writer via file locking.
    """
    db_path = str(settings.db_file)
    conn = duckdb.connect(db_path)
    return conn


def init_database() -> None:
    """Create tables if they don't exist. Called once at app startup."""
    conn = get_connection()
    try:
        conn.execute(_SCHEMA_SQL)
        conn.commit()
        logger.info("Database initialized at %s", settings.db_file)
    finally:
        conn.close()


def get_db():
    """
    FastAPI dependency — yields a DuckDB connection, closes after request.
    """
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()
