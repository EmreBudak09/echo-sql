"""FastAPI entrypoint for EchoSQL Phase 1."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import DATA_DIR, settings
from app.core.executor import QueryExecutionError, execute_read_only_query
from app.core.validator import SQLValidationError
from app.db.connector import db
from app.db.inspector import inspect_database
from app.db.seed import seed_database

STATIC_DIR = Path(__file__).resolve().parent / "static"


class QueryExecuteRequest(BaseModel):
    """Payload for executing a read-only SQL query."""

    sql: str = Field(..., description="Single read-only SELECT or WITH SQL statement.")
    max_rows: int | None = Field(
        default=None,
        ge=1,
        le=5000,
        description="Optional override for maximum returned rows.",
    )
    # Phase 2 placeholder: optional natural-language prompt locale ('en' or 'tr')
    language: str | None = Field(default=None, pattern="^(en|tr)$")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Ensure the data directory exists and auto-seed SQLite DB on first startup."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if settings.auto_seed and settings.is_sqlite and settings.sqlite_db_path is not None:
        if not settings.sqlite_db_path.exists():
            seed_database(settings.sqlite_db_path)
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Local Natural Language to SQL & Database Detective API (Phase 1)",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    """Serve the EchoSQL single-page dark-mode developer UI."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    """Return service health, database dialect, and Phase 2 readiness metadata."""
    connected, error = db.ping()
    payload: dict[str, Any] = {
        "status": "ok" if connected else "degraded",
        "app": settings.app_name,
        "version": settings.app_version,
        "database": {
            "connected": connected,
            "dialect": db.dialect_name,
            "name": db.database_label,
            "error": error,
        },
        "llm_ready": {
            "ollama_base_url": settings.ollama_base_url,
            "default_model": settings.ollama_default_model,
            "supported_languages": list(settings.supported_languages),
            "default_language": settings.default_language,
        },
    }
    return payload


@app.get("/api/schema")
def get_schema(
    include_samples: bool = Query(default=True, description="Include sample rows per table."),
) -> dict[str, Any]:
    """Return structured database schema metadata including PK/FK and row counts."""
    try:
        return inspect_database(db, include_sample_rows=include_samples)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to inspect database schema: {exc}",
        ) from exc


@app.post("/api/query/execute")
def execute_query(payload: QueryExecuteRequest) -> dict[str, Any]:
    """Validate and execute a read-only SQL query and return results + query plan."""
    try:
        return execute_read_only_query(
            raw_sql=payload.sql,
            connector=db,
            max_rows=payload.max_rows,
        )
    except SQLValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except QueryExecutionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
