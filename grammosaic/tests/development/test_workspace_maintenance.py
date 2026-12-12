"""Exercise maintenance against disposable stores without starting the service."""

import asyncio
import sqlite3
import threading
from contextlib import closing
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.storage import PreparationRow
from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Database
from grammosaic.research import code_workspace
from scripts.ops import inspect_state
from scripts.ops.initialize_workspace import initialize
from scripts.ops.reset_researches import reset
from scripts.ops.restore_workspace import restore_runtime
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


@pytest.mark.parametrize("uri", [False, True])
def test_existing_file_is_backed_up_and_shared_by_readers(tmp_path, monkeypatch, uri):
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "root"
    root.mkdir()
    path = root / "语言 #1%20.db"
    with closing(sqlite3.connect(path)) as old:
        old.execute("CREATE TABLE original(value)")
    address = path.as_uri() + "?mode=rw&uri=true&timeout=2" if uri else f"{path}?timeout=2"
    config = ResourceConfig(runtime_root=root, database_url_override="sqlite+pysqlite:///" + address)
    initialize(config)
    [backup] = (root / "backups").glob("*.sqlite3")
    with closing(sqlite3.connect(backup)) as before:
        assert before.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [("original",)]
    monkeypatch.setattr(inspect_state, "ResourceConfig", lambda: config)
    assert inspect_state.inspect()["counts"] == {"users": 0, "sessions": 0}
    db = Database(config.database_url)
    tasks = TaskStore(SimpleNamespace(database=db), config)

    async def acquire():
        async with tasks.usage.slot("study", threading.Event()):
            assert (root / ".research-model-locks").is_dir()

    try:
        tag = tasks.poll_tag("owner", "study")
        with db.engine.begin() as connection:
            connection.exec_driver_sql("INSERT INTO original VALUES (42)")
        assert tag and tasks.poll_tag("owner", "study") != tag
        asyncio.run(acquire())
    finally:
        tasks.close_poll_reader()
        db.dispose()
    assert not (tmp_path / "file:").exists()
    assert not (root / "语言 ").exists()


def test_empty_sqlite_cannot_become_a_restored_workspace(tmp_path):
    source, target = tmp_path / "source", tmp_path / "copy"
    (source / "state").mkdir(parents=True)
    (source / "state/accounts.sqlite3").touch()
    with pytest.raises(ValueError, match="workspace"):
        restore_runtime(source, target)
    assert not target.exists()


def test_restored_workspace_requires_registered_upload_bytes(clients, tmp_path):
    client, _, cfg = clients
    rid = create(client)["id"]
    data = b"language,value\nabc,42\n"
    response = client.post(
        f"/api/researches/{rid}/files",
        params={"operation_id": uuid4().hex, "filename": "data.csv", "purpose": "data"},
        content=data, headers={"Content-Type": "application/octet-stream"},
    )
    response.raise_for_status()
    relative = f"uploads/{rid}/{response.json()['id']}/original"
    original = cfg.runtime_root / relative
    target = tmp_path.with_name(tmp_path.name + "-copy")
    original.unlink()
    with pytest.raises(ValueError, match="Missing"):
        restore_runtime(cfg.runtime_root, target)
    assert not target.exists()
    original.write_bytes(data.replace(b"42", b"43"))
    with pytest.raises(ValueError, match="differs"):
        restore_runtime(cfg.runtime_root, target)
    assert not target.exists()
    original.write_bytes(data)
    restore_runtime(cfg.runtime_root, target)
    assert (target / relative).read_bytes() == data


def test_reset_retains_accounts_and_backs_up_parent_and_child_revisions(clients, tmp_path):
    client, _, config = clients
    args = (client.app.state.relationships.research, "user_a", create(client)["id"], "main.py")
    original = code_workspace.save_file(*args, text="value = 1\n")
    code_workspace.save_file(*args, base_revision=original["revision"], old_text="1", new_text="2")
    target = tmp_path.with_name(tmp_path.name + "-reset")
    restore_runtime(config.runtime_root, target)
    database = target / "state/accounts.sqlite3"
    url = f"sqlite+pysqlite:///{database.as_uri()}?mode=rw&uri=true"
    report = reset(ResourceConfig(runtime_root=target, database_url_override=url))
    assert report["accounts_retained"] == 2
    assert report["deleted"]["workspace_code_file_revisions"] == 2
    with closing(sqlite3.connect(database)) as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("SELECT count(*) FROM workspace_researches").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM users").fetchone() == (2,)
    with closing(sqlite3.connect(report["backup"])) as saved:
        assert saved.execute(
            "SELECT parent_revision FROM workspace_code_file_revisions WHERE generation=2"
        ).fetchone() == (original["revision"],)


def test_restore_does_not_read_the_preparation_from_the_source_machine(clients, tmp_path):
    client, _, config = clients
    rid = create(client)["id"]
    directory = config.runtime_root / "preparations/trial/context"
    directory.mkdir(parents=True)
    with client.app.state.database.session() as db:
        db.add(PreparationRow(
            id="trial", research_id=rid, owner_id="user_a", status="ready", generation=1,
            payload={}, binding={"catalog": str(directory)},
        ))
        db.commit()
    target = tmp_path.with_name(tmp_path.name + "-relocated")
    with pytest.raises(ValueError, match="external recovery directory"):
        restore_runtime(config.runtime_root, target)
    assert not target.exists()
