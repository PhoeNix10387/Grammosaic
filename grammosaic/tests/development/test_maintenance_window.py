"""Exercise offline operations, active WAL and expiry without starting PM2."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse

from grammosaic.app.http import PublishedRequests, create_app
from grammosaic.config import ResourceConfig
from grammosaic.platform.handover import pause_writes, publishing
from grammosaic.research.privacy import journal_path, read_decisions, write_decisions
from scripts.ops import inspect_state, maintain_privacy, restore_workspace
from scripts.ops.initialize_workspace import initialize, initialize_schema
from scripts.ops.maintain_privacy import maintain
from scripts.ops.reset_researches import reset
from scripts.ops.restore_workspace import restore, restore_runtime, snapshot_runtime
from scripts.ops.workspace_maintenance import backup_sqlite, maintenance, read_database


@pytest.fixture
def installation(tmp_path):
    root = tmp_path / "installation"
    cfg = ResourceConfig(runtime_root=root, database_url_override=None)
    initialize_schema(cfg.database_url, runtime_root=root)
    return cfg, root / "state/accounts.sqlite3"


def files(root):
    return {
        str(path.relative_to(root)): (path.stat().st_mtime_ns, path.read_bytes())
        for path in root.rglob("*") if path.is_file()
    }


def old_backup(cfg, database, *, published):
    then = datetime.now(UTC) - timedelta(days=31)
    stamp = then.strftime("%Y%m%dT%H%M%S%f")
    relative = (f"releases/{stamp}/accounts-before.sqlite3" if published else
                f"backups/before-research-reset-{stamp}.sqlite3")
    path = cfg.runtime_root / relative
    path.parent.mkdir(parents=True)
    backup_sqlite(database, path)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        # A self-contained WAL-format backup used to acquire empty sidecars on inspection.
        assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    os.utime(path, (then.timestamp(), then.timestamp()))
    if published:
        path.with_name("manifest.json").write_text(json.dumps({
            "release": stamp, "files": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()},
        }))
    return path


@pytest.mark.parametrize("published", [False, True])
def test_inspection_neither_writes_to_closed_store_nor_hides_expired_backup(
    installation, tmp_path, monkeypatch, published,
):
    cfg, db = installation
    root = cfg.runtime_root
    backup = old_backup(cfg, db, published=published)
    before = files(root)
    monkeypatch.setattr(inspect_state, "ResourceConfig", lambda: cfg)
    assert inspect_state.inspect()["counts"] == {"users": 0, "sessions": 0}
    eligible = [str(backup.relative_to(root))]
    assert maintain(cfg)["eligible"] == eligible
    assert files(root) == before
    archive = files(backup.parent)
    restore(backup, tmp_path / "inspection.db", current=root)
    assert files(backup.parent) == archive
    assert maintain(cfg)["eligible"] == eligible
    if published:
        manifest = backup.with_name("manifest.json")
        original = manifest.read_bytes()
        manifest.write_text("{}")
        assert maintain(cfg, expire=True)["removed"] == []
        assert backup.exists()
        manifest.write_bytes(original)
    assert maintain(cfg, expire=True)["removed"] == eligible
    assert not backup.exists()


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_expired_backup_with_sidecars_is_visible_and_never_unlinked(installation, suffix):
    cfg, db = installation
    path = old_backup(cfg, db, published=False)
    path.with_name(path.name + suffix).write_bytes(b"")
    before = files(path.parent)
    for expire in (False, True):
        report = maintain(cfg, expire=expire)
        assert report["removed" if expire else "eligible"] == []
        assert report["blocked_backups"] == [
            {"path": str(path.relative_to(cfg.runtime_root)), "sidecars": [suffix]}
        ]
    assert files(path.parent) == before


def test_active_wal_commits_are_included_in_inventory_and_new_backups(installation, tmp_path):
    cfg, path = installation
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute("INSERT INTO privacy_deletions VALUES (?, ?, 1)",
                   (str(uuid4()), datetime.now(UTC).isoformat()))
        db.commit()
        assert path.with_name(path.name + "-wal").stat().st_size > 0
        assert maintain(cfg)["pending"] == 1
        backup = tmp_path / "recovery.sqlite3"
        backup_sqlite(path, backup)
        with read_database(backup) as saved:
            assert saved.execute("SELECT pending FROM privacy_deletions").fetchall() == [(1,)]
        db.execute("UPDATE privacy_deletions SET pending=0")
        assert maintain(cfg)["pending"] == 1
        db.commit()
        assert maintain(cfg)["pending"] == 0


@pytest.mark.parametrize("suffix", ["-wal", "-shm"])
def test_partial_wal_is_never_silently_ignored_or_recreated(installation, suffix):
    cfg, path = installation
    path.with_name(path.name + suffix).write_bytes(b"unresolved")
    before = files(cfg.runtime_root)
    with pytest.raises(ValueError, match="Incomplete SQLite WAL"):
        maintain(cfg)
    assert files(cfg.runtime_root) == before


@pytest.mark.parametrize("missing", ["-wal", "-shm"])
def test_no_maintenance_entry_can_open_and_mask_an_incomplete_wal(
    installation, missing, tmp_path,
):
    cfg, path = installation
    # Commit a deletion without checkpointing it in the main file. Simulate
    # an incomplete copy after an abrupt process exit, never a live writer.
    subprocess.run(
        [sys.executable, "-c", """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA wal_autocheckpoint=0")
