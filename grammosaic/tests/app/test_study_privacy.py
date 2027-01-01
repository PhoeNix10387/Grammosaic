"""Privacy lifecycle exercises with two real accounts and only synthetic data."""

import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from grammosaic.app.http import create_app
from grammosaic.assistant.tasks.surrogate_threads import ResearchThreadBinding
from grammosaic.platform.codex_cli import cli_environment
from grammosaic.research import code, code_workspace, privacy, private_files
from grammosaic.storage.workspace import (
    ArtifactRow,
    CodeRunRow,
    EventRow,
    ModelRequestRow,
    ModelResponseRow,
    ProjectRevisionRow,
    ReceiptRecord,
    ResearchDeletion,
    TaskRow,
    TaskThreadRow,
)
from scripts.ops.maintain_privacy import maintain
from scripts.ops.restore_workspace import restore, restore_runtime, snapshot_runtime
from scripts.ops.workspace_maintenance import backup_sqlite
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import ORIGIN, create, op
from tests.fixtures.workspace import clients as clients


def save_study(client, data):
    owner = client.get("/api/auth/me").json()["id"]
    study = create(client)["id"]
    service = client.app.state.research
    code_workspace.save_file(service, owner, study, "main.py", text="# " + data)
    response = client.post(
        f"/api/researches/{study}/files",
        params=op(filename="data.csv", purpose="data"),
        content=("word\n" + data + "\n").encode(),
        headers={"Content-Type": "application/octet-stream"},
    )
    response.raise_for_status()
    file_id = response.json()["id"]
    run = code.execute(
        service,
        owner,
        study,
        code.CodeCommand(
            operation_id=uuid4().hex,
            title="Echo",
            language="python",
            code=(
                "from pathlib import Path\n"
                "Path('outputs/echo.csv').write_bytes(Path('files/data.csv').read_bytes())"
            ),
            files=[{"kind": "upload", "name": "data.csv", "file_id": file_id}],
        ),
    )
    assert run.status == "succeeded", run.error
    return study, file_id, run


def deletion(client, study):
    current = client.get(f"/api/researches/{study}").json()
    return op(expected_version=current["version"])


def delete(client, study, body):
    return client.request("DELETE", f"/api/researches/{study}", json=body)


def snapshot(config, target):
    source = config.runtime_root
    (target / "state").mkdir(parents=True)
    backup_sqlite(source / "state/accounts.sqlite3", target / "state/accounts.sqlite3")
    for name in ("uploads", "code-runs", "privacy"):
        if (source / name).exists():
            shutil.copytree(source / name, target / name, symlinks=True)


def test_deleted_project_revisions_stay_deleted_but_selected_independent_copy_survives(
    clients, recovery_root,
):
    owner, other, cfg = clients
    source, retained = create(owner)["id"], create(owner)["id"]
    external = create(other)["id"]
    archive = packed(("code/main.py", b"before"), ("secret.csv", b"private\nvalue"))
    imported = send(owner, source, archive)
    imported.raise_for_status()
    project = imported.json()["project"]
    path = "code/main.py"
    source_url = f"/api/researches/{source}/projects/{project['id']}"
    edited = owner.post(source_url, json=op(
        base_revision=project["revision"], action="edit", path=path, text="selected revision"
    ))
    edited.raise_for_status()
    selected = dict(
        source_research_id=source, project_id=project["id"],
        revision=edited.json()["revision"], path=path,
    )
    forbidden = other.post(f"/api/researches/{external}/projects", json=op(**selected))
    assert forbidden.status_code == 404
    copied = owner.post(f"/api/researches/{retained}/projects", json=op(**selected))
    copied.raise_for_status()
    copied_url = f"/api/researches/{retained}/projects/{copied.json()['id']}"
    root, saved, target = cfg.runtime_root, recovery_root / "before", recovery_root / "after"
    snapshot_runtime(root, saved)
    assert delete(owner, source, deletion(owner, source)).is_success
    assert not (root / "uploads" / source).exists()
    assert owner.get(source_url).status_code == 404
    with owner.app.state.database.session() as db:
        assert db.get(ProjectRevisionRow, project["revision"]) is None
        assert db.get(ProjectRevisionRow, edited.json()["revision"]) is None
        assert db.get(ProjectRevisionRow, copied.json()["revision"]) is not None
    assert owner.get(copied_url + "/download", params={
        "revision": copied.json()["revision"], "path": "main.py"
    }).content == b"selected revision"
    # The destination is independent. An erased source must never be opened during recovery.
    shutil.rmtree(saved / "uploads" / source)
    restore_runtime(saved, target, current=root)
    assert not (target / "uploads" / source).exists()
    files = target / "uploads" / retained
    assert [(d / "original").read_bytes() for d in files.iterdir()] == [b"selected revision"]
    with closing(sqlite3.connect(target / "state/accounts.sqlite3")) as db:
        assert db.execute("SELECT research_id,id FROM workspace_project_revisions").fetchall() == [
            (retained, copied.json()["revision"])
        ]


