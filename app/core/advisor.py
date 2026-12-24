"""SQLite EXPLAIN QUERY PLAN analyzer and index suggestion engine."""

from __future__ import annotations

import re
from typing import Any

# Matches SQLite EXPLAIN QUERY PLAN lines like:
#   SCAN orders
#   SCAN s (table name or alias)
#   SCAN orders AS o
#   SCAN orders USING INDEX idx_orders_status
_SCAN_RE = re.compile(
    r"\bSCAN\s+(?:TABLE\s+)?(?P<table>[A-Za-z_][A-Za-z0-9_]*)(?:\s+AS\s+(?P<alias>[A-Za-z_][A-Za-z0-9_]*))?(?P<rest>.*)$",
    re.IGNORECASE,
)
_SEARCH_RE = re.compile(
    r"\bSEARCH\s+(?:TABLE\s+)?(?P<table>[A-Za-z_][A-Za-z0-9_]*)(?:\s+AS\s+(?P<alias>[A-Za-z_][A-Za-z0-9_]*))?(?P<rest>.*)$",
    re.IGNORECASE,
)
_TEMP_BTREE_RE = re.compile(
    r"USE\s+TEMP\s+B-TREE\s+FOR\s+(?P<reason>[A-Z\s-]+)",
    re.IGNORECASE,
)
_AUTO_INDEX_RE = re.compile(
    r"AUTOMATIC\s+(?:PARTIAL\s+)?(?:COVERING\s+)?INDEX\s*\((?P<cols>[^)]+)\)",
    re.IGNORECASE,
)
_TABLE_ALIAS_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+[\"`\[]?(?P<table>[A-Za-z_][A-Za-z0-9_]*)[\"`\]]?(?:\s+(?:AS\s+)?(?P<alias>[A-Za-z_][A-Za-z0-9_]*))?",
    re.IGNORECASE,
)
_QUALIFIED_COL_RE = re.compile(
    r"\b(?P<qualifier>[A-Za-z_][A-Za-z0-9_]*)\.(?P<column>[A-Za-z_][A-Za-z0-9_]*)\b"
)
_CLAUSE_STOP_WORDS = frozenset(
    {
        "ON", "WHERE", "GROUP", "ORDER", "HAVING", "LIMIT", "JOIN", "INNER",
        "LEFT", "RIGHT", "CROSS", "FULL", "OUTER", "UNION", "EXCEPT", "INTERSECT",
        "SET", "AS", "AND", "OR",
    }
)


def _extract_table_aliases(sql: str) -> dict[str, str]:
    """Map SQL table names and aliases (lowercase) -> real table name."""
    aliases: dict[str, str] = {}
    for match in _TABLE_ALIAS_RE.finditer(sql):
        table = match.group("table")
        alias = match.group("alias")
        aliases[table.lower()] = table
        if alias and alias.upper() not in _CLAUSE_STOP_WORDS:
            aliases[alias.lower()] = table
    return aliases


def _extract_clause_text(sql: str, keyword: str) -> str:
    """Extract text following a top-level clause keyword (WHERE, GROUP BY, ORDER BY)."""
    pattern = re.compile(
        rf"\b{keyword}\b([\s\S]*?)(?:\b(?:GROUP\s+BY|ORDER\s+BY|HAVING|LIMIT|UNION|EXCEPT|INTERSECT)\b|$)",
        re.IGNORECASE,
    )
    chunks = [m.group(1) for m in pattern.finditer(sql)]
    return " ".join(chunks)