db.execute("INSERT INTO privacy_deletions VALUES (?, ?, 1)", sys.argv[2:])
db.commit()
os._exit(0)
""", str(path), str(uuid4()), datetime.now(UTC).isoformat()],
        check=True,
    )
    lost = path.with_name(path.name + missing)
    copy = lost.rename(tmp_path / "missing")
    snapshot = tmp_path / "snapshot"

    def sqlite_files():
        # Acquiring the maintenance barrier may create its own service lock.
        return {k: v for k, v in files(path.parent).items() if k.startswith(path.name)}

    before = sqlite_files()
    for operation in (
        lambda: snapshot_runtime(cfg.runtime_root, snapshot),
        lambda: reset(cfg),
        lambda: maintain(cfg, retry=True),
        lambda: initialize(cfg),
        lambda: initialize_schema(cfg.database_url, runtime_root=cfg.runtime_root),
        lambda: create_app(cfg),
    ):
        with pytest.raises(ValueError, match="Incomplete SQLite WAL"):
            operation()
        assert sqlite_files() == before
        assert not snapshot.exists()
    copy.rename(lost)
    assert maintain(cfg)["pending"] == 1


def test_retry_does_not_initialize_an_unknown_database(tmp_path):
    cfg = ResourceConfig(runtime_root=tmp_path, database_url_override=None)
    with pytest.raises(FileNotFoundError):
        maintain(cfg, retry=True)
    assert not list(tmp_path.iterdir())


def test_offline_operations_wait_for_worker_shutdown_and_actual_database(
    installation, tmp_path, monkeypatch,
):
    cfg, path = installation
    root = cfg.runtime_root
    app = create_app(cfg, release_id="fixture")
    monkeypatch.setattr(app.state.assets, "warmup", lambda: None)
    other = tmp_path / "other"
    other.mkdir()
    wrong = ResourceConfig(runtime_root=other, database_url_override=(
        f"sqlite+pysqlite:///{path.as_uri()}?mode=rw&uri=true"
    ))
    target = tmp_path / "copy"
    with TestClient(app):
        for operation in (
            lambda: reset(cfg), lambda: reset(wrong), lambda: initialize(cfg),
            lambda: snapshot_runtime(root, target), lambda: restore(path, target, current=root),
            lambda: restore_runtime(root, target, current=root),
        ):
            with pytest.raises(SystemExit, match="Stop the workspace API"):
                operation()
        assert not target.exists()
        assert maintain(cfg)["pending_total"] == 0
    with pytest.raises(ValueError, match="Missing current deletion journal"):
        reset(wrong)
    assert not (other / "backups").exists()
    snapshot_runtime(root, target)
    assert (target / "snapshot.json").is_file()


def test_operations_do_not_cross_publication_or_readmit_writes(installation, tmp_path):
    cfg, _ = installation
    root = cfg.runtime_root
    with publishing(root):
        for action in (lambda: maintain(cfg), lambda: reset(cfg),
                       lambda: snapshot_runtime(root, tmp_path / "snapshot")):
            with pytest.raises(SystemExit, match="publication"):
                action()
    with pause_writes(root, timeout=0), pytest.raises(SystemExit, match="admission"):
        reset(cfg)
    with (
        maintenance(root, offline=True),
        pytest.raises(RuntimeError, match="maintenance"),
        TestClient(create_app(cfg)),
    ):
        pytest.fail("Service started inside maintenance")


def test_backup_hashing_does_not_block_researchers(installation, monkeypatch):
    cfg, _ = installation
    client = TestClient(PublishedRequests(PlainTextResponse("accepted"), cfg.runtime_root))

    def inspect(*args, **kwargs):
        assert client.post("/study").status_code == 200
        return []

    monkeypatch.setattr(maintain_privacy, "expired_backups", inspect)
    for options in ({}, {"retry": True}, {"expire": True}):
        maintain(cfg, **options)
    client.close()


def test_changed_authority_during_file_copy_cannot_publish_a_stale_restore(
    installation, tmp_path, monkeypatch,
):
    cfg, _ = installation
    root, snapshot = cfg.runtime_root, tmp_path / "snapshot"
    snapshot_runtime(root, snapshot)
    independent = tmp_path / "current.json"
    domain, decisions = read_decisions(journal_path(snapshot))
    write_decisions(independent, domain, decisions)
    copy = restore_workspace._copy_assets

    def during_copy(*args):
        copy(*args)
        write_decisions(independent, domain, {str(uuid4()): datetime.now(UTC).isoformat()})

    monkeypatch.setattr(restore_workspace, "_copy_assets", during_copy)
    target = tmp_path / "recovered"
    with pytest.raises(ValueError, match="decisions changed"):
        restore_runtime(snapshot, target, current=independent)
    assert not target.exists()