def test_verified_snapshot_replays_only_retained_work_and_requires_a_new_login(
    clients, recovery_root,
):
    a, b, cfg = clients
    erased = create(a)["id"]
    kept, file_id, run = save_study(b, "verified")
    old_token = dict(b.cookies)
    root = cfg.runtime_root
    storage = recovery_root / "offline"
    target = recovery_root / "restored"
    (root / "uploads" / kept / file_id / "unregistered").write_text("temporary")
    info = snapshot_runtime(root, storage, foundation="release-1")
    assert info["foundation"] == "release-1"
    assert not (storage / "uploads" / kept / file_id / "unregistered").exists()
    assert not (storage / "cli-state").exists()
    assert b.get("/api/auth/me").status_code == 200
    assert delete(a, erased, deletion(a, erased)).status_code == 200
    with pytest.raises(ValueError, match="own current deletion decisions"):
        restore_runtime(storage, target, current=storage)
    with pytest.raises(ValueError, match="own current deletion decisions"):
        restore(storage / "state/accounts.sqlite3", target, current=privacy.journal_path(storage))
    prior = recovery_root / "also-offline"
    shutil.copytree(storage, prior)
    for archived in (prior, privacy.journal_path(prior)):
        with pytest.raises(ValueError, match="backup cannot certify"):
            restore_runtime(storage, target, current=archived)
    with pytest.raises(ValueError, match="Public sources"):
        restore_runtime(storage, target, current=root, foundation="release-2")
    assert not target.exists()
    script = storage / "code-runs" / kept / run.id / "script"
    program = script.read_bytes()
    script.write_bytes(b"changed program")
    with pytest.raises(ValueError, match="differs"):
        restore_runtime(storage, target, current=root)
    assert not target.exists()
    script.write_bytes(program)
    restore_runtime(storage, target, current=privacy.journal_path(root), foundation="release-1")
    assert set(privacy.read_decisions(privacy.journal_path(target))[1]) == {erased}
    recovered = create_app(cfg.model_copy(update={"runtime_root": target}))
    with TestClient(recovered, headers=ORIGIN) as client:
        client.cookies.update(old_token)
        assert client.get("/api/auth/me").status_code == 401
        client.cookies.clear()
        login = {"username": "user_b", "password": "password123"}
        assert client.post("/api/auth/login", json=login).is_success
        assert client.get(run.artifacts[0].url).content == b"word\nverified\n"
        result = code.execute(
            client.app.state.research, "user_b", kept,
            code.CodeCommand(**op(title="Repeat", language="python", repeat_run_id=run.id)),
        )
        assert result.status == "succeeded"
        assert client.get(result.artifacts[0].url).content == b"word\nverified\n"
    with closing(sqlite3.connect(storage / "state/accounts.sqlite3")) as db:
        db.execute("PRAGMA user_version=7")
    with pytest.raises(ValueError, match="Snapshot database differs"):
        restore_runtime(storage, target.with_name("changed"), current=root)


def test_snapshot_does_not_publish_a_copy_if_the_store_changes(clients, recovery_root, monkeypatch):
    from scripts.ops import restore_workspace

    a, _, cfg = clients
    create(a)
    dest = recovery_root / "invalidated"
    copy = restore_workspace._copy_assets

    def during_copy(*args):
        copy(*args)
        create(a)

    monkeypatch.setattr(restore_workspace, "_copy_assets", during_copy)
    with pytest.raises(ValueError, match="installation changed"):
        snapshot_runtime(cfg.runtime_root, dest)
    assert not dest.exists()


