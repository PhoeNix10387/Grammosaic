from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


class Database:
    def __init__(self, url: str) -> None:
        self.engine = create_engine(
            url,
            connect_args={"check_same_thread": False},
            future=True,
        )
        self._configure_sqlite(self.engine)
        self.session_factory = sessionmaker(
            bind=self.engine,
            class_=Session,
            expire_on_commit=False,
        )

    @staticmethod
    def _configure_sqlite(engine: Engine) -> None:
        if engine.dialect.name != "sqlite":
            return

        args, options = engine.dialect.create_connect_args(engine.url)
        filename = args[0]
        file_uri = options.get("uri") and filename.startswith("file:")
        if filename != ":memory:" and not file_uri:
            Path(filename).parent.mkdir(parents=True, exist_ok=True)
        query = engine.url.query
        read_only = file_uri and (
            query.get("mode") == "ro" or query.get("immutable") in {"1", "yes", "true", "on"}
        )

        @event.listens_for(engine, "connect")
        def set_sqlite_pragmas(dbapi_connection: object, _record: object) -> None:
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA foreign_keys=ON")
            # Allow brief competing writes and disk stalls without replaying a transaction.
            cursor.execute("PRAGMA busy_timeout=15000")
            if not read_only:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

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
