"""Local Ollama NL2SQL engine with schema injection and self-healing retries."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.config import settings
from app.core.executor import QueryExecutionError, execute_read_only_query
from app.core.validator import SQLValidationError
from app.db.connector import DatabaseConnector
from app.db.inspector import inspect_database
from app.db.manager import db_manager

_CODE_FENCE_RE = re.compile(r"```(?:sql|sqlite)?\s*([\s\S]*?)```", re.IGNORECASE)
_SQL_START_RE = re.compile(r"\b(WITH|SELECT)\b[\s\S]*", re.IGNORECASE)


class OllamaUnavailableError(RuntimeError):
    """Raised when the local Ollama server cannot be reached or errors out."""


class NL2SQLGenerationError(RuntimeError):
    """Raised when Ollama cannot produce a valid executable SQL query after retries."""

    def __init__(
        self,
        message: str,
        attempts: int,
        last_sql: str | None = None,
        repair_history: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.last_sql = last_sql
        self.repair_history = repair_history or []


def format_schema_for_prompt(schema: dict[str, Any]) -> str:
    """Serialize live DB schema (tables, columns, types, PK/FK, 2 sample rows) for the LLM."""
    lines: list[str] = [
        f"Database: {schema.get('database')} (dialect: {schema.get('dialect')})",
        "Tables:",
    ]

    for table in schema.get("tables", []):
        name = table["name"]
        row_count = table.get("row_count", 0)
        lines.append(f"\n- TABLE `{name}` ({row_count} rows)")
        for col in table.get("columns", []):
            flags: list[str] = []
            if col.get("is_pk"):
                flags.append("PK")
            if col.get("is_fk") and col.get("references"):
                ref = col["references"]
                flags.append(f"FK -> {ref['table']}.{ref['column']}")
            if not col.get("nullable", True):
                flags.append("NOT NULL")
            flag_str = f" [{', '.join(flags)}]" if flags else ""
            lines.append(f"    - {col['name']}: {col['type']}{flag_str}")

        samples = table.get("sample_rows") or []
        if samples:
            lines.append(f"  Sample rows ({len(samples)}):")
            for row in samples[:2]:
                lines.append(f"    {json.dumps(row, ensure_ascii=False)}")

    return "\n".join(lines)


def build_system_prompt(schema: dict[str, Any], dialect: str = "sqlite") -> str:
    """Build a strict system prompt supporting Turkish & English NL questions."""
    schema_text = format_schema_for_prompt(schema)
    return (
        f"You are EchoSQL, an expert {dialect.upper()} SQL engineer.\n"
        "Your ONLY job is to convert the user's natural language question (which may be in Turkish or English) "
        f"into a single, valid, read-only {dialect.upper()} SELECT (or WITH ... SELECT) query.\n\n"
        "STRICT RULES:\n"
        "1. Output ONLY the SQL query. No explanations, no prose, no markdown fences, no commentary.\n"
        "2. Use ONLY tables and columns that exist in the schema below.\n"
        "3. Generate ONLY read-only SELECT or WITH statements. Never generate DROP, DELETE, UPDATE, INSERT, ALTER, CREATE, or PRAGMA.\n"
        "4. Use proper JOINs using the foreign keys listed below.\n"
        "5. Understand Turkish business terms accurately (e.g., 'iptal' = 'cancelled', 'gecikmiş/geciken' = 'delayed', "
        "'teslim edilen' = 'delivered', 'kargo' = shipments, 'sipariş' = orders, 'müşteri' = customers, "
        "'şehir' = cities, 'ürün' = products, 'gelir/ciro' = revenue/total_amount).\n"
        "6. Round monetary aggregations with ROUND(..., 2) and give clear snake_case aliases.\n"
        "7. Keep results concise (add LIMIT when listing raw records or top-N items).\n\n"
        "LIVE DATABASE SCHEMA:\n"
        f"{schema_text}\n"
    )


def extract_clean_sql(raw_output: str) -> str:
    """Strip markdown code fences and surrounding prose to extract a clean SQL query."""
    if not raw_output:
        return ""

    text = raw_output.strip()

    # Prefer content inside ```sql ... ``` fenced block if present
    fence_match = _CODE_FENCE_RE.search(text)
    if fence_match:
        text = fence_match.group(1).strip()

    # Remove stray backticks or leading labels like "SQL:"
    text = re.sub(r"^(?:sql|sqlite)\s*:\s*", "", text, flags=re.IGNORECASE).strip()
    text = text.strip("`").strip()

    # If model included leading prose before SELECT/WITH, slice from the SQL start
    start_match = _SQL_START_RE.search(text)
    if start_match and start_match.start() > 0:
        text = start_match.group(0).strip()

    return text


def suggest_chart(columns: list[str], rows: list[list[Any]]) -> str:
    """Auto-detect the best chart type ('bar', 'line', 'pie', or 'none') for query results."""
    if not columns or not rows or len(rows) < 2 or len(rows) > 100:
        return "none"
    if len(columns) < 2:
        return "none"

    def _is_numeric_col(col_idx: int) -> bool:
        non_null = [r[col_idx] for r in rows if r[col_idx] is not None]
        if not non_null:
            return False
        return all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in non_null)

    numeric_indices = [i for i in range(len(columns)) if _is_numeric_col(i)]
    if not numeric_indices:
        return "none"

    label_col_name = columns[0].lower()
    label_tokens = set(re.findall(r"[a-z]+", label_col_name))
    date_hints = {"date", "month", "year", "day", "week", "tarih", "ay", "yil", "time", "created", "period", "monthyear"}
    if label_tokens & date_hints:
        return "line"

    # Also detect ISO date/month strings in first column
    sample_vals = [str(r[0]) for r in rows[:5] if r[0] is not None]
    if sample_vals and all(re.match(r"^\d{4}-\d{2}(?:-\d{2})?", s) for s in sample_vals):
        return "line"

    # Small categorical breakdown with 1 metric works nicely as a pie/doughnut
    if len(rows) <= 6 and len(numeric_indices) == 1 and numeric_indices[0] != 0:
        return "pie"

    return "bar"


async def check_ollama_status(
    ollama_url: str | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Check whether Ollama is reachable and list locally available models."""
    base_url = (ollama_url or settings.ollama_url).rstrip("/")
    tags_url = f"{base_url}/api/tags"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(tags_url)
            response.raise_for_status()
            data = response.json()
            models = [
                {
                    "name": m.get("name", ""),
                    "size_mb": round((m.get("size") or 0) / (1024 * 1024), 1),
                    "family": (m.get("details") or {}).get("family"),
                    "parameter_size": (m.get("details") or {}).get("parameter_size"),
                }
                for m in (data.get("models") or [])
                if m.get("name")
            ]
            return {
                "reachable": True,
                "url": base_url,
                "default_model": settings.ollama_model,
                "models": models,
                "error": None,
            }
    except httpx.ConnectError:
        return {
            "reachable": False,
            "url": base_url,
            "default_model": settings.ollama_model,
            "models": [],
            "error": f"Cannot connect to Ollama at {base_url}. Make sure Ollama is running (`ollama serve`).",
        }
    except httpx.TimeoutException:
        return {
            "reachable": False,
            "url": base_url,
            "default_model": settings.ollama_model,
            "models": [],
            "error": f"Timed out connecting to Ollama at {base_url}.",
        }
    except Exception as exc:
        return {
            "reachable": False,
            "url": base_url,
            "default_model": settings.ollama_model,
            "models": [],
            "error": f"Ollama status check failed: {exc}",
        }