def test_standalone_restore_needs_no_running_api_or_preloaded_account_models(
    clients, tmp_path, recovery_root,
):
    client, other, cfg = clients
    privacy.before_recovery(client.app.state.database, tmp_path)
    study = create(client)["id"]
    kept = create(other)["id"]
    old = recovery_root / "old"
    target = recovery_root / "target"
    snapshot(cfg, old)
    assert delete(client, study, deletion(client, study)).status_code == 200
    subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.ops.restore_workspace",
            "--runtime",
            "--current",
            tmp_path,
            old,
            target,
        ],
        check=True,
        timeout=60,
    )
    with closing(sqlite3.connect(target / "state/accounts.sqlite3")) as restored:
        assert list(restored.execute("SELECT id FROM workspace_researches")) == [(kept,)]
        assert list(restored.execute("SELECT research_id FROM privacy_deletions")) == [(study,)]
        assert restored.execute("SELECT count(*) FROM users").fetchone() == (2,)
        assert not restored.execute("PRAGMA foreign_key_check").fetchall()


def test_delete_owned_copies_then_restore_pre_deletion_snapshot(
    clients, tmp_path, recovery_root, monkeypatch,
):
    a, b, cfg = clients
    root = cfg.runtime_root
    db = a.app.state.database
    erased, file_id, run = save_study(a, "erase-exclusive-marker")
    kept, other_file, other_run = save_study(b, "retain-independent-marker")
    sibling = create(a)["id"]
    private_root = root / "code-runs" / erased
    shared = root / "code-runs/environments" / (run.environment["runtime_sha256"] + ".json")
    assert shared.exists()
    orphan = private_root / "withdrawn-run"
    orphan.mkdir()
    (orphan / "unregistered").write_text("removed with the original study")
    prior = root / "uploads" / erased / file_id
    (prior / "passages.sqlite3").write_text("private PDF phrases")
    (prior / "registry-cache").mkdir()
    (prior / "registry-cache/result").write_text("private title")
    cli_login = cfg.codex_home / "auth.json"
    cli_login.parent.mkdir(parents=True)
    cli_login.write_text("service identity")
    retained_home = private_files.cli_home(cfg, sibling)
    (retained_home / "state.sqlite").write_text("unrelated thread")
    for role in private_files.CLI_SCOPES:
        local = cfg.model_copy(update={"cli_scope": role})
        home = private_files.cli_home(local, erased)
        assert home == private_files.cli_home(local, erased)
        assert cli_environment(home)["CODEX_HOME"] == str(home)
        assert (home / "auth.json").is_symlink()
        (home / "sessions").mkdir()
        (home / "sessions/thread").write_text("erase-exclusive-marker")
        (home / "logs.sqlite").write_text("private request")
    scratch = root / "codex-surrogate" / erased
    scratch.mkdir(parents=True)
    (scratch / "result").write_bytes(b"private")
    # A nested reference in an independent receipt does not transfer ownership.
    with db.session() as session:
        session.add(
            ReceiptRecord(
                owner_id="user_a",
                operation_id="independent",
                request_hash="other",
                result={"id": sibling, "references": [{"id": erased}]},
            )
        )
        session.commit()
    agent = a.app.state.assistant
    monkeypatch.setattr(agent, "submit", lambda *_: None)
    task = a.post(
        f"/api/researches/{erased}/tasks",
        json={
            **deletion(a, erased),
            "question": "erase-exclusive-marker",
        },
    ).json()
    key = task["id"], task["generation"]
    assert agent.store.write(*key, "progress", {}, status="running")
    binding = ResearchThreadBinding(db, "user_a", erased, *key, cwd=scratch)
    assert binding.claim() is None
    binding.save("local-private-thread", prompt_state={"topic": "erase-exclusive-marker"})
    with db.session() as session:
        event_id = session.scalars(select(EventRow.id).where(EventRow.task_id == key[0])).first()
        session.add_all(
            [
                ModelRequestRow(event_id=event_id, compressed=b"private prompt"),
                ModelResponseRow(event_id=event_id, compressed=b"private response"),
                ArtifactRow(task_id=key[0], ref="temporary", payload={"body": "private text"}),
            ]
        )
        session.commit()
    privacy.before_recovery(db, root)
    older = recovery_root / "snapshot"
    snapshot(cfg, older)
    assert delete(b, erased, deletion(a, erased)).status_code == 404
    assert delete(a, erased, deletion(a, erased)).status_code == 409
    assert privacy.read_decisions(privacy.journal_path(root))[1] == {}
    assert agent.store.write(*key, "result", {"text": "ok"}, status="succeeded")
    body = deletion(a, erased)
    assert delete(a, erased, body).json() == {"id": erased, "deleted": True}
    assert delete(a, erased, body).status_code == 200
    assert a.get(f"/api/researches/{erased}").status_code == 404
    assert a.get(f"/api/researches/{erased}/files/{file_id}/download").status_code == 404
    assert a.get(run.artifacts[0].url).status_code == 404
    assert a.get(f"/api/researches/{erased}/tasks").status_code == 404
    assert a.get(f"/api/researches/{sibling}").status_code == 200
    assert b.get(other_run.artifacts[0].url).content == b"word\nretain-independent-marker\n"
    assert not (root / "uploads" / erased).exists() and not private_root.exists()
    assert not scratch.exists() and shared.is_file()
    for role in private_files.CLI_SCOPES:
        assert not (root / "cli-state" / role / "researches" / erased).exists()
    assert cli_login.read_text() == "service identity"
    assert (retained_home / "state.sqlite").read_text() == "unrelated thread"
    with db.session() as session:
        assert not session.get(ResearchDeletion, erased).pending
        for model, identity in (
            (TaskRow, key[0]),
            (TaskThreadRow, key[0]),
            (CodeRunRow, run.id),
            (ModelRequestRow, event_id),
            (ModelResponseRow, event_id),
        ):
            assert session.get(model, identity) is None
        assert session.get(ReceiptRecord, ("user_a", "independent"))
        results = [r for r in session.scalars(select(ReceiptRecord.result)) if erased in str(r)]
        assert len(results) == 2 and {"id": erased, "deleted": True} in results
    journal = privacy.journal_path(root)
    assert set(privacy.read_decisions(journal)[1]) == {erased}
    assert b"exclusive" not in journal.read_bytes()
    # A stale, running task and even missing private bytes cannot prevent honoring deletion.
    (older / "uploads" / erased / file_id / "original").unlink()
    restored = recovery_root / "restored"
    restore_runtime(older, restored, current=root)
    assert not (restored / "code-runs" / erased).exists()
    assert not (restored / "uploads" / erased).exists()
    assert not (restored / "cli-state").exists()
    assert (restored / shared.relative_to(root)).is_file()
    assert b"erase-exclusive-marker" not in (restored / "state/accounts.sqlite3").read_bytes()
    inspected = tmp_path / "inspect.sqlite"
    restore(older / "state/accounts.sqlite3", inspected, current=journal)
    with closing(sqlite3.connect(inspected)) as restored_db:
        assert not restored_db.execute(
            "SELECT 1 FROM workspace_tasks WHERE id=?", (key[0],)
        ).fetchone()
        assert not restored_db.execute("PRAGMA foreign_key_check").fetchall()
        assert restored_db.execute(
            "SELECT count(*) FROM workspace_code_file_revisions"
        ).fetchone() == (1,)
    app = create_app(cfg.model_copy(update={"runtime_root": restored}))
    monkeypatch.setattr(app.state.assets, "warmup", lambda: None)
    with TestClient(app, headers=ORIGIN) as browser:
        for username in ("user_a", "user_b"):
            browser.post(
                "/api/auth/login", json={"username": username, "password": "password123"}
            ).raise_for_status()
            assert browser.get(f"/api/researches/{erased}").status_code == 404
        assert browser.get(f"/api/researches/{kept}/files/{other_file}/download").content == (
            b"word\nretain-independent-marker\n"
        )
        assert (
            browser.get(other_run.artifacts[0].url).content == b"word\nretain-independent-marker\n"
        )
        assert not app.state.assistant.active


