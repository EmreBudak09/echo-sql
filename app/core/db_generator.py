"""AI Database Generator: converts a TR/EN prompt into a new isolated SQLite database via Ollama."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

import httpx

from app.config import DATABASES_DIR, settings
from app.core.nl2sql import OllamaUnavailableError
from app.db.inspector import inspect_database
from app.db.manager import (
    DEFAULT_DB_NAME,
    DatabaseManager,
    DatabaseManagerError,
    db_manager,
    sanitize_db_name,
)

_CODE_FENCE_RE = re.compile(r"```(?:sql|sqlite)?\s*([\s\S]*?)```", re.IGNORECASE)
_DANGEROUS_SCRIPT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bATTACH\s+DATABASE\b", re.IGNORECASE), "ATTACH DATABASE"),
    (re.compile(r"\bDETACH\s+DATABASE\b", re.IGNORECASE), "DETACH DATABASE"),
    (re.compile(r"\bLOAD_EXTENSION\s*\(", re.IGNORECASE), "LOAD_EXTENSION"),
    (re.compile(r"\bWRITABLE_SCHEMA\b", re.IGNORECASE), "PRAGMA writable_schema"),
    (re.compile(r"\bDROP\s+TABLE\b", re.IGNORECASE), "DROP TABLE"),
    (re.compile(r"\bDELETE\s+FROM\b", re.IGNORECASE), "DELETE FROM"),
    (re.compile(r"\bALTER\s+TABLE\b", re.IGNORECASE), "ALTER TABLE"),
]

_SYSTEM_PROMPT = """You are EchoSQL Database Architect, an expert SQLite designer.
Your ONLY job is to design a brand-new SQLite database from the user's Turkish or English description.

STRICT OUTPUT RULES:
1. Output ONLY valid, executable SQLite SQL script. No explanations, no prose, no markdown fences.
2. Start with: PRAGMA foreign_keys = ON;
3. Design 3 to 5 normalized, related tables using CREATE TABLE statements with proper INTEGER PRIMARY KEY AUTOINCREMENT, NOT NULL, sensible types (INTEGER, TEXT, REAL), and FOREIGN KEY constraints.
4. Add 2 to 4 useful CREATE INDEX statements on foreign keys or commonly filtered columns.
5. Insert realistic sample data with INSERT INTO statements: aim for 20 to 35 rows per main table (and 8-15 rows for lookup/reference tables) so analytics queries and charts look meaningful.
6. Respect foreign key ordering: create parent tables and insert parent rows BEFORE child rows.
7. Never use DROP TABLE, ATTACH, DETACH, ALTER TABLE, DELETE, or non-SQLite syntax (no AUTO_INCREMENT, no SERIAL, no VARCHAR lengths issues, no GO, no USE).
8. Use single quotes for SQL string literals and escape internal apostrophes by doubling them ('').
"""


class DBGenerationError(RuntimeError):
    """Raised when AI database generation fails after retry."""

    def __init__(self, message: str, attempts: int, last_sql: str | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.last_sql = last_sql


def extract_sql_script(raw_output: str) -> str:
    """Strip markdown fences and leading/trailing prose to obtain a clean SQLite script."""
    if not raw_output:
        return ""
    text = raw_output.strip()

    # Combine all fenced SQL blocks if the model returned DDL and INSERT in separate blocks
    blocks = _CODE_FENCE_RE.findall(text)
    if blocks:
        text = "\n\n".join(b.strip() for b in blocks if b.strip())

    text = text.strip("`").strip()

    # Slice from the first PRAGMA / CREATE / BEGIN statement if leading prose remains
    match = re.search(r"\b(PRAGMA|CREATE\s+TABLE|BEGIN)\b", text, re.IGNORECASE)
    if match and match.start() > 0:
        text = text[match.start() :].strip()

    return text


def sanitize_generation_script(sql_script: str) -> str:
    """Validate that the LLM-generated SQL script is safe to run on a new isolated SQLite DB."""
    if not sql_script or not sql_script.strip():
        raise DBGenerationError("Ollama returned an empty SQL script.", attempts=1)

    # Strip comments and string literals only for safety regex scanning
    stripped = re.sub(r"--[^\n]*", " ", sql_script)
    stripped = re.sub(r"/\*[\s\S]*?\*/", " ", stripped)
    stripped = re.sub(r"'(?:''|[^'])*'", "''", stripped)

    for pattern, label in _DANGEROUS_SCRIPT_PATTERNS:
        if pattern.search(stripped):
            raise DBGenerationError(
                f"Generated SQL script contained disallowed operation '{label}'.",
                attempts=1,
                last_sql=sql_script,
            )

    if not re.search(r"\bCREATE\s+TABLE\b", stripped, re.IGNORECASE):
        raise DBGenerationError(
            "Generated SQL script did not contain any CREATE TABLE statements.",
            attempts=1,
            last_sql=sql_script,
        )

    return sql_script.strip()


def _execute_isolated_script(target_path: Path, sql_script: str) -> dict[str, int]:
    """Execute DDL + INSERT script against a brand-new isolated SQLite file."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists():
        target_path.unlink()

    conn = sqlite3.connect(str(target_path))
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(sql_script)
        conn.commit()

        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
            ).fetchall()
        ]
        if not tables:
            raise sqlite3.OperationalError("No user tables were created by the generated script.")

        counts: dict[str, int] = {}
        for tbl in tables:
            quoted = tbl.replace('"', '""')
            counts[tbl] = int(conn.execute(f'SELECT COUNT(*) FROM "{quoted}";').fetchone()[0] or 0)
        return counts
    except Exception:
        conn.close()
        target_path.unlink(missing_ok=True)
        raise
    else:
        conn.close()


