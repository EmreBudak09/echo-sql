"""Multi-database connection manager supporting SQLite switching, uploads, AI DBs, and MSSQL."""

from __future__ import annotations

import importlib.util
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from app.config import DATABASES_DIR, DEFAULT_DB_PATH, settings
from app.db.connector import DatabaseConnector

DEFAULT_DB_NAME = DEFAULT_DB_PATH.name
ALLOWED_SQLITE_EXTENSIONS: frozenset[str] = frozenset({".db", ".sqlite", ".sqlite3"})
SQLITE_MAGIC_HEADER = b"SQLite format 3\x00"
META_FILE = DATABASES_DIR / ".meta.json"
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB


class DatabaseManagerError(RuntimeError):
    """Base error for multi-database management operations."""


class MissingDriverError(DatabaseManagerError):
    """Raised when an optional database driver (e.g., pyodbc for MSSQL) is not installed."""


class DatabaseNotFoundError(DatabaseManagerError):
    """Raised when attempting to switch to or delete a nonexistent database."""


def sanitize_db_name(raw_name: str, default_ext: str = ".db") -> str:
    """Convert user-supplied database name into a safe SQLite filename."""
    cleaned = (raw_name or "").strip()
    if not cleaned:
        raise DatabaseManagerError("Database name cannot be empty.")

    # Strip directory components to prevent path traversal
    base = Path(cleaned).name
    lower_base = base.lower()
    ext = default_ext
    for allowed in ALLOWED_SQLITE_EXTENSIONS:
        if lower_base.endswith(allowed):
            ext = allowed
            base = base[: -len(allowed)]
            break

    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", base).strip("_-").lower()
    if not slug:
        raise DatabaseManagerError(
            "Database name must contain letters or numbers (e.g., 'gym_tracker')."
        )
    if len(slug) > 64:
        slug = slug[:64].rstrip("_-")

    return f"{slug}{ext}"


def validate_sqlite_file_bytes(filename: str, content: bytes) -> None:
    """Verify file extension, size, and SQLite 3 magic header before saving."""
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_SQLITE_EXTENSIONS:
        allowed_list = ", ".join(sorted(ALLOWED_SQLITE_EXTENSIONS))
        raise DatabaseManagerError(
            f"Unsupported file type '{ext or 'none'}'. Allowed extensions: {allowed_list}"
        )
    if not content:
        raise DatabaseManagerError("Uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise DatabaseManagerError(
            f"File exceeds maximum allowed size ({MAX_UPLOAD_BYTES // (1024 * 1024)} MB)."
        )
    if len(content) < len(SQLITE_MAGIC_HEADER) or not content.startswith(SQLITE_MAGIC_HEADER):
        raise DatabaseManagerError(
            "Invalid SQLite file: missing 'SQLite format 3' header signature."
        )


def _load_meta() -> dict[str, dict[str, Any]]:
    if not META_FILE.exists():
        return {}
    try:
        data = json.loads(META_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_meta(meta: dict[str, dict[str, Any]]) -> None:
    DATABASES_DIR.mkdir(parents=True, exist_ok=True)
    META_FILE.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def _file_url(path: Path) -> str:
    return f"sqlite:///{path.resolve().as_posix()}"


def _count_sqlite_tables(path: Path) -> int:
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            cur = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';"
            )
            return int(cur.fetchone()[0] or 0)
        finally:
            conn.close()
    except Exception:
        return 0