@pytest.mark.parametrize("recover", ["retry", "maintenance", "startup", "online"])
def test_inaccessible_while_unlink_is_pending(clients, monkeypatch, recover):
    client, _, cfg = clients
    study = create(client)["id"]
    body = deletion(client, study)
    root = cfg.runtime_root
    target = root / "uploads" / study
    target.mkdir(parents=True)
    (target / "original").write_bytes(b"private")
    locked = root / "code-runs" / study
    locked.mkdir(parents=True)
    (locked / "output").write_bytes(b"private")
    home = private_files.cli_home(cfg, study)
    original_remove = private_files.remove_tree

    def fail_one(path):
        if path == locked:
            raise PermissionError()
        original_remove(path)

    with monkeypatch.context() as patch:
        patch.setattr(private_files, "remove_tree", fail_one)
        assert delete(client, study, body).status_code == 200
    assert client.get(f"/api/researches/{study}").status_code == 404
    assert locked.exists() and not target.exists() and not home.exists()
    report = maintain(cfg)
    assert report["revoked"] == report["pending"] == 1
    assert report["completed"] == 0
    assert report["pending_cleanup"] == [{"research_id": study, "areas": ["code-runs"]}]
    assert locked.exists()  # A status check must not start removal.
    if recover == "retry":
        assert delete(client, study, body).status_code == 200
    elif recover == "maintenance":
        assert maintain(cfg, retry=True)["pending"] == 0
    elif recover == "online":

        async def live():
            async with privacy.retry_during_service(client.app.state.database, root, interval=0.01):
                async with asyncio.timeout(5):
                    while locked.exists():
                        await asyncio.sleep(0.01)

        asyncio.run(live())
    else:
        app = create_app(cfg)
        monkeypatch.setattr(app.state.assets, "warmup", lambda: None)
        with TestClient(app):
            assert not locked.exists()
    report = maintain(cfg)
    assert not locked.exists() and report["pending"] == 0
    assert report["revoked"] == report["completed"] == 1
    assert not report["pending_cleanup"]


