"""Strict read-only SQL validator preventing mutating or multi-statement queries."""

from __future__ import annotations

import re
from dataclasses import dataclass

FORBIDDEN_KEYWORDS: frozenset[str] = frozenset(
    {
        "DROP",
        "DELETE",
        "UPDATE",
        "INSERT",
        "ALTER",
        "CREATE",
        "REPLACE",
        "TRUNCATE",
        "ATTACH",
        "DETACH",
        "VACUUM",
        "REINDEX",
        "PRAGMA",
        "MERGE",
        "GRANT",
        "REVOKE",
        "EXEC",
        "EXECUTE",
        "CALL",
        "BEGIN",
        "COMMIT",
        "ROLLBACK",
        "SAVEPOINT",
        "RELEASE",
        "ANALYZE",
        "EXPLAIN",
        "LOAD_EXTENSION",
    }
)

ALLOWED_START_KEYWORDS: frozenset[str] = frozenset({"SELECT", "WITH"})

# Matches SQL comments and single-quoted string literals while keeping double-quoted
# identifiers untouched so we can still inspect tokens cleanly.
_COMMENT_OR_STRING_RE = re.compile(
    r"""
    (?P<line_comment>--[^\n]*)
    | (?P<block_comment>/\*[\s\S]*?\*/)
    | (?P<single_quoted>'(?:''|[^'])*')
    """,
    re.VERBOSE,
)

_TOKEN_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")


class SQLValidationError(ValueError):
    """Raised when a SQL statement fails read-only security validation."""


@dataclass(frozen=True)
class ValidationResult:
    """Validated and normalized read-only SQL query."""

    sql: str
    statement_type: str


def _strip_comments_and_strings(sql: str) -> str:
    """Replace comments and string literals with whitespace for safe structural scanning."""

    def _replace(match: re.Match[str]) -> str:
        if match.group("line_comment") or match.group("block_comment"):
            return " "
        # Preserve token separation where a string literal was located
        return " '' "

    return _COMMENT_OR_STRING_RE.sub(_replace, sql)


def _strip_comments_only(sql: str) -> str:
    """Remove SQL comments while preserving string literals."""

    def _replace(match: re.Match[str]) -> str:
        if match.group("single_quoted"):
            return match.group(0)
        return " "

    return _COMMENT_OR_STRING_RE.sub(_replace, sql)


def validate_sql(raw_sql: str) -> ValidationResult:
    """Validate that raw_sql is a single, read-only SELECT or WITH statement.

    Raises SQLValidationError with a clear message if validation fails.
    """
    if not raw_sql or not raw_sql.strip():
        raise SQLValidationError("Query cannot be empty.")

    # Detect unclosed block comments before scanning
    if "/*" in raw_sql and "*/" not in raw_sql:
        raise SQLValidationError("Unclosed block comment detected in query.")

    sanitized = _strip_comments_and_strings(raw_sql).strip()
    if not sanitized:
        raise SQLValidationError("Query does not contain an executable SQL statement.")

    # Block multi-statement injection: allow at most one trailing semicolon
    if ";" in sanitized:
        without_trailing = sanitized.rstrip().rstrip(";").rstrip()
        if ";" in without_trailing:
            raise SQLValidationError(
                "Multi-statement queries are blocked. Please run a single SELECT statement."
            )

    # Check leading keyword
    first_match = _TOKEN_RE.search(sanitized)
    if not first_match:
        raise SQLValidationError("Query must start with SELECT or WITH.")

    start_keyword = first_match.group(0).upper()
    if start_keyword not in ALLOWED_START_KEYWORDS:
        if start_keyword in FORBIDDEN_KEYWORDS:
            raise SQLValidationError(
                f"Blocked forbidden statement '{start_keyword}'. Only read-only SELECT queries are allowed."
            )
        raise SQLValidationError(
            f"Unsupported statement '{start_keyword}'. Only read-only SELECT or WITH queries are allowed."
        )

    # Scan all keywords in the sanitized SQL (comments and string values removed)
    upper_tokens = {token.upper() for token in _TOKEN_RE.findall(sanitized)}
    blocked_found = sorted(upper_tokens & FORBIDDEN_KEYWORDS)
    if blocked_found:
        joined = ", ".join(blocked_found)
        raise SQLValidationError(
            f"Blocked forbidden keyword(s): {joined}. Only read-only SELECT queries are allowed."
        )

    # Guard against SELECT ... INTO (e.g., MSSQL table creation)
    if re.search(r"\bINTO\b", sanitized, re.IGNORECASE):
        raise SQLValidationError(
            "Blocked 'INTO' clause. Creating or exporting tables via SQL is not allowed."
        )

    # Return SQL without comments and without a trailing semicolon so EXPLAIN wraps cleanly
    normalized = _strip_comments_only(raw_sql).strip()
    normalized = normalized.rstrip(";").strip()

    return ValidationResult(sql=normalized, statement_type=start_keyword)