def _guess_index_columns(
    table: str,
    sql: str,
    aliases: dict[str, str],
    schema_columns: dict[str, set[str]],
    indexed_columns: dict[str, set[str]],
) -> list[str]:
    """Heuristically pick candidate columns for CREATE INDEX on `table`."""
    valid_cols = schema_columns.get(table.lower(), set())
    already_indexed = indexed_columns.get(table.lower(), set())
    candidates: list[str] = []

    def _add(col: str) -> None:
        col_l = col.lower()
        if col_l in valid_cols and col_l not in already_indexed and col_l not in {c.lower() for c in candidates}:
            candidates.append(col)

    # 1. Qualified columns referenced in WHERE / ON / GROUP BY / ORDER BY
    where_text = _extract_clause_text(sql, "WHERE")
    group_text = _extract_clause_text(sql, r"GROUP\s+BY")
    order_text = _extract_clause_text(sql, r"ORDER\s+BY")
    join_on_text = " ".join(
        m.group(1)
        for m in re.finditer(
            r"\bON\b([\s\S]*?)(?:\b(?:JOIN|INNER|LEFT|RIGHT|CROSS|WHERE|GROUP\s+BY|ORDER\s+BY|HAVING|LIMIT)\b|$)",
            sql,
            re.IGNORECASE,
        )
    )

    for section in (where_text, join_on_text, group_text, order_text):
        for q_match in _QUALIFIED_COL_RE.finditer(section):
            qual = q_match.group("qualifier").lower()
            col = q_match.group("column")
            if aliases.get(qual, "").lower() == table.lower():
                _add(col)

    # 2. Unqualified column names appearing in WHERE / GROUP BY / ORDER BY (single-table queries)
    if not candidates and valid_cols:
        for section in (where_text, group_text, order_text):
            for tok in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", section):
                if tok.lower() in valid_cols:
                    _add(tok)

    return candidates[:3]


def _build_index_sql(table: str, columns: list[str]) -> str:
    safe_cols = "_".join(c.lower() for c in columns)
    cols_sql = ", ".join(columns)
    return f"CREATE INDEX idx_{table.lower()}_{safe_cols} ON {table} ({cols_sql});"


def _schema_lookups(schema: dict[str, Any] | None) -> tuple[dict[str, int], dict[str, set[str]], dict[str, set[str]]]:
    row_counts: dict[str, int] = {}
    columns_map: dict[str, set[str]] = {}
    indexed_map: dict[str, set[str]] = {}

    if not schema:
        return row_counts, columns_map, indexed_map

    for tbl in schema.get("tables", []):
        name_l = str(tbl.get("name", "")).lower()
        row_counts[name_l] = int(tbl.get("row_count", 0) or 0)
        columns_map[name_l] = {str(c.get("name", "")).lower() for c in tbl.get("columns", [])}

        idx_cols: set[str] = set()
        for pk in tbl.get("primary_keys", []):
            idx_cols.add(str(pk).lower())
        for idx in tbl.get("indexes", []):
            cols = idx.get("columns") or []
            if cols:
                # Leading index column is most relevant for lookups
                idx_cols.add(str(cols[0]).lower())
        indexed_map[name_l] = idx_cols

    return row_counts, columns_map, indexed_map


