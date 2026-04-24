"""
Configuration — all settings from .env file.
Everything runs locally: DuckDB file, local Excel output.
"""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Tableau Cloud ──
    TABLEAU_SERVER_URL: str = ""
    TABLEAU_SITE_ID: str = ""
    TABLEAU_TOKEN_NAME: str = ""
    TABLEAU_TOKEN_VALUE: str = ""
    TABLEAU_VIEW_ID: str = ""

    # ── Local paths ──
    DB_PATH: str = "./data/fsa_tracker.duckdb"
    EXCEL_OUTPUT_DIR: str = "./exports"
    UPLOADS_DIR: str = "./uploads"

    # ── Auth ──
    SECRET_KEY: str = "my-local-dev-secret-key-change-me"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480

    # ── App ──
    LOG_LEVEL: str = "INFO"

    @property
    def db_file(self) -> Path:
        p = Path(self.DB_PATH)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def exports_path(self) -> Path:
        p = Path(self.EXCEL_OUTPUT_DIR)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def uploads_path(self) -> Path:
        p = Path(self.UPLOADS_DIR)
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()