def test_rollback_and_restart_between_database_and_files(
    clients, monkeypatch, recovery_root, caplog,
):
    client, _, cfg = clients
    study = create(client)["id"]
    body = deletion(client, study)
    root = cfg.runtime_root
    db = client.app.state.database
    privacy.before_recovery(db, root)
    home = private_files.cli_home(cfg, study)
    older = recovery_root / "older"
    snapshot(cfg, older)
    with db.session() as session:
        from grammosaic.research.deletion import delete_research

        record = client.app.state.research.owned(session, "user_a", study)
        delete_research(session, "user_a", record, body)
        session.rollback()
    assert client.get(f"/api/researches/{study}").status_code == 200 and home.exists()
    assert not privacy.read_decisions(privacy.journal_path(root))[1]
    with monkeypatch.context() as patch:
        patch.setattr(
            privacy, "write_decisions", lambda *_: (_ for _ in ()).throw(OSError("disk full"))
        )
        assert delete(client, study, body).status_code == 200
    assert client.get(f"/api/researches/{study}").status_code == 404
    assert "OSError" in caplog.text and "disk full" not in caplog.text
    assert maintain(cfg)["pending_cleanup"] == [
        {"research_id": study, "areas": ["assistant", "journal"]}
    ]
    # A restore using current DB state is safe even before the independent mirror catches up.
    recovered = recovery_root / "recovered"
    restore_runtime(older, recovered, current=root)
    assert study in privacy.read_decisions(privacy.journal_path(recovered))[1]
    assert privacy.before_recovery(db, root) == 0
    assert not home.exists()
    assert study in privacy.read_decisions(privacy.journal_path(root))[1]
    # A database-only rollback in the same installation must replay before workers start.
    shutil.copyfile(privacy.journal_path(root), privacy.journal_path(older))
    app = create_app(cfg.model_copy(update={"runtime_root": older}))
    monkeypatch.setattr(app.state.assets, "warmup", lambda: None)
    with TestClient(app, headers=ORIGIN) as started:
        started.post(
            "/api/auth/login", json={"username": "user_a", "password": "password123"}
        ).raise_for_status()
        assert started.get(f"/api/researches/{study}").status_code == 404
        assert not app.state.assistant.active


