"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATABASES_DIR = DATA_DIR / "databases"
DEFAULT_DB_PATH = DATA_DIR / "echosql_sample.db"

load_dotenv(BASE_DIR / ".env")


def _default_database_url() -> str:
    return f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"


class Settings(BaseModel):
    """Runtime settings for EchoSQL (Phase 1 + Phase 2 LLM readiness)."""

    app_name: str = "EchoSQL"
    app_version: str = "0.1.0"
    database_url: str = Field(
        default_factory=lambda: os.getenv("DATABASE_URL", _default_database_url())
    )
    auto_seed: bool = Field(
        default_factory=lambda: os.getenv("AUTO_SEED", "true").lower() in {"1", "true", "yes"}
    )
    query_max_rows: int = Field(
        default_factory=lambda: int(os.getenv("QUERY_MAX_ROWS", "1000"))
    )
    query_timeout_seconds: int = Field(
        default_factory=lambda: int(os.getenv("QUERY_TIMEOUT_SECONDS", "10"))
    )
    sample_rows_per_table: int = Field(
        default_factory=lambda: int(os.getenv("SAMPLE_ROWS_PER_TABLE", "3"))
    )

    # Phase 2: Local Ollama / NL-to-SQL settings (Turkish & English ready)
    ollama_url: str = Field(
        default_factory=lambda: os.getenv(
            "OLLAMA_URL",
            os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        ).rstrip("/")
    )
    ollama_model: str = Field(
        default_factory=lambda: os.getenv(
            "OLLAMA_MODEL",
            os.getenv("OLLAMA_DEFAULT_MODEL", "llama3"),
        )
    )
    ollama_timeout_seconds: float = Field(
        default_factory=lambda: float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "60"))
    )
    nl2sql_max_retries: int = Field(
        default_factory=lambda: int(os.getenv("NL2SQL_MAX_RETRIES", "2"))
    )
    default_language: Literal["en", "tr"] = Field(
        default_factory=lambda: "tr" if os.getenv("DEFAULT_LANGUAGE", "en").lower() == "tr" else "en"
    )
    supported_languages: tuple[str, ...] = ("en", "tr")

    @property
    def ollama_base_url(self) -> str:
        return self.ollama_url

    @property
    def ollama_default_model(self) -> str:
        return self.ollama_model

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def is_mssql(self) -> bool:
        return self.database_url.startswith("mssql")

    @property
    def sqlite_db_path(self) -> Path | None:
        if not self.is_sqlite:
            return None
        raw = self.database_url.split("///", 1)[-1]
        if raw in {":memory:", ""}:
            return None
        return Path(raw).resolve()


settings = Settings()
