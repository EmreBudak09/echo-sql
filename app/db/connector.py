"""SQLAlchemy engine and session wrapper (SQLite first, MSSQL-ready)."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings


def _build_engine(database_url: str, timeout_seconds: int) -> Engine:
    """Create a SQLAlchemy engine tuned for the configured database dialect."""
    kwargs: dict[str, Any] = {
        "future": True,
        "pool_pre_ping": True,
    }

    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {
            "check_same_thread": False,
            "timeout": timeout_seconds,
        }
    elif database_url.startswith("mssql"):
        # MSSQL plug-in readiness (e.g., mssql+pyodbc://...)
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10
        kwargs["connect_args"] = {
            "timeout": timeout_seconds,
        }

    engine = create_engine(database_url, **kwargs)

    if database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys = ON;")
            cursor.execute("PRAGMA busy_timeout = 5000;")
            cursor.close()

    return engine


class DatabaseConnector:
    """Manages the SQLAlchemy engine, sessions, and dialect metadata."""

    def __init__(
        self,
        database_url: str | None = None,
        timeout_seconds: int | None = None,
        label: str | None = None,
    ) -> None:
        self.database_url = database_url or settings.database_url
        self.timeout_seconds = timeout_seconds or settings.query_timeout_seconds
        self._label = label
        self._engine: Engine = _build_engine(self.database_url, self.timeout_seconds)
        self._session_factory = sessionmaker(
            bind=self._engine,
            autoflush=False,
            autocommit=False,
            future=True,
        )

    @property
    def engine(self) -> Engine:
        return self._engine

    @property
    def dialect_name(self) -> str:
        return self._engine.dialect.name

    @property
    def database_label(self) -> str:
        if self._label:
            return self._label
        if self.dialect_name == "sqlite" and settings.sqlite_db_path:
            return settings.sqlite_db_path.name
        return self._engine.url.database or self.dialect_name

    def dispose(self) -> None:
        """Dispose pooled connections held by this engine."""
        self._engine.dispose()

    @contextmanager
    def connect(self) -> Generator[Connection, None, None]:
        """Yield a managed SQLAlchemy connection."""
        with self._engine.connect() as conn:
            yield conn

    @contextmanager
    def session(self) -> Generator[Session, None, None]:
        """Yield a managed SQLAlchemy ORM/core session."""
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def ping(self) -> tuple[bool, str | None]:
        """Verify database connectivity with a lightweight query."""
        try:
            with self.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True, None
        except Exception as exc:
            return False, str(exc)


db = DatabaseConnector()
