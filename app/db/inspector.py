"""Automatic database schema inspector using SQLAlchemy reflection."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import inspect, text

from app.config import settings
from app.db.connector import DatabaseConnector
from app.db.manager import db_manager


def _serialize_value(value: Any) -> Any:
    """Convert database cell values into JSON-safe types."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return f"<bytes:{len(value)}>"
    return str(value)


def _quote_identifier(identifier: str, dialect_name: str) -> str:
    """Safely quote a table identifier according to the SQL dialect."""
    if dialect_name == "mssql":
        escaped = identifier.replace("]", "]]")
        return f"[{escaped}]"
    escaped = identifier.replace('"', '""')
    return f'"{escaped}"'


def _sample_query(quoted_table: str, limit: int, dialect_name: str) -> str:
    if dialect_name == "mssql":
        return f"SELECT TOP ({limit}) * FROM {quoted_table}"
    return f"SELECT * FROM {quoted_table} LIMIT {limit}"


def inspect_database(
    connector: DatabaseConnector | None = None,
    include_sample_rows: bool = True,
    sample_limit: int | None = None,
) -> dict[str, Any]:
    """Extract tables, columns, types, PK/FK constraints, row counts, and sample rows."""
    active_conn = connector or db_manager.get_active_connector()
    limit = sample_limit if sample_limit is not None else settings.sample_rows_per_table
    dialect = active_conn.dialect_name

    with active_conn.connect() as conn:
        inspector = inspect(conn)
        table_names = sorted(inspector.get_table_names())
        tables_payload: list[dict[str, Any]] = []
        total_rows = 0

        for table_name in table_names:
            pk_info = inspector.get_pk_constraint(table_name) or {}
            pk_columns = set(pk_info.get("constrained_columns") or [])

            fk_list = inspector.get_foreign_keys(table_name) or []
            fk_map: dict[str, dict[str, str]] = {}
            foreign_keys: list[dict[str, Any]] = []

            for fk in fk_list:
                constrained = fk.get("constrained_columns") or []
                referred_table = fk.get("referred_table") or ""
                referred_cols = fk.get("referred_columns") or []
                foreign_keys.append(
                    {
                        "columns": constrained,
                        "referred_table": referred_table,
                        "referred_columns": referred_cols,
                    }
                )
                for idx, col in enumerate(constrained):
                    ref_col = referred_cols[idx] if idx < len(referred_cols) else ""
                    fk_map[col] = {
                        "table": referred_table,
                        "column": ref_col,
                    }

            raw_columns = inspector.get_columns(table_name)
            columns_payload: list[dict[str, Any]] = []
            for col in raw_columns:
                col_name = col["name"]
                columns_payload.append(
                    {
                        "name": col_name,
                        "type": str(col["type"]),
                        "nullable": bool(col.get("nullable", True)),
                        "default": None if col.get("default") is None else str(col["default"]),
                        "is_pk": col_name in pk_columns,
                        "is_fk": col_name in fk_map,
                        "references": fk_map.get(col_name),
                    }
                )

            quoted = _quote_identifier(table_name, dialect)
            row_count = int(conn.execute(text(f"SELECT COUNT(*) FROM {quoted}")).scalar() or 0)
            total_rows += row_count

            sample_rows: list[dict[str, Any]] = []
            if include_sample_rows and limit > 0 and row_count > 0:
                res = conn.execute(text(_sample_query(quoted, limit, dialect)))
                col_keys = list(res.keys())
                for row in res.fetchall():
                    sample_rows.append(
                        {col_keys[i]: _serialize_value(row[i]) for i in range(len(col_keys))}
                    )

            indexes = [
                {
                    "name": idx.get("name"),
                    "columns": idx.get("column_names") or [],
                    "unique": bool(idx.get("unique", False)),
                }
                for idx in (inspector.get_indexes(table_name) or [])
            ]

            tables_payload.append(
                {
                    "name": table_name,
                    "row_count": row_count,
                    "columns": columns_payload,
                    "primary_keys": sorted(pk_columns),
                    "foreign_keys": foreign_keys,
                    "indexes": indexes,
                    "sample_rows": sample_rows,
                }
            )

    return {
        "database": active_conn.database_label,
        "dialect": dialect,
        "table_count": len(tables_payload),
        "total_rows": total_rows,
        "tables": tables_payload,
    }
