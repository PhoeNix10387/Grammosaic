"""Exercise maintenance against disposable stores without starting the service."""

import asyncio
import shutil
import sqlite3
import threading
from contextlib import closing
from uuid import uuid4

import pytest

from grammosaic.app.accounts.service import AuthService
from grammosaic.assistant.tasks.execution import ResearchModelSlots
from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.config import ResourceConfig
from grammosaic.data.variables.catalog import FoundationCatalog
from grammosaic.platform.database import Database
from grammosaic.research import code, code_workspace
from grammosaic.research.workbench.state import CreateResearch
from grammosaic.research.workspace import ResearchService
from scripts.ops import inspect_state
from scripts.ops.initialize_workspace import initialize
from scripts.ops.reset_researches import reset
from scripts.ops.restore_workspace import restore_runtime, snapshot_runtime
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


@pytest.mark.parametrize("uri", [False, True])
def test_existing_file_is_backed_up_and_shared_by_readers(tmp_path, monkeypatch, uri):
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "root"
    root.mkdir()
    path = root / "语言 #1%20.db"
    with closing(sqlite3.connect(path)) as old:
        old.execute("CREATE TABLE original(value)")
    address = path.as_uri() + "?mode=rw&uri=true&timeout=2" if uri else f"{path}?timeout=2"
    config = ResourceConfig(
        runtime_root=root, database_url_override="sqlite+pysqlite:///" + address
    )
    initialize(config)
    [backup] = (root / "backups").glob("*.sqlite3")
    with closing(sqlite3.connect(backup)) as before:
        tables = before.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        assert tables == [("original",)]
    monkeypatch.setattr(inspect_state, "ResourceConfig", lambda: config)
    assert inspect_state.inspect()["counts"] == {"users": 0, "sessions": 0}
    db = Database(config.database_url)
    tasks = TaskStore(ResearchService(db, FoundationCatalog(config.research_data_root)), config)

    async def acquire():
        async with ResearchModelSlots(db).slot("study", threading.Event()):
            assert (root / ".research-model-locks").is_dir()

    try:
        AuthService(db, session_lifetime_hours=1).register("owner", "isolated-password")
        study = tasks.service.command(
            "owner", "create", CreateResearch(operation_id=str(uuid4()), template="blank")
        )["id"]
        tag, rows = tasks.poll("owner", study, None, None)
        assert tag and rows == []
        with db.engine.begin() as connection:
            connection.exec_driver_sql("INSERT INTO original VALUES (42)")
        assert tasks.poll("owner", study, None, tag) == (tag, None)
        with closing(sqlite3.connect(path)) as reader:
            assert reader.execute("SELECT value FROM original").fetchall() == [(42,)]
        asyncio.run(acquire())
    finally:
        db.dispose()
    assert not (tmp_path / "file:").exists()
    assert not (root / "语言 ").exists()


def test_empty_sqlite_cannot_become_a_restored_workspace(tmp_path):
    source, target = tmp_path / "source", tmp_path / "copy"
    (source / "state").mkdir(parents=True)
    (source / "state/accounts.sqlite3").touch()
    with pytest.raises(ValueError, match="workspace"):
        restore_runtime(source, target, current=source)
    assert not target.exists()


def test_restored_workspace_requires_registered_upload_bytes(clients, recovery_root):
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
    target = recovery_root / "copy"
    original.unlink()
    with pytest.raises(ValueError, match="Missing"):
        restore_runtime(cfg.runtime_root, target, current=cfg.runtime_root)
    assert not target.exists()
    original.write_bytes(data.replace(b"42", b"43"))
    with pytest.raises(ValueError, match="differs"):
        restore_runtime(cfg.runtime_root, target, current=cfg.runtime_root)
    assert not target.exists()
    original.write_bytes(data)
    restore_runtime(cfg.runtime_root, target, current=cfg.runtime_root)
    assert (target / relative).read_bytes() == data