async def _call_ollama_for_db(
    messages: list[dict[str, str]],
    model: str,
    ollama_url: str,
    timeout: float,
) -> str:
    endpoint = f"{ollama_url.rstrip('/')}/api/chat"
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": 0.2,
            "num_predict": 4096,
        },
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(endpoint, json=payload)
            if response.status_code == 404:
                raise OllamaUnavailableError(
                    f"Model '{model}' not found in Ollama ({ollama_url}). "
                    f"Pull it with `ollama pull {model}` or choose another model."
                )
            response.raise_for_status()
            data = response.json()
            return str((data.get("message") or {}).get("content") or "")
    except OllamaUnavailableError:
        raise
    except httpx.ConnectError as exc:
        raise OllamaUnavailableError(
            f"Ollama is offline or unreachable at {ollama_url}. Start it with `ollama serve`."
        ) from exc
    except httpx.TimeoutException as exc:
        raise OllamaUnavailableError(
            f"Ollama timed out after {timeout:.0f}s while generating the database schema."
        ) from exc
    except Exception as exc:
        raise OllamaUnavailableError(f"Failed to communicate with Ollama: {exc}") from exc


async def generate_database_with_ai(
    name: str,
    prompt: str,
    model: str | None = None,
    manager: DatabaseManager = db_manager,
    ollama_url: str | None = None,
    max_retries: int = 1,
) -> dict[str, Any]:
    """Generate a brand-new SQLite DB from a TR/EN prompt using Ollama with self-healing retry."""
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise DatabaseManagerError("Database description prompt cannot be empty.")

    filename = sanitize_db_name(name)
    if filename == DEFAULT_DB_NAME:
        raise DatabaseManagerError(
            f"Cannot overwrite the default sample database '{DEFAULT_DB_NAME}'. Choose a different name."
        )

    chosen_model = (model or settings.ollama_model).strip()
    base_url = (ollama_url or settings.ollama_url).rstrip("/")
    # DB generation produces longer output than NL2SQL; allow generous timeout
    timeout = max(settings.ollama_timeout_seconds, 120.0)
    target_path = DATABASES_DIR / filename

    messages: list[dict[str, str]] = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Create a complete SQLite database named '{filename}' for the following requirement:\n\n"
                f"{clean_prompt}\n\n"
                "Return ONLY the executable SQLite SQL script (CREATE TABLE + CREATE INDEX + realistic INSERT INTO rows)."
            ),
        },
    ]

    max_attempts = 1 + max(0, max_retries)
    last_error = "Unknown error"
    last_sql: str | None = None

    for attempt in range(1, max_attempts + 1):
        raw_output = await _call_ollama_for_db(
            messages=messages,
            model=chosen_model,
            ollama_url=base_url,
            timeout=timeout,
        )
        script = extract_sql_script(raw_output)
        last_sql = script

        try:
            safe_script = sanitize_generation_script(script)
            table_counts = _execute_isolated_script(target_path, safe_script)

            manager.register_sqlite_metadata(
                filename,
                source="generated",
                description=clean_prompt[:180],
            )
            switched = manager.switch_to(filename)
            schema = inspect_database(
                connector=manager.get_active_connector(),
                include_sample_rows=False,
            )
            return {
                "name": filename,
                "model": chosen_model,
                "attempts": attempt,
                "source": switched["source"],
                "dialect": switched["dialect"],
                "table_counts": table_counts,
                "table_count": len(table_counts),
                "total_rows": sum(table_counts.values()),
                "schema": schema,
            }
        except (DBGenerationError, sqlite3.Error) as exc:
            last_error = str(exc)
            target_path.unlink(missing_ok=True)
            if attempt < max_attempts:
                messages.append({"role": "assistant", "content": script or raw_output})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"That SQLite script failed to execute with error:\n{last_error}\n\n"
                            "Fix the SQL script for SQLite syntax and foreign-key ordering. "
                            "Return ONLY the complete corrected SQLite SQL script (no explanations, no markdown)."
                        ),
                    }
                )

    raise DBGenerationError(
        f"Failed to generate valid SQLite database after {max_attempts} attempt(s). Last error: {last_error}",
        attempts=max_attempts,
        last_sql=last_sql,
    )
