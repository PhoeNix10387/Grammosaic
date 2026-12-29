"""Commit the complete workspace schema or leave the previous installation intact."""

import sqlite3
from contextlib import closing, contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.accounts.service import AuthService
from grammosaic.app.http import create_app
from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Database
from grammosaic.research.privacy import before_recovery, journal_path, write_decisions
from grammosaic.storage.workspace import ResearchRecord, TaskRow
from scripts.ops.initialize_workspace import initialize, initialize_schema
from scripts.ops.restore_workspace import restore_runtime, snapshot_runtime
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


@contextmanager
def interrupt(statement):
    def fail(connection, cursor, sql, *args):
        if statement in sql:
            raise OSError("interrupted installation")

    event.listen(Engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(OSError, match="interrupted installation"):
            yield
    finally:
        event.remove(Engine, "before_cursor_execute", fail)


def schema(db):
    return dict(db.execute("SELECT name, sql FROM sqlite_master"))


def triggers(db):
    return dict(db.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'"))


def test_adding_first_workspace_to_accounts_preserves_login(tmp_path):
    config = ResourceConfig(runtime_root=tmp_path, database_url_override=None)
    database = Database(config.database_url)
    try:
        initialize_accounts(database)
        auth = AuthService(database, session_lifetime_hours=1)
        owner, token, _ = auth.register("owner", "isolated-password")
        initialize(config)
        assert auth.user_for_token(token) == owner
        with database.engine.connect() as db:
            assert db.exec_driver_sql("SELECT count(*) FROM privacy_domain").scalar_one() == 1
    finally:
        database.dispose()


@pytest.mark.parametrize("statement", ["INSERT INTO privacy_domain", "CREATE INDEX IF NOT EXISTS"])
def test_first_installation_can_restart_after_failure(tmp_path, statement):
    config = ResourceConfig(runtime_root=tmp_path, database_url_override=None)
    with interrupt(statement):
        initialize(config)
    with closing(sqlite3.connect(tmp_path / "state/accounts.sqlite3")) as db:
        assert schema(db) == {}
        initialize(config)
        [(domain,)] = db.execute("SELECT id FROM privacy_domain")
        assert len(triggers(db)) == 24
        database = Database(config.database_url)
        try:
            before_recovery(database, tmp_path)
        finally:
            database.dispose()
        version = db.execute("PRAGMA schema_version").fetchone()
        initialize(config)
        assert db.execute("PRAGMA schema_version").fetchone() == version
        assert db.execute("SELECT * FROM privacy_domain").fetchall() == [(domain, 1)]


@pytest.mark.parametrize("partial", [False, True])
def test_interrupted_upgrade_and_partial_trigger_repair(tmp_path, partial):
    path = tmp_path / "upgrade.db"
    url = f"sqlite+pysqlite:///{path}"
    initialize_schema(url)
    with closing(sqlite3.connect(path)) as db:
        original = triggers(db)
        domain = db.execute("SELECT * FROM privacy_domain").fetchall()
        for name in original:
            if not partial or name != "workspace_tasks_feed_insert":
                db.execute(f"DROP TRIGGER {name}")
        if not partial:
            db.execute("DROP TABLE workspace_workbench_revisions")
        previous = schema(db)
        with interrupt("CREATE TRIGGER workspace_tasks_feed_delete"):
            initialize_schema(url)
        assert schema(db) == previous
        initialize_schema(url)
        assert triggers(db) == original
        assert db.execute("SELECT * FROM privacy_domain").fetchall() == domain


@pytest.mark.parametrize("damage", [
    "DROP TABLE privacy_domain",
    "DELETE FROM privacy_domain",
    "UPDATE privacy_domain SET id='invalid'",
    "INSERT INTO privacy_domain VALUES ('duplicate', 0)",
    "UPDATE privacy_domain SET journal_started=1",
])
def test_existing_workspace_never_replaces_missing_identity_or_journal(tmp_path, damage):
    config = ResourceConfig(runtime_root=tmp_path, database_url_override=None)
    initialize(config)
    with closing(sqlite3.connect(tmp_path / "state/accounts.sqlite3")) as db:
        db.execute(damage)
        db.commit()
        previous = list(db.iterdump())
        with pytest.raises(ValueError, match="privacy_domain|deletion journal"):
            initialize(config)
        assert list(db.iterdump()) == previous
        assert not journal_path(tmp_path).exists()


@pytest.mark.parametrize("existing", [False, True])
def test_journal_cannot_be_adopted_by_another_installation(tmp_path, existing):
    config = ResourceConfig(runtime_root=tmp_path, database_url_override=None)
    if existing:
        initialize(config)
    journal = journal_path(tmp_path)
    write_decisions(journal, str(uuid4()), {})
    original = journal.read_bytes()
    with pytest.raises(ValueError, match="different installation"):
        initialize(config)
    assert journal.read_bytes() == original
    if not existing:
        with closing(sqlite3.connect(tmp_path / "state/accounts.sqlite3")) as db:
            assert not schema(db)


def test_recovery_repairs_refresh_triggers_in_staging_and_fails_atomically(tmp_path):
    root, snapshot, target = (tmp_path / p for p in ("live", "snapshot", "recovered"))
    config = ResourceConfig(runtime_root=root, database_url_override=None)
    initialize(config)
    db = Database(config.database_url)
    rid, task = str(uuid4()), str(uuid4())
    try:
        AuthService(db, session_lifetime_hours=1).register("alice", "test-password")
        with db.session() as session:
            session.add(ResearchRecord(
                id=rid, owner_id="alice", version=1, view_version=1,
                updated_at="now", view={}, payload={},
            ))
            session.flush()
            session.add(TaskRow(
                id=task, research_id=rid, kind="assistant", status="succeeded",
                version=1, generation=1, payload={},
            ))
            session.commit()
        before_recovery(db, root)
        with db.engine.begin() as connection:
            connection.exec_driver_sql("DROP TRIGGER workspace_tasks_feed_update")
            connection.exec_driver_sql("DROP INDEX ix_workspace_task_artifacts_reading")
            connection.exec_driver_sql("DROP INDEX ix_workspace_background_turn")
    finally:
        db.dispose()
    with (
        pytest.raises(RuntimeError, match="workspace_tasks_feed_update"),
        TestClient(create_app(config)),
    ):
        pytest.fail("A service must not start with stale workbench revisions")
    with interrupt("CREATE TRIGGER workspace_tasks_feed_update"):
        snapshot_runtime(root, snapshot)
    assert not snapshot.exists()
    snapshot_runtime(root, snapshot)
    restore_runtime(snapshot, target, current=root)
    with closing(sqlite3.connect(root / "state/accounts.sqlite3")) as source:
        assert "workspace_tasks_feed_update" not in triggers(source)
    restored = config.model_copy(update={"runtime_root": target})
    db = Database(restored.database_url)
    try:
        before_recovery(db, target)
        store = TaskStore(SimpleNamespace(database=db), restored)
        with db.session() as session:
            previous = store._poll_tag(session, "alice", rid, "workbench")
        with db.engine.begin() as connection:
            assert connection.exec_driver_sql(
                "SELECT 1 FROM sqlite_master WHERE name='ix_workspace_task_artifacts_reading'"
            ).scalar_one() == 1
            assert connection.exec_driver_sql(
                "SELECT 1 FROM sqlite_master WHERE name='ix_workspace_background_turn'"
            ).scalar_one() == 1
            connection.exec_driver_sql("UPDATE workspace_tasks SET status='failed'")
        with db.session() as session:
            assert store._poll_tag(session, "alice", rid, "workbench") != previous
    finally:
        db.dispose()


def test_repaired_task_update_invalidates_open_workbench(clients, monkeypatch):
    client, _, config = clients
    study = create(client)
    root = f"/api/researches/{study['id']}/tasks"
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    request = op(expected_version=study["version"], question="看一下语序")
    task = client.post(root, json=request).json()
    with runtime.store.database.engine.begin() as db:
        db.exec_driver_sql("DROP TRIGGER workspace_tasks_feed_update")
        db.exec_driver_sql(
            "CREATE TRIGGER workspace_tasks_feed_update AFTER UPDATE ON workspace_tasks "
            "BEGIN SELECT 1; END"
        )
    initialize(config)
    url = root + "?view=workbench"
    headers = {"If-None-Match": client.get(url).headers["etag"]}
    assert client.get(url, headers=headers).status_code == 304
    with runtime.store.database.engine.begin() as db:
        db.exec_driver_sql("UPDATE workspace_tasks SET status='running' WHERE id=?", (task["id"],))
    response = client.get(url, headers=headers)
    assert response.status_code == 200
    assert response.headers["etag"] != headers["If-None-Match"]
    assert response.json()[0]["status"] == "running"