def test_recovery_requires_matching_current_decisions(clients, tmp_path, recovery_root):
    client, _, cfg = clients
    root = cfg.runtime_root
    db = client.app.state.database
    privacy.before_recovery(db, root)
    path = privacy.journal_path(root)
    source = root / "state/accounts.sqlite3"
    target = recovery_root / "reject"
    other = tmp_path / "other.json"
    privacy.write_decisions(other, str(uuid4()), {})
    with pytest.raises(ValueError, match="current deletion"):
        restore(source, target)
    with pytest.raises(ValueError, match="different installation"):
        restore_runtime(root, target, current=other)
    domain, _ = privacy.read_decisions(path)
    privacy.write_decisions(other, domain, {"../shared": datetime.now(UTC).isoformat()})
    with pytest.raises(ValueError):
        restore_runtime(root, target, current=other)
    path.unlink()
    with pytest.raises(ValueError, match="Missing current"):
        privacy.before_recovery(db, root)
    with pytest.raises(FileNotFoundError):
        restore_runtime(root, target, current=root)
    assert not target.exists()


def test_symlinks_read_only_files_and_shared_login_are_never_followed(clients):
    client, _, cfg = clients
    root = cfg.runtime_root
    rid = create(client)["id"]
    external = root / "shared"
    external.mkdir()
    original = external / "shared-document"
    original.write_bytes(b"retained")
    original.chmod(0o444)
    local = root / "uploads" / rid / "frozen"
    local.mkdir(parents=True)
    (local / "original").hardlink_to(original)
    (local / "other").symlink_to(external)
    local.chmod(0o500)
    (root / "code-runs").mkdir()
    (root / "code-runs" / rid).symlink_to(external)
    redirected = root / "codex-surrogate"
    redirected.symlink_to(external)
    (external / rid).mkdir()
    assert delete(client, rid, deletion(client, rid)).status_code == 200
    assert maintain(cfg)["pending"] == 1
    assert not (root / "code-runs" / rid).is_symlink()
    assert not local.exists()
    assert original.read_bytes() == b"retained" and (external / rid).exists()
    assert original.stat().st_mode & 0o777 == 0o444
    redirected.unlink()
    assert maintain(cfg, retry=True)["pending"] == 0


def test_only_verified_expired_installation_backups_are_removed(clients):
    client, _, cfg = clients
    root = cfg.runtime_root
    privacy.before_recovery(client.app.state.database, root)
    database = root / "state/accounts.sqlite3"
    old = datetime.now(UTC) - timedelta(days=31)
    stamp = old.strftime("%Y%m%dT%H%M%S%f")
    paths = [
        root / "releases" / stamp / "accounts-before.sqlite3",
        root / "backups" / f"before-research-reset-{stamp}.sqlite3",
        root / "backups" / f"before-workspace-{stamp}.sqlite3",
    ]
    for path in paths:
        path.parent.mkdir(exist_ok=True, parents=True)
        backup_sqlite(database, path)
        os.utime(path, (old.timestamp(), old.timestamp()))
    manifest = paths[0].with_name("manifest.json")
    manifest.write_text(
        json.dumps(
            {
                "release": stamp,
                "files": {
                    paths[0].name: hashlib.sha256(paths[0].read_bytes()).hexdigest(),
                },
            }
        )
    )
    keep = paths[2].with_name("manual.sqlite3")
    shutil.copy2(paths[2], keep)
    paths[2].touch()
    # A manual copy, a new file with an old name, and a different installation are protected.
    foreign = paths[2].with_name(f"before-workspace-{stamp[:-1]}1.sqlite3")
    if foreign == paths[2]:
        foreign = paths[2].with_name(f"before-workspace-{stamp[:-1]}2.sqlite3")
    backup_sqlite(database, foreign)
    with closing(sqlite3.connect(foreign)) as other:
        other.execute("UPDATE privacy_domain SET id=?", (str(uuid4()),))
        other.commit()
    os.utime(foreign, (old.timestamp(), old.timestamp()))
    eligible = maintain(cfg)["eligible"]
    assert eligible == sorted(str(p.relative_to(root)) for p in paths[:2])
    assert all(p.exists() for p in paths)
    assert maintain(cfg, expire=True)["removed"] == eligible
    assert all(p.exists() for p in (database, manifest, keep, foreign, paths[2]))
    assert not any(p.exists() for p in paths[:2])
