from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from urllib.parse import unquote, urlsplit

from sqlalchemy import URL, Engine, create_engine, event, make_url, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


@dataclass(frozen=True)
class SQLiteFile:
    path: Path
    url: URL
    read_only: bool


def sqlite_sidecars(path: Path) -> list[str]:
    return [
        suffix for suffix in ("-wal", "-shm", "-journal") if os.path.lexists(str(path) + suffix)
    ]


def checked_sidecars(path: Path) -> list[str]:
    """Inspect before opening. Even mode=ro can create a missing WAL next to an old SHM."""
    extra = sqlite_sidecars(path)
    if any(Path(str(path) + suffix).is_symlink() for suffix in extra):
        raise ValueError("Unexpected SQLite sidecar link")
    if ("-shm" in extra) != ("-wal" in extra):
        raise ValueError("Incomplete SQLite WAL files. Recover the stopped database first.")
    if extra and not path.is_file():
        raise ValueError("Missing SQLite database for existing sidecars")
    return extra


def _sqlite_file(url: URL, dialect) -> SQLiteFile | None:
    # Ask the same driver that opens the connection to separate Python options
    # from the SQLite filename. Only file: URIs use percent encoding.
    args, options = dialect.create_connect_args(url)
    filename = args[0]
    if not filename or filename == ":memory:":
        return None
    uri = options.get("uri") and filename.startswith("file:")
    read_only = False
    if uri:
        parts = urlsplit(filename)
        if parts.netloc not in ("", "localhost"):
            raise ValueError("Expected a local SQLite file URI")
        filename = unquote(parts.path, errors="strict")
        if not filename or filename == ":memory:" or url.query.get("mode") == "memory":
            return None
        read_only = url.query.get("mode") == "ro" or str(url.query.get("immutable")).lower() in {
            "1", "yes", "true", "on",
        }
    path = Path(filename).resolve()
    return SQLiteFile(path, url.set(database=path.as_uri() if uri else str(path)), read_only)


def sqlite_file(url: str, *, writable: bool = False) -> SQLiteFile:
    """Locate an installation without connecting to SQLite or creating a directory."""
    parsed = make_url(url)
    if parsed.drivername not in {"sqlite", "sqlite+pysqlite"}:
        raise ValueError("Expected a file-backed SQLite database")
    target = _sqlite_file(parsed, parsed.get_dialect()())
    if target is None:
        raise ValueError("Expected a file-backed SQLite database")
    if writable and target.read_only:
        raise ValueError("Expected a writable SQLite database")
    return target


class Database:
    def __init__(self, url: str) -> None:
        self.engine = create_engine(
            url,
            connect_args={"check_same_thread": False},
            future=True,
        )
        self.sqlite_path = self._configure_sqlite(self.engine)
        self.session_factory = sessionmaker(
            bind=self.engine,
            class_=Session,
            expire_on_commit=False,
        )

    @staticmethod
    def _configure_sqlite(engine: Engine) -> Path | None:
        if engine.dialect.name != "sqlite":
            return None

        target = _sqlite_file(engine.url, engine.dialect)
        if target:
            checked_sidecars(target.path)
        if target and not target.url.database.startswith("file:"):
            target.path.parent.mkdir(parents=True, exist_ok=True)

        if target and not target.read_only:
            # SQLite lets every blocked writer poll for the same lock. A stream
            # of short commits can exhaust another task's busy timeout. Admit
            # one local contender at a time, only until it acquires the lock.
            writer = Lock()

            @event.listens_for(engine, "do_execute")
            def acquire_writer(cursor, statement, parameters, _context):
                if statement == "BEGIN IMMEDIATE":
                    with writer:
                        cursor.execute(statement, parameters)
                    return True
                return None

        @event.listens_for(engine, "connect")
        def set_sqlite_pragmas(dbapi_connection: object, _record: object) -> None:
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA foreign_keys=ON")
            # Allow brief competing writes and disk stalls without replaying a transaction.
            cursor.execute("PRAGMA busy_timeout=15000")
            if not (target and target.read_only):
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        return target.path if target else None

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self.session_factory()
        try:
            yield session
        finally:
            session.close()

    def check(self) -> None:
        with self.engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    def dispose(self) -> None:
        self.engine.dispose()
