"""Interleave real SQLite writes with research reset on a disposable installation."""

import sqlite3
from contextlib import closing

import pytest

from grammosaic.config import ResourceConfig
from scripts.ops import reset_researches


@pytest.fixture
def installation(tmp_path):
    config = ResourceConfig(runtime_root=tmp_path, database_url_override=None)
    path = tmp_path / "state/accounts.sqlite3"
    path.parent.mkdir()
    with closing(sqlite3.connect(path, timeout=0)) as writer:
        writer.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE privacy_domain(id TEXT PRIMARY KEY, journal_started BOOLEAN);
            INSERT INTO privacy_domain VALUES ('11111111-1111-4111-8111-111111111111', 0);
            CREATE TABLE users(id TEXT PRIMARY KEY);
            CREATE TABLE workspace_researches(
                id TEXT PRIMARY KEY, owner_id TEXT REFERENCES users(id), version INTEGER
            );
            CREATE TABLE workspace_tasks(
                research_id TEXT REFERENCES workspace_researches(id), status TEXT
            );
            CREATE TABLE workspace_code_runs(payload JSON);
            CREATE TABLE workspace_knowledge_uses(
                research_id TEXT REFERENCES workspace_researches(id), pending INTEGER
            );
            INSERT INTO users VALUES ('owner');
            INSERT INTO workspace_researches VALUES ('study', 'owner', 3);
            INSERT INTO workspace_tasks VALUES ('study', 'succeeded');
            INSERT INTO workspace_knowledge_uses VALUES ('study', 0);
        """)
        yield config, writer


def test_last_commit_before_reset_is_in_recovery_point(installation, monkeypatch):
    config, writer = installation
    connect = sqlite3.connect
    backup = reset_researches.backup_sqlite
    events = []

    class InterleavedConnection(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql == "BEGIN IMMEDIATE":
                with writer:
                    writer.execute("UPDATE workspace_researches SET version=4")
                events.append("committed")
            return super().execute(sql, *args)

    def after_backup(path, target):
        backup(path, target)
        with pytest.raises(sqlite3.OperationalError) as blocked, writer:
            writer.execute("UPDATE workspace_researches SET version=5")
        assert blocked.value.sqlite_errorcode == sqlite3.SQLITE_BUSY
        events.append("blocked")

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: connect(
        *a, factory=InterleavedConnection, **kw
    ))
    monkeypatch.setattr(reset_researches, "backup_sqlite", after_backup)
    report = reset_researches.reset(config)
    assert events == ["committed", "blocked"]
    assert writer.execute("SELECT * FROM workspace_researches").fetchall() == []
    assert writer.execute("SELECT * FROM users").fetchall() == [("owner",)]
    with closing(connect(report["backup"])) as saved:
        assert saved.execute("SELECT version FROM workspace_researches").fetchall() == [(4,)]


def test_failed_backup_verification_never_publishes_or_clears(installation, monkeypatch):
    config, writer = installation
    original = list(writer.iterdump())
    connect = sqlite3.connect

    class FailedCheck(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql == "PRAGMA integrity_check":
                return super().execute("SELECT 'simulated integrity failure'")
            return super().execute(sql, *args)

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: connect(*a, factory=FailedCheck, **kw))
    with pytest.raises(RuntimeError, match="integrity check"):
        reset_researches.reset(config)
    assert list(writer.iterdump()) == original
    assert not list((config.runtime_root / "backups").iterdir())


def test_delete_failure_rolls_back_already_deleted_children(installation):
    config, writer = installation
    writer.execute("""
        CREATE TRIGGER fail_after_tasks BEFORE DELETE ON workspace_researches
        WHEN NOT EXISTS (SELECT 1 FROM workspace_tasks)
        BEGIN SELECT RAISE(ABORT, 'task rows already deleted'); END
    """)
    original = list(writer.iterdump())
    with pytest.raises(sqlite3.IntegrityError, match="task rows already deleted"):
        reset_researches.reset(config)
    assert list(writer.iterdump()) == original
    directory = config.runtime_root / "backups"
    [backup] = directory.glob("*.sqlite3")
    with closing(sqlite3.connect(backup)) as saved:
        assert list(saved.iterdump()) == original
    assert not list(directory.glob("*.json"))


@pytest.mark.parametrize(("sql", "reason"), [
    ("UPDATE workspace_tasks SET status='queued'", "assistant"),
    ("UPDATE workspace_tasks SET status='running'", "assistant"),
    ("UPDATE workspace_tasks SET status='stopping'", "assistant"),
    ("UPDATE workspace_knowledge_uses SET pending=1", "borrowed thread"),
])
def test_reset_preserves_unfinished_work(installation, sql, reason):
    config, writer = installation
    with writer:
        writer.execute(sql)
    original = list(writer.iterdump())
    with pytest.raises(SystemExit, match=reason):
        reset_researches.reset(config)
    assert list(writer.iterdump()) == original
    assert not list((config.runtime_root / "backups").glob("*"))
