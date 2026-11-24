"""Temporary fixture stores need payload persistence, not crash-recovery durability."""

import sqlite3
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def temporary_sqlite_journals(monkeypatch, tmp_path):
    """Avoid host fsync contention only for new stores inside this test's directory.

    Published sources and URI/read-only connections are untouched. Tests still create
    real on-disk SQLite assets and verify their bytes, content, reopening and revocation.
    Crash durability is outside these domain tests; production construction is unchanged.
    """
    original = sqlite3.connect

    def connect(database, *args, **kwargs):
        connection = original(database, *args, **kwargs)
        if (
            not kwargs.get("uri")
            and str(database) != ":memory:"
            and Path(database).resolve().is_relative_to(tmp_path)
        ):
            connection.execute("PRAGMA journal_mode=MEMORY")
            connection.execute("PRAGMA synchronous=OFF")
        return connection

    monkeypatch.setattr(sqlite3, "connect", connect)
