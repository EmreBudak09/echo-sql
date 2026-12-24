"""FastAPI entrypoint for EchoSQL (Phase 1 + Phase 2)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import DATA_DIR, settings
from app.core.advisor import analyze_query_plan
from app.core.executor import QueryExecutionError, execute_read_only_query
from app.core.nl2sql import (
    NL2SQLGenerationError,
    OllamaUnavailableError,
    check_ollama_status,
    run_nl2sql_with_retry,
    suggest_chart,
)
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
    language: str | None = Field(default=None, pattern="^(en|tr)$")


class NaturalLanguageQueryRequest(BaseModel):
    """Payload for converting a Turkish/English question to SQL and executing it."""

    question: str = Field(..., min_length=1, description="Natural language question in Turkish or English.")
    model: str | None = Field(default=None, description="Optional local Ollama model name override.")
    max_rows: int | None = Field(default=None, ge=1, le=5000)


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
    description="Local Natural Language to SQL & Database Detective API (Phase 2)",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    """Serve the EchoSQL single-page dark-mode developer UI."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    """Return service health, database dialect, and Ollama readiness metadata."""
    connected, error = db.ping()
    return {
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
            "ollama_url": settings.ollama_url,
            "ollama_base_url": settings.ollama_base_url,
            "default_model": settings.ollama_model,
            "supported_languages": list(settings.supported_languages),
            "default_language": settings.default_language,
        },
    }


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


@app.get("/api/llm/status")
async def llm_status() -> dict[str, Any]:
    """Check if local Ollama is reachable and list installed models."""
    return await check_ollama_status(ollama_url=settings.ollama_url)


@app.post("/api/query/execute")
def execute_query(payload: QueryExecuteRequest) -> dict[str, Any]:
    """Validate and execute a read-only SQL query and return results, plan, advisor, and chart hint."""
    try:
        result = execute_read_only_query(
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

    schema = inspect_database(db, include_sample_rows=False)
    advisor_insights = analyze_query_plan(
        sql=result["sql"],
        query_plan=result["query_plan"],
        dialect=result["dialect"],
        schema=schema,
    )
    chart_suggestion = suggest_chart(result["columns"], result["rows"])

    return {
        **result,
        "advisor_insights": advisor_insights,
        "chart_suggestion": chart_suggestion,
    }


@app.post("/api/query/nl")
async def execute_nl_query(payload: NaturalLanguageQueryRequest) -> Any:
    """Convert a Turkish/English question to SQL via Ollama, execute with retries, and advise."""
    try:
        nl_result = await run_nl2sql_with_retry(
            question=payload.question,
            connector=db,
            model=payload.model,
            max_rows=payload.max_rows,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except OllamaUnavailableError as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "detail": str(exc),
                "error_type": "ollama_unavailable",
                "ollama_url": settings.ollama_url,
            },
        )
    except NL2SQLGenerationError as exc:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": str(exc),
                "error_type": "nl2sql_failed",
                "attempts": exc.attempts,
                "generated_sql": exc.last_sql,
                "repair_history": exc.repair_history,
            },
        )

    schema = nl_result.pop("schema", None)
    advisor_insights = analyze_query_plan(
        sql=nl_result["generated_sql"],
        query_plan=nl_result["query_plan"],
        dialect=nl_result["dialect"],
        schema=schema,
    )
    chart_suggestion = suggest_chart(nl_result["columns"], nl_result["rows"])

    return {
        "question": nl_result["question"],
        "model": nl_result["model"],
        "generated_sql": nl_result["generated_sql"],
        "attempts": nl_result["attempts"],
        "repair_history": nl_result["repair_history"],
        "dialect": nl_result["dialect"],
        "columns": nl_result["columns"],
        "rows": nl_result["rows"],
        "row_count": nl_result["row_count"],
        "truncated": nl_result["truncated"],
        "max_rows": nl_result["max_rows"],
        "execution_time_ms": nl_result["execution_time_ms"],
        "query_plan": nl_result["query_plan"],
        "raw_plan": nl_result["raw_plan"],
        "advisor_insights": advisor_insights,
        "chart_suggestion": chart_suggestion,
    }