class DatabaseManager:
    """Manages active SQLAlchemy connection and local/remote database registry."""

    def __init__(self) -> None:
        DATABASES_DIR.mkdir(parents=True, exist_ok=True)
        self._active_name: str = DEFAULT_DB_NAME
        self._active_source: str = "sample"
        self._active_connector: DatabaseConnector = DatabaseConnector(
            database_url=settings.database_url,
            timeout_seconds=settings.query_timeout_seconds,
            label=DEFAULT_DB_NAME if settings.is_sqlite else None,
        )
        if not settings.is_sqlite:
            self._active_name = self._active_connector.database_label
            self._active_source = "mssql" if settings.is_mssql else "external"

    @property
    def active_name(self) -> str:
        return self._active_name

    @property
    def active_source(self) -> str:
        return self._active_source

    def get_active_connector(self) -> DatabaseConnector:
        """Return the currently active SQLAlchemy DatabaseConnector."""
        return self._active_connector

    def _swap_connector(self, connector: DatabaseConnector, name: str, source: str) -> None:
        old = self._active_connector
        self._active_connector = connector
        self._active_name = name
        self._active_source = source
        if old is not connector:
            try:
                old.dispose()
            except Exception:
                pass

    def _resolve_sqlite_path(self, name: str) -> Path:
        if name == DEFAULT_DB_NAME or name == "default" or name == "sample":
            return DEFAULT_DB_PATH
        safe = Path(name).name
        candidate = (DATABASES_DIR / safe).resolve()
        if candidate.parent != DATABASES_DIR.resolve():
            raise DatabaseManagerError("Invalid database path.")
        if not candidate.exists():
            raise DatabaseNotFoundError(f"Database '{safe}' not found.")
        return candidate

    def register_sqlite_metadata(
        self,
        filename: str,
        source: str,
        description: str | None = None,
    ) -> None:
        meta = _load_meta()
        meta[filename] = {
            "source": source,
            "description": description,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _save_meta(meta)

    def remove_sqlite_metadata(self, filename: str) -> None:
        meta = _load_meta()
        if filename in meta:
            meta.pop(filename, None)
            _save_meta(meta)

    def list_databases(self) -> dict[str, Any]:
        """List sample, uploaded, AI-generated SQLite DBs and active MSSQL connection (if any)."""
        DATABASES_DIR.mkdir(parents=True, exist_ok=True)
        meta = _load_meta()
        items: list[dict[str, Any]] = []

        # Default sample DB
        if DEFAULT_DB_PATH.exists():
            stat = DEFAULT_DB_PATH.stat()
            items.append(
                {
                    "name": DEFAULT_DB_NAME,
                    "dialect": "sqlite",
                    "source": "sample",
                    "is_active": self._active_name == DEFAULT_DB_NAME and self._active_source == "sample",
                    "deletable": False,
                    "size_kb": round(stat.st_size / 1024, 1),
                    "table_count": _count_sqlite_tables(DEFAULT_DB_PATH),
                    "description": "Default e-commerce & logistics sample database",
                }
            )

        # User-uploaded and AI-generated SQLite DBs in data/databases/
        for path in sorted(DATABASES_DIR.iterdir(), key=lambda p: p.name.lower()):
            if not path.is_file() or path.suffix.lower() not in ALLOWED_SQLITE_EXTENSIONS:
                continue
            info = meta.get(path.name, {})
            stat = path.stat()
            source = info.get("source", "uploaded")
            items.append(
                {
                    "name": path.name,
                    "dialect": "sqlite",
                    "source": source,
                    "is_active": self._active_name == path.name and self._active_source != "mssql",
                    "deletable": True,
                    "size_kb": round(stat.st_size / 1024, 1),
                    "table_count": _count_sqlite_tables(path),
                    "description": info.get("description"),
                    "created_at": info.get("created_at"),
                }
            )

        # Active MSSQL connection entry
        if self._active_source == "mssql":
            items.append(
                {
                    "name": self._active_name,
                    "dialect": "mssql",
                    "source": "mssql",
                    "is_active": True,
                    "deletable": False,
                    "size_kb": None,
                    "table_count": None,
                    "description": "Active external MSSQL connection",
                }
            )

        return {
            "active": self._active_name,
            "active_source": self._active_source,
            "active_dialect": self._active_connector.dialect_name,
            "databases": items,
        }

    def switch_to(self, name: str) -> dict[str, Any]:
        """Switch active connection to an existing SQLite DB (or reset to sample DB)."""
        target = (name or "").strip()
        if not target or target.lower() in {"default", "sample", DEFAULT_DB_NAME.lower()}:
            connector = DatabaseConnector(
                database_url=_file_url(DEFAULT_DB_PATH),
                timeout_seconds=settings.query_timeout_seconds,
                label=DEFAULT_DB_NAME,
            )
            ok, err = connector.ping()
            if not ok:
                connector.dispose()
                raise DatabaseManagerError(f"Failed to open sample database: {err}")
            self._swap_connector(connector, DEFAULT_DB_NAME, "sample")
            return {"name": DEFAULT_DB_NAME, "dialect": "sqlite", "source": "sample"}

        db_path = self._resolve_sqlite_path(target)
        connector = DatabaseConnector(
            database_url=_file_url(db_path),
            timeout_seconds=settings.query_timeout_seconds,
            label=db_path.name,
        )
        ok, err = connector.ping()
        if not ok:
            connector.dispose()
            raise DatabaseManagerError(f"Failed to open '{db_path.name}': {err}")

        meta = _load_meta().get(db_path.name, {})
        source = meta.get("source", "uploaded")
        self._swap_connector(connector, db_path.name, source)
        return {"name": db_path.name, "dialect": "sqlite", "source": source}

    def save_uploaded_sqlite(self, original_filename: str, content: bytes) -> dict[str, Any]:
        """Validate, save to data/databases/, verify readability, and activate uploaded SQLite DB."""
        validate_sqlite_file_bytes(original_filename, content)
        DATABASES_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = sanitize_db_name(original_filename)
        if safe_name == DEFAULT_DB_NAME:
            safe_name = f"uploaded_{safe_name}"

        dest_path = DATABASES_DIR / safe_name
        dest_path.write_bytes(content)

        # Verify SQLite can actually read tables from the uploaded file
        try:
            conn = sqlite3.connect(f"file:{dest_path.as_posix()}?mode=ro", uri=True)
            try:
                conn.execute("SELECT name FROM sqlite_master WHERE type='table' LIMIT 1;").fetchall()
            finally:
                conn.close()
        except sqlite3.DatabaseError as exc:
            dest_path.unlink(missing_ok=True)
            raise DatabaseManagerError(f"Uploaded file is not a readable SQLite database: {exc}") from exc

        self.register_sqlite_metadata(safe_name, source="uploaded", description=f"Uploaded from {Path(original_filename).name}")
        return self.switch_to(safe_name)

    def connect_mssql(
        self,
        server: str | None = None,
        database: str | None = None,
        username: str | None = None,
        password: str | None = None,
        driver: str | None = None,
        port: int | None = None,
        connection_string: str | None = None,
    ) -> dict[str, Any]:
        """Test and activate an MSSQL connection (gracefully reports missing pyodbc driver)."""
        if importlib.util.find_spec("pyodbc") is None:
            raise MissingDriverError(
                "Optional MSSQL driver 'pyodbc' is not installed in this venv. "
                "Install it with `pip install pyodbc` and ensure Microsoft ODBC Driver 17 or 18 "
                "for SQL Server is installed on your machine."
            )

        if connection_string and connection_string.strip():
            url = connection_string.strip()
            if not url.lower().startswith("mssql"):
                raise DatabaseManagerError(
                    "Connection string must start with 'mssql+' (e.g., mssql+pyodbc://...)."
                )
            label = "mssql_external"
            try:
                # Best-effort label extraction from URL
                after_slash = url.split("?", 1)[0].rsplit("/", 1)[-1]
                if after_slash:
                    label = after_slash
            except Exception:
                pass
        else:
            if not server or not database:
                raise DatabaseManagerError(
                    "Provide either a full MSSQL connection_string or both 'server' and 'database'."
                )
            host = f"{server.strip()},{port}" if port else server.strip()
            odbc_driver = (driver or "ODBC Driver 17 for SQL Server").strip()
            encoded_driver = quote_plus(odbc_driver)
            if username and password is not None:
                user = quote_plus(username.strip())
                pwd = quote_plus(password)
                url = f"mssql+pyodbc://{user}:{pwd}@{host}/{quote_plus(database.strip())}?driver={encoded_driver}"
            else:
                url = f"mssql+pyodbc://@{host}/{quote_plus(database.strip())}?driver={encoded_driver}&trusted_connection=yes"
            label = database.strip()

        connector = DatabaseConnector(
            database_url=url,
            timeout_seconds=settings.query_timeout_seconds,
            label=label,
        )
        ok, err = connector.ping()
        if not ok:
            connector.dispose()
            raise DatabaseManagerError(f"Could not connect to MSSQL database '{label}': {err}")

        self._swap_connector(connector, label, "mssql")
        return {"name": label, "dialect": "mssql", "source": "mssql"}

    def delete_database(self, name: str) -> dict[str, Any]:
        """Safely delete a user-uploaded or AI-generated SQLite DB (protects default sample DB)."""
        safe_name = Path((name or "").strip()).name
        if not safe_name or safe_name == DEFAULT_DB_NAME or safe_name.lower() in {"default", "sample"}:
            raise DatabaseManagerError(
                f"Cannot delete the default sample database '{DEFAULT_DB_NAME}'."
            )

        db_path = self._resolve_sqlite_path(safe_name)

        switched_back = False
        if self._active_name == db_path.name and self._active_source != "mssql":
            self.switch_to(DEFAULT_DB_NAME)
            switched_back = True

        db_path.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm", "-journal"):
            Path(f"{db_path}{suffix}").unlink(missing_ok=True)
        self.remove_sqlite_metadata(db_path.name)

        return {
            "deleted": db_path.name,
            "switched_to": DEFAULT_DB_NAME if switched_back else self._active_name,
        }


db_manager = DatabaseManager()
