"""
Application settings loaded from environment variables / .env file.
Uses pydantic-settings for typed, validated configuration.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ── Application ──────────────────────────────────────────────────────────
    APP_NAME: str = "job_hunter_nl"
    LOG_LEVEL: str = "INFO"

    # ── Directories ───────────────────────────────────────────────────────────
    DATA_DIR: Path = Path("data")
    RAW_DIR: Path = Path("data/raw")
    PROCESSED_DIR: Path = Path("data/processed")
    OUTPUTS_DIR: Path = Path("data/outputs")
    TEMPLATES_DIR: Path = Path("data/templates")
    LOGS_DIR: Path = Path("data/logs")

    # ── Config files ──────────────────────────────────────────────────────────
    FILTERS_CONFIG: Path = Path("config/filters.yaml")

    # ── API keys ──────────────────────────────────────────────────────────────
    OPENAI_API_KEY: Optional[str] = Field(default=None, repr=False)

    # ── HTTP / scraping ───────────────────────────────────────────────────────
    REQUEST_DELAY_MIN: float = 1.5
    REQUEST_DELAY_MAX: float = 4.0
    REQUEST_TIMEOUT: int = 30
    MAX_RETRIES: int = 3

    # ── Salary normalisation ──────────────────────────────────────────────────
    HOURLY_TO_MONTHLY_HOURS: int = 160

    def ensure_dirs(self) -> None:
        """Create all data directories if they don't exist."""
        for d in (
            self.DATA_DIR,
            self.RAW_DIR,
            self.PROCESSED_DIR,
            self.OUTPUTS_DIR,
            self.TEMPLATES_DIR,
            self.LOGS_DIR,
        ):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached application settings singleton."""
    return Settings()
