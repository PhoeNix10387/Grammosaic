import sqlite3

import pytest
from sqlalchemy.exc import OperationalError

from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Database, sqlite_file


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


@pytest.mark.parametrize(
    "url", [
        "sqlite://", "sqlite+pysqlite:///:memory:",
        "sqlite:///file:tmp?mode=memory&cache=shared&uri=true",
        "sqlite:///file:db?mode=ro&uri=true", "sqlite:///file:db?immutable=true&uri=true",
    ],
)
def test_writable_maintenance_never_promotes_read_only_or_memory_stores(tmp_path, monkeypatch, url):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError):
        sqlite_file(url, writable=True)
    assert not list(tmp_path.iterdir())


def test_copied_config_uses_its_own_database_even_after_original_was_read(tmp_path):
    original = ResourceConfig(runtime_root=tmp_path / "source", database_url_override=None)
    expected = original.database_url
    restored = original.model_copy(update={"runtime_root": tmp_path / "copy"})
    assert restored.database_url != expected
    assert sqlite_file(restored.database_url).path == tmp_path / "copy/state/accounts.sqlite3"
