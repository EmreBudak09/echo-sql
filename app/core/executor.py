"""Read-only SQL query executor with timing and query plan inspection."""

from __future__ import annotations

import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.core.validator import validate_sql
from app.db.connector import DatabaseConnector
from app.db.manager import db_manager


class QueryExecutionError(RuntimeError):
    """Raised when a validated SQL query fails during database execution."""


def _serialize_cell(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return f"<bytes:{len(value)}>"
    return str(value)


def _format_plan_text(plan_rows: list[dict[str, Any]], dialect: str) -> str:
    """Format raw EXPLAIN output into a readable monospace string."""
    if not plan_rows:
        return f"No query plan returned for dialect '{dialect}'."
    if dialect == "sqlite":
        lines = []
        for row in plan_rows:
            step_id = row.get("id", "")
            parent = row.get("parent", "")
            detail = row.get("detail", "")
            lines.append(f"[{step_id} -> parent:{parent}] {detail}")
        return "\n".join(lines)
    return "\n".join(str(row) for row in plan_rows)


def execute_read_only_query(
    raw_sql: str,
    connector: DatabaseConnector | None = None,
    max_rows: int | None = None,
) -> dict[str, Any]:
    """Validate, execute, time, and explain a read-only SQL query."""
    active_conn = connector or db_manager.get_active_connector()
    validated = validate_sql(raw_sql)
    limit = max_rows if max_rows is not None else settings.query_max_rows
    dialect = active_conn.dialect_name

    try:
        with active_conn.connect() as conn:
            start = time.perf_counter()
            result = conn.execute(text(validated.sql))
            columns = list(result.keys())
            fetched = result.fetchmany(limit + 1)
            elapsed_ms = round((time.perf_counter() - start) * 1000, 3)

            truncated = len(fetched) > limit
            if truncated:
                fetched = fetched[:limit]

            rows = [
                [_serialize_cell(cell) for cell in row]
                for row in fetched
            ]

            query_plan: list[dict[str, Any]] = []
            plan_error: str | None = None
            if dialect == "sqlite":
                try:
                    plan_result = conn.execute(text(f"EXPLAIN QUERY PLAN {validated.sql}"))
                    plan_cols = list(plan_result.keys())
                    for plan_row in plan_result.fetchall():
                        query_plan.append(
                            {plan_cols[i]: _serialize_cell(plan_row[i]) for i in range(len(plan_cols))}
                        )
                except SQLAlchemyError as exc:
                    plan_error = str(exc)

    except SQLAlchemyError as exc:
        raise QueryExecutionError(str(exc.__cause__ or exc)) from exc

    raw_plan = (
        f"Plan unavailable: {plan_error}"
        if plan_error
        else _format_plan_text(query_plan, dialect)
    )

    return {
        "sql": validated.sql,
        "dialect": dialect,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
        "max_rows": limit,
        "execution_time_ms": elapsed_ms,
        "query_plan": query_plan,
        "raw_plan": raw_plan,
    }