def analyze_query_plan(
    sql: str,
    query_plan: list[dict[str, Any]],
    dialect: str = "sqlite",
    schema: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Analyze EXPLAIN QUERY PLAN output and return structured performance insights."""
    if dialect != "sqlite":
        return [
            {
                "severity": "info",
                "category": "dialect",
                "title": "Plan Advisor (SQLite Only)",
                "message": f"Automated index advice currently targets SQLite EXPLAIN QUERY PLAN (active dialect: {dialect}).",
                "table": None,
                "suggested_sql": None,
            }
        ]

    if not query_plan:
        return []

    aliases = _extract_table_aliases(sql)
    row_counts, schema_columns, indexed_columns = _schema_lookups(schema)
    insights: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str | None]] = set()
    has_scan_or_temp = False

    for step in query_plan:
        detail = str(step.get("detail", "")).strip()
        upper = detail.upper()

        # 1. Full table scan detection
        scan_match = _SCAN_RE.match(detail)
        if scan_match:
            raw_table = scan_match.group("table")
            rest = scan_match.group("rest") or ""
            rest_upper = rest.upper()
            table_name = aliases.get(raw_table.lower(), raw_table)
            rows = row_counts.get(table_name.lower(), 0)

            # Skip CTE / subquery virtual tables
            if table_name.lower() in schema_columns or rows > 0:
                using_index = "USING INDEX" in rest_upper or "USING COVERING INDEX" in rest_upper
                if not using_index:
                    key = ("full_scan", table_name.lower())
                    if key not in seen_keys:
                        seen_keys.add(key)
                        has_scan_or_temp = True
                        severity = "critical" if rows >= 5000 else ("warning" if rows >= 100 else "info")
                        candidate_cols = _guess_index_columns(
                            table_name, sql, aliases, schema_columns, indexed_columns
                        )
                        suggested = _build_index_sql(table_name, candidate_cols) if candidate_cols else None
                        row_note = f" (~{rows:,} rows)" if rows else ""
                        msg = f"Full table scan detected on '{table_name}'{row_note}."
                        if suggested:
                            msg += f" Filtering or joining on {', '.join(candidate_cols)} could benefit from an index."
                        else:
                            msg += " Consider adding a selective WHERE filter or an index on frequently queried columns."
                        insights.append(
                            {
                                "severity": severity,
                                "category": "full_scan",
                                "title": f"Full Table Scan: {table_name}",
                                "message": msg,
                                "table": table_name,
                                "suggested_sql": suggested,
                            }
                        )
                elif "USING COVERING INDEX" in rest_upper:
                    key = ("covering_scan", table_name.lower())
                    if key not in seen_keys:
                        seen_keys.add(key)
                        insights.append(
                            {
                                "severity": "info",
                                "category": "index_scan",
                                "title": f"Covering Index Scan: {table_name}",
                                "message": f"SQLite scanned a covering index on '{table_name}' instead of reading the full table.",
                                "table": table_name,
                                "suggested_sql": None,
                            }
                        )

        # 2. Automatic transient index created on the fly
        auto_match = _AUTO_INDEX_RE.search(detail)
        if auto_match:
            has_scan_or_temp = True
            cols_raw = auto_match.group("cols").strip()
            search_m = _SEARCH_RE.match(detail)
            table_name = aliases.get(search_m.group("table").lower(), search_m.group("table")) if search_m else None
            key = ("auto_index", table_name.lower() if table_name else cols_raw.lower())
            if key not in seen_keys:
                seen_keys.add(key)
                clean_cols = [c.strip().split()[0].rstrip("?") for c in cols_raw.split(",") if c.strip()]
                suggested = _build_index_sql(table_name, clean_cols) if table_name and clean_cols else None
                insights.append(
                    {
                        "severity": "warning",
                        "category": "auto_index",
                        "title": "Automatic Temporary Index",
                        "message": (
                            f"SQLite built an automatic index on ({cols_raw}) at runtime"
                            + (f" for '{table_name}'." if table_name else ".")
                            + " Creating a persistent index will avoid rebuilding it on every query."
                        ),
                        "table": table_name,
                        "suggested_sql": suggested,
                    }
                )

        # 3. Temp B-Tree for sorting / grouping / distinct
        btree_match = _TEMP_BTREE_RE.search(detail)
        if btree_match:
            has_scan_or_temp = True
            reason = btree_match.group("reason").strip().upper()
            key = ("temp_btree", reason)
            if key not in seen_keys:
                seen_keys.add(key)
                clause_kw = r"GROUP\s+BY" if "GROUP" in reason else (r"ORDER\s+BY" if "ORDER" in reason else "")
                suggested = None
                if clause_kw:
                    clause_text = _extract_clause_text(sql, clause_kw)
                    for tbl in sorted(set(aliases.values())):
                        cols = _guess_index_columns(tbl, f"{clause_kw.replace(chr(92)+'s+', ' ')} {clause_text}", aliases, schema_columns, indexed_columns)
                        if cols:
                            suggested = _build_index_sql(tbl, cols)
                            break
                insights.append(
                    {
                        "severity": "warning",
                        "category": "temp_btree",
                        "title": f"Temp B-Tree for {reason}",
                        "message": (
                            f"SQLite allocated a temporary B-tree to perform {reason}. "
                            "For large result sets, a matching index on the sorted/grouped column(s) can speed this up."
                        ),
                        "table": None,
                        "suggested_sql": suggested,
                    }
                )

        # 4. Good index usage confirmation
        if "SEARCH" in upper and "USING INDEX" in upper and "AUTOMATIC" not in upper:
            search_match = _SEARCH_RE.match(detail)
            if search_match:
                table_name = aliases.get(search_match.group("table").lower(), search_match.group("table"))
                key = ("good_index", table_name.lower())
                if key not in seen_keys:
                    seen_keys.add(key)
                    insights.append(
                        {
                            "severity": "info",
                            "category": "index_usage",
                            "title": f"Indexed Lookup: {table_name}",
                            "message": f"Good! '{table_name}' uses an existing index for fast lookups.",
                            "table": table_name,
                            "suggested_sql": None,
                        }
                    )

    if not insights and not has_scan_or_temp:
        insights.append(
            {
                "severity": "info",
                "category": "optimal",
                "title": "No Bottlenecks Detected",
                "message": "The query plan looks clean with no full table scans or temporary B-trees detected.",
                "table": None,
                "suggested_sql": None,
            }
        )

    return insights