def test_recover_all_project_versions_once_without_collecting_unreferenced_files(
    clients, recovery_root, monkeypatch,
):
    client, _, cfg = clients
    rid = create(client)["id"]
    body = packed(
        ("项目/main.R", b"x <- 1"), ("项目/data.csv", b"x\n1"), ("项目/done", b""), ("out/", b"")
    )
    imported = send(client, rid, body)
    imported.raise_for_status()
    first = imported.json()["project"]
    url = f"/api/researches/{rid}/projects/{first['id']}"

    def change(base, **fields):
        response = client.post(url, json=op(base_revision=base["revision"], **fields))
        response.raise_for_status()
        return response.json()

    edit = change(first, action="edit", path="项目/main.R", text="x <- 2")
    rename = change(edit, action="rename", path="项目", new_path="更名")
    change(rename, action="restore", restore_revision=first["revision"])
    root, saved, target = cfg.runtime_root, recovery_root / "saved", recovery_root / "restored"
    folder = root / "uploads" / rid
    originals = {d.name: (d / "original").read_bytes() for d in folder.iterdir()}
    assert len(originals) == 5
    assert originals[first["id"]] == body
    history = next(key for key, data in originals.items() if data == b"x <- 2")
    unused = folder / uuid4().hex
    unused.mkdir()
    (unused / "original").symlink_to(folder / history / "original")
    copies = []
    original_copy = shutil.copyfile

    def track(src, dest, *args, **kwargs):
        if src.name == "original":
            copies.append(src.parent.name)
        return original_copy(src, dest, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "copyfile", track)
        info = snapshot_runtime(root, saved)
    assert sorted(copies) == sorted(originals)
    assert info["uploads"] == {
        "registered_files": 1, "public_archives": 0, "project_archives": 1, "project_files": 3,
    }
    prior = saved / "uploads" / rid / history / "original"
    prior.unlink()
    with pytest.raises(ValueError, match="Missing"):
        restore_runtime(saved, target, current=root)
    assert not target.exists()
    prior.write_bytes(b"x <- 3")
    with pytest.raises(ValueError, match="differs"):
        restore_runtime(saved, target, current=root)
    assert not target.exists()
    prior.write_bytes(originals[history])
    restore_runtime(saved, target, current=root)
    files = target / "uploads" / rid
    assert {d.name: (d / "original").read_bytes() for d in files.iterdir()} == originals
    assert not any((d / "original").stat().st_mode & 0o222 for d in files.iterdir())


def test_reset_retains_accounts_and_backs_up_parent_and_child_revisions(clients, recovery_root):
    client, _, config = clients
    args = (client.app.state.research, "user_a", create(client)["id"], "main.py")
    original = code_workspace.save_file(*args, text="value = 1\n")
    code_workspace.save_file(*args, base_revision=original["revision"], old_text="1", new_text="2")
    target = recovery_root / "reset"
    restore_runtime(config.runtime_root, target, current=config.runtime_root)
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


@pytest.mark.parametrize("external", [False, True])
def test_recovery_verifies_output_on_the_target_and_refuses_external_links(
    clients, recovery_root, external
):
    client, _, config = clients
    rid = create(client)["id"]
    run = code.execute(
        client.app.state.research,
        "user_a",
        rid,
        code.CodeCommand(
            operation_id=uuid4().hex,
            language="python",
            title="Estimate",
            code="from pathlib import Path; Path('outputs/table.csv').write_text('n\\n54\\n')",
        ),
    )
    assert run.status == "succeeded", run
    relative = f"code-runs/{rid}/{run.id}/work/outputs/table.csv"
    data = config.runtime_root / relative
    original = data.read_bytes()
    target = recovery_root / "relocated"
    if external:
        outside = recovery_root / "external"
        data.rename(outside)
        data.symlink_to(outside)
    else:
        data.write_bytes(b"n\n62\n")
    with pytest.raises(ValueError, match="external" if external else "differs"):
        restore_runtime(config.runtime_root, target, current=config.runtime_root)
    assert not target.exists()
    data.unlink()
    data.write_bytes(original)
    restore_runtime(config.runtime_root, target, current=config.runtime_root)
    data.write_bytes(b"")
    assert (target / relative).read_bytes() == original
