import sqlite3

import pytest
from sqlalchemy.exc import OperationalError

from grammosaic.platform.database import Database


def test_plain_database_creates_parent_and_persists_data(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    database = Database("sqlite+pysqlite:///nested/example.sqlite?timeout=1")
    try:
        with database.engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE example (value INTEGER)")
            connection.exec_driver_sql("INSERT INTO example VALUES (7)")
    finally:
        database.dispose()
    with sqlite3.connect(tmp_path / "nested/example.sqlite") as connection:
        assert connection.execute("SELECT value FROM example").fetchone() == (7,)


@pytest.mark.parametrize("absolute", [True, False])
def test_read_only_uri_reads_without_creating_directories(tmp_path, monkeypatch, absolute):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "source"
    source.mkdir()
    path = source / "example.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE example (value INTEGER)")
        connection.execute("INSERT INTO example VALUES (7)")
    before = set(tmp_path.rglob("*"))
    uri = path.as_uri() if absolute else "file:source/example.sqlite"
    database = Database(f"sqlite+pysqlite:///{uri}?mode=ro&uri=true")
    try:
        with database.engine.connect() as reader:
            assert reader.exec_driver_sql("SELECT value FROM example").scalar_one() == 7
            with pytest.raises(OperationalError, match="readonly"):
                reader.exec_driver_sql("INSERT INTO example VALUES (8)")
    finally:
        database.dispose()
    assert set(tmp_path.rglob("*")) == before


def test_missing_read_only_target_stays_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    database = Database("sqlite+pysqlite:///file:missing/example.sqlite?mode=ro&uri=true")
    try:
        with pytest.raises(OperationalError, match="unable to open database file"):
            database.check()
    finally:
        database.dispose()
    assert list(tmp_path.iterdir()) == []