async def _call_ollama_chat(
    messages: list[dict[str, str]],
    model: str,
    ollama_url: str,
    timeout: float,
) -> str:
    """Send a chat completion request to Ollama and return assistant text."""
    endpoint = f"{ollama_url.rstrip('/')}/api/chat"
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": 0.0,
        },
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(endpoint, json=payload)
            if response.status_code == 404:
                raise OllamaUnavailableError(
                    f"Model '{model}' not found in Ollama ({ollama_url}). "
                    f"Pull it first with `ollama pull {model}` or select another installed model."
                )
            response.raise_for_status()
            data = response.json()
            return str((data.get("message") or {}).get("content") or "")
    except OllamaUnavailableError:
        raise
    except httpx.ConnectError as exc:
        raise OllamaUnavailableError(
            f"Ollama is offline or unreachable at {ollama_url}. "
            "Start Ollama locally with `ollama serve` and try again."
        ) from exc
    except httpx.TimeoutException as exc:
        raise OllamaUnavailableError(
            f"Ollama request timed out after {timeout:.0f}s for model '{model}'."
        ) from exc
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:300]
        raise OllamaUnavailableError(
            f"Ollama returned HTTP {exc.response.status_code}: {detail}"
        ) from exc
    except Exception as exc:
        raise OllamaUnavailableError(f"Failed to communicate with Ollama: {exc}") from exc


async def run_nl2sql_with_retry(
    question: str,
    connector: DatabaseConnector | None = None,
    model: str | None = None,
    max_rows: int | None = None,
    max_retries: int | None = None,
    ollama_url: str | None = None,
    schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate SQL from a Turkish/English question via Ollama and execute with self-healing retries."""
    clean_question = (question or "").strip()
    if not clean_question:
        raise ValueError("Question cannot be empty.")

    active_conn = connector or db_manager.get_active_connector()
    chosen_model = (model or settings.ollama_model).strip()
    base_url = (ollama_url or settings.ollama_url).rstrip("/")
    retries = settings.nl2sql_max_retries if max_retries is None else max(0, max_retries)
    max_attempts = 1 + retries

    live_schema = schema or inspect_database(
        connector=active_conn,
        include_sample_rows=True,
        sample_limit=2,
    )
    system_prompt = build_system_prompt(live_schema, dialect=active_conn.dialect_name)

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": clean_question},
    ]

    repair_history: list[dict[str, Any]] = []
    last_sql: str | None = None
    last_error = "Unknown error"

    for attempt in range(1, max_attempts + 1):
        raw_response = await _call_ollama_chat(
            messages=messages,
            model=chosen_model,
            ollama_url=base_url,
            timeout=settings.ollama_timeout_seconds,
        )
        candidate_sql = extract_clean_sql(raw_response)
        last_sql = candidate_sql

        try:
            execution = execute_read_only_query(
                raw_sql=candidate_sql,
                connector=active_conn,
                max_rows=max_rows,
            )
            return {
                "question": clean_question,
                "model": chosen_model,
                "generated_sql": execution["sql"],
                "attempts": attempt,
                "repair_history": repair_history,
                "schema": live_schema,
                **execution,
            }
        except (SQLValidationError, QueryExecutionError) as exc:
            last_error = str(exc)
            repair_history.append(
                {
                    "attempt": attempt,
                    "sql": candidate_sql,
                    "error": last_error,
                }
            )
            if attempt < max_attempts:
                messages.append({"role": "assistant", "content": candidate_sql or raw_response})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "That SQL query failed with the following error:\n"
                            f"{last_error}\n\n"
                            f"Fix the query for the original question: {clean_question}\n"
                            "Return ONLY the corrected read-only SQL query with no explanation or markdown fences."
                        ),
                    }
                )

    raise NL2SQLGenerationError(
        message=f"Could not generate a valid SQL query after {max_attempts} attempts. Last error: {last_error}",
        attempts=max_attempts,
        last_sql=last_sql,
        repair_history=repair_history,
    )
