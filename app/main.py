"""FastAPI entrypoint for EchoSQL (Phase 1 + Phase 2 + Phase 3)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import DATA_DIR, DATABASES_DIR, DEFAULT_DB_PATH, settings
from app.core.advisor import analyze_query_plan
from app.core.db_generator import DBGenerationError, generate_database_with_ai
from app.core.executor import QueryExecutionError, execute_read_only_query
from app.core.nl2sql import (
    NL2SQLGenerationError,
    OllamaUnavailableError,
    check_ollama_status,
    run_nl2sql_with_retry,
    suggest_chart,
)
from app.core.validator import SQLValidationError
from app.db.inspector import inspect_database
from app.db.manager import (
    DatabaseManagerError,
    DatabaseNotFoundError,
    MissingDriverError,
    db_manager,
)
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


class DatabaseSwitchRequest(BaseModel):
    """Payload for switching the active database."""

    name: str = Field(..., description="Database filename (or 'default' / 'echosql_sample.db').")


class MSSQLConnectRequest(BaseModel):
    """Payload for connecting to an external MSSQL database."""

    server: str | None = None
    database: str | None = None
    username: str | None = None
    password: str | None = None
    driver: str | None = Field(default="ODBC Driver 17 for SQL Server")
    port: int | None = Field(default=None, ge=1, le=65535)
    connection_string: str | None = None


class DatabaseGenerateRequest(BaseModel):
    """Payload for AI-generated SQLite database creation."""

    name: str = Field(..., min_length=1, description="Name for the new SQLite database.")
    prompt: str = Field(..., min_length=5, description="Turkish or English description of the database.")
    model: str | None = Field(default=None, description="Optional Ollama model override.")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Ensure data folders exist and auto-seed default SQLite DB on first startup."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DATABASES_DIR.mkdir(parents=True, exist_ok=True)
    if settings.auto_seed and not DEFAULT_DB_PATH.exists():
        seed_database(DEFAULT_DB_PATH)
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Local Natural Language to SQL, Multi-DB & AI Database Detective API (Phase 3)",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    """Serve the EchoSQL single-page dark-mode developer UI."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    """Return service health, active database info, and Ollama readiness metadata."""
    active_conn = db_manager.get_active_connector()
    connected, error = active_conn.ping()
    return {
        "status": "ok" if connected else "degraded",
        "app": settings.app_name,
        "version": settings.app_version,
        "database": {
            "connected": connected,
            "dialect": active_conn.dialect_name,
            "name": db_manager.active_name,
            "source": db_manager.active_source,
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
    """Return structured schema metadata for the currently active database."""
    try:
        return inspect_database(
            connector=db_manager.get_active_connector(),
            include_sample_rows=include_samples,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to inspect database schema: {exc}",
        ) from exc


@app.get("/api/llm/status")
async def llm_status() -> dict[str, Any]:
    """Check if local Ollama is reachable and list installed models."""
    return await check_ollama_status(ollama_url=settings.ollama_url)


# ---------------------------------------------------------------------------
# Phase 3: Multi-Database Management Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/databases")
def list_databases() -> dict[str, Any]:
    """List available SQLite databases (sample, uploaded, generated) and active MSSQL if connected."""
    return db_manager.list_databases()


@app.post("/api/databases/switch")
def switch_database(payload: DatabaseSwitchRequest) -> dict[str, Any]:
    """Switch the active database connection and return the new database schema."""
    try:
        switched = db_manager.switch_to(payload.name)
        schema = inspect_database(
            connector=db_manager.get_active_connector(),
            include_sample_rows=False,
        )
        return {
            "active": switched["name"],
            "dialect": switched["dialect"],
            "source": switched["source"],
            "schema": schema,
        }
    except DatabaseNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DatabaseManagerError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@app.post("/api/databases/upload")
async def upload_database(file: UploadFile = File(...)) -> dict[str, Any]:
    """Upload a SQLite .db/.sqlite/.sqlite3 file, validate it, activate it, and return schema."""
    try:
        content = await file.read()
        switched = db_manager.save_uploaded_sqlite(file.filename or "", content)
        schema = inspect_database(
            connector=db_manager.get_active_connector(),
            include_sample_rows=False,
        )
        return {
            "active": switched["name"],
            "dialect": switched["dialect"],
            "source": switched["source"],
            "schema": schema,
        }
    except DatabaseManagerError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to upload database: {exc}",
        ) from exc


@app.post("/api/databases/connect-mssql")
def connect_mssql(payload: MSSQLConnectRequest) -> Any:
    """Test and activate an external MSSQL connection (handles missing pyodbc cleanly)."""
    try:
        switched = db_manager.connect_mssql(
            server=payload.server,
            database=payload.database,
            username=payload.username,
            password=payload.password,
            driver=payload.driver,
            port=payload.port,
            connection_string=payload.connection_string,
        )
        schema = inspect_database(
            connector=db_manager.get_active_connector(),
            include_sample_rows=False,
        )
        return {
            "active": switched["name"],
            "dialect": switched["dialect"],
            "source": switched["source"],
            "schema": schema,
        }
    except MissingDriverError as exc:
        return JSONResponse(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            content={"detail": str(exc), "error_type": "missing_driver"},
        )
    except DatabaseManagerError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@app.post("/api/databases/generate")
async def generate_database(payload: DatabaseGenerateRequest) -> Any:
    """Generate a brand-new SQLite database from a Turkish/English prompt via Ollama and activate it."""
    try:
        result = await generate_database_with_ai(
            name=payload.name,
            prompt=payload.prompt,
            model=payload.model,
            manager=db_manager,
        )
        return result
    except DatabaseManagerError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except OllamaUnavailableError as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "detail": str(exc),
                "error_type": "ollama_unavailable",
                "ollama_url": settings.ollama_url,
            },
        )
    except DBGenerationError as exc:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": str(exc),
                "error_type": "generation_failed",
                "attempts": exc.attempts,
            },
        )


@app.delete("/api/databases/{name}")
def delete_database(name: str) -> dict[str, Any]:
    """Delete a user-uploaded or AI-generated SQLite DB (protects default sample DB)."""
    try:
        return db_manager.delete_database(name)
    except DatabaseNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DatabaseManagerError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Query Execution Endpoints
# ---------------------------------------------------------------------------


@app.post("/api/query/execute")
def execute_query(payload: QueryExecuteRequest) -> dict[str, Any]:
    """Validate and execute a read-only SQL query against the currently active database."""
    active_conn = db_manager.get_active_connector()
    try:
        result = execute_read_only_query(
            raw_sql=payload.sql,
            connector=active_conn,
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

    schema = inspect_database(active_conn, include_sample_rows=False)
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
    active_conn = db_manager.get_active_connector()
    try:
        nl_result = await run_nl2sql_with_retry(
            question=payload.question,
            connector=active_conn,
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
