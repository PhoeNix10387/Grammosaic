"""Exercise public and local ZIP recovery without network requests or private data."""

import io
import json
import sqlite3
import zipfile
from uuid import uuid4

import pytest

from grammosaic.app.accounts.service import AuthService
from grammosaic.config import ResourceConfig
from grammosaic.errors import NotFoundError
from grammosaic.platform.database import Database
from grammosaic.research import files, privacy, projects
from grammosaic.research.workspace import ResearchService
from grammosaic.storage.workspace import ProjectRevisionRow, ResearchRecord, TaskRow
from scripts.ops.initialize_workspace import initialize
from scripts.ops.restore_workspace import restore_runtime, snapshot_runtime


def service(root):
    app = ResearchService.__new__(ResearchService)
    app.config = ResourceConfig(
        _env_file=None, runtime_root=root, database_url_override=None, web_provider="codex"
    )
    app.database = Database(app.config.database_url)
    return app


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "live"
    app = service(root)
    initialize(app.config)
    auth = AuthService(app.database, session_lifetime_hours=1)
    for owner in ("alice", "bob"):
        auth.register(owner, "synthetic")
    rid, tid = str(uuid4()), str(uuid4())
    with app.database.session() as db:
        db.add(
            ResearchRecord(
                id=rid,
                owner_id="alice",
                version=1,
                view_version=1,
                updated_at="now",
                view={},
                payload={"web_search_enabled": True},
            )
        )
        db.flush()
        db.add(
            TaskRow(
                id=tid,
                research_id=rid,
                kind="assistant",
                status="running",
                version=1,
                generation=1,
                payload={},
            )
        )
        db.commit()

    originals, archives = {}, {}
    imports = ((True, ("a.csv", "b.csv")), (True, ("a.csv",)), (False, ("a.csv", "b.csv")))
    for index, (public, names) in enumerate(imports):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            for name in names:
                archive.writestr(name, f"x,y\n{index},{name}")
            archive.writestr("ignored.bin", b"not a table")
        result = files.save_upload(
            app,
            "alice",
            rid,
            buf,
            "same.zip",
            "data",
            uuid4().hex,
            archive=True,
            public_urls=["https://example.org/same.zip"] * 2 if public else None,
            task_context={"task_id": tid, "generation": 1} if public else None,
        )
        assert len(result["files"]) == len(names)
        for item in result["files"]:
            originals[item["id"]] = f"x,y\n{index},{item['filename']}".encode()
        if public:
            archives[item["public_source"]["archive_file_id"]] = buf.getvalue()
        else:
            project = result["project"]
            local = {project["id"]: buf.getvalue()}
    with app.database.session() as db:
        row = db.get(ProjectRevisionRow, project["revision"])
        local[row.payload["members"]["ignored.bin"]["blob_id"]] = b"not a table"
        db.get(TaskRow, tid).status = "succeeded"
        db.commit()
    privacy.before_recovery(app.database, root)
    app.database.dispose()
    return root, rid, originals, archives, local


def test_restore_preserves_public_packages_and_all_members(store, tmp_path):
    root, rid, originals, archives, local = store
    snapshot, target = tmp_path / "backup", tmp_path / "restored"
    folder = root / "uploads" / rid / next(iter(archives))
    (folder / "prepare").write_text("unregistered")
    info = snapshot_runtime(root, snapshot)
    assert info["uploads"] == {
        "registered_files": 5, "public_archives": 2, "project_archives": 1, "project_files": 1
    }
    restore_runtime(snapshot, target, current=root)
    app = service(target)
    try:
        assert len(archives) == 2
        for base in (snapshot, target):
            assert {
                p.name for p in (base / "uploads" / rid).iterdir()
            } == originals.keys() | archives.keys() | local.keys()
            assert not (base / folder.relative_to(root) / "prepare").exists()
            for key, expected in local.items():
                assert (base / "uploads" / rid / key / "original").read_bytes() == expected
        for key, data in originals.items():
            assert files.verified_original(app, "alice", rid, key)[1] == data
        project_id, hidden = local
        revision = projects.tree(app, "alice", rid, project_id).project.revision
        assert projects.read_member(
            app, "alice", rid, project_id, revision, "ignored.bin"
        )[2] == local[hidden]
        with pytest.raises(NotFoundError):
            files.verified_original(app, "alice", rid, hidden, include_archive=True)
        for key, data in {**archives, project_id: local[project_id]}.items():
            assert files.verified_original(app, "alice", rid, key, include_archive=True)[1] == data
            with pytest.raises(NotFoundError):
                files.verified_original(app, "alice", rid, key)
            with pytest.raises(NotFoundError):
                files.verified_original(app, "bob", rid, key, include_archive=True)
    finally:
        app.database.dispose()


def test_receipt_identifies_a_public_zip_when_its_only_member_loses_source(store, tmp_path):
    root, *_ = store
    with sqlite3.connect(root / "state/accounts.sqlite3") as db:
        db.execute(
            "UPDATE workspace_researches SET payload="
            "json_remove(payload, '$.files[2].public_source')"
        )
    target = tmp_path / "backup"
    with pytest.raises(ValueError, match="public archive"):
        snapshot_runtime(root, target)
    assert not target.exists()


def test_receipt_cannot_restore_a_removed_archive_or_member(store, tmp_path):
    root, rid, originals, archives, local = store
    with sqlite3.connect(root / "state/accounts.sqlite3") as db:
        # Remove the entire second ZIP and one member of the first. Keep both receipts.
        db.execute(
            "UPDATE workspace_researches SET payload="
            "json_remove(payload, '$.files[2]', '$.files[1]')"
        )
    target = tmp_path / "backup"
    info = snapshot_runtime(root, target)
    assert info["uploads"] == {
        "registered_files": 3, "public_archives": 1, "project_archives": 1, "project_files": 1
    }
    first, _, _, local_a, local_b = originals
    assert {p.name for p in (target / "uploads" / rid).iterdir()} == {
        first, next(iter(archives)), local_a, local_b, *local,
    }


@pytest.mark.parametrize("damage", ["missing", "changed", "external"])
@pytest.mark.parametrize("restore", [False, True])
@pytest.mark.parametrize("kind", ["public", "project"])
def test_incomplete_packages_are_never_published(store, tmp_path, damage, restore, kind):
    root, rid, _, archives, local = store
    source, target = root, tmp_path / "target"
    if restore:
        source = tmp_path / "backup"
        snapshot_runtime(root, source)
    key = next(iter(archives if kind == "public" else local))
    path = source / "uploads" / rid / key / "original"
    if damage == "missing":
        path.unlink()
    elif damage == "changed":
        changed = tmp_path / "changed"
        changed.write_bytes(b"x" * path.stat().st_size)
        changed.replace(path)
    else:
        path.rename(tmp_path / "outside")
        path.symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError, match="recovery file|Recovery file"):
        if restore:
            restore_runtime(source, target, current=root)
        else:
            snapshot_runtime(source, target)
    assert not target.exists()


@pytest.mark.parametrize("damage", ["reference", "path", "material", "size", "digest", "head"])
def test_recovery_rechecks_manifest_paths_and_every_reference_to_shared_material(
    store, tmp_path, damage,
):
    root, rid, originals, _, _ = store
    with sqlite3.connect(root / "state/accounts.sqlite3") as db:
        raw, = db.execute(
            "SELECT payload FROM workspace_project_revisions WHERE research_id=?", (rid,)
        ).fetchone()
        payload = json.loads(raw)
        members = payload["members"]
        if damage == "reference":
            members["ignored.bin"]["blob_id"] = "../elsewhere"
        elif damage == "path":
            members["../elsewhere"] = members.pop("ignored.bin")
        elif damage == "material":
            # Even a verified material in this study must not substitute for another import.
            other = next(iter(originals))
            members["a.csv"].update(blob_id=other, file_id=other)
        elif damage == "size":
            members["a.csv"]["size"] += 1
        elif damage == "digest":
            members["a.csv"]["sha256"] = "0" * 64
        else:
            db.execute("DELETE FROM workspace_project_revisions")
        db.execute("UPDATE workspace_project_revisions SET payload=?", (json.dumps(payload),))
    target = tmp_path / "backup"
    with pytest.raises(ValueError, match="(?i)project|recovery"):
        snapshot_runtime(root, target)
    assert not target.exists()


@pytest.mark.parametrize("damage", ["hardlink", "redirected", "directory"])
def test_project_only_member_must_be_a_private_regular_file(store, tmp_path, damage):
    root, rid, _, _, local = store
    _, key = local
    folder = root / "uploads" / rid / key
    outside = tmp_path / "elsewhere"
    if damage == "hardlink":
        outside.hardlink_to(folder / "original")
    elif damage == "redirected":
        folder.rename(outside)
        folder.symlink_to(outside, target_is_directory=True)
    else:
        (folder / "original").unlink()
        (folder / "original").mkdir()
    target = tmp_path / "backup"
    with pytest.raises(ValueError, match="external recovery file"):
        snapshot_runtime(root, target)
    assert not target.exists()


@pytest.mark.parametrize("additional_file", [False, True])
def test_copy_cannot_reuse_other_project_storage_or_admit_adjacent_files(
    store, tmp_path, additional_file,
):
    root, rid, _, _, _ = store
    with sqlite3.connect(root / "state/accounts.sqlite3") as db:
        study = json.loads(db.execute("SELECT payload FROM workspace_researches").fetchone()[0])
        row = db.execute("SELECT payload FROM workspace_project_revisions").fetchone()
        original = json.loads(row[0])["members"]
        members = {"ignored.bin": original["ignored.bin"]}
        if additional_file:
            members["a.csv"] = original["a.csv"]
        project = dict(
            study["projects"][0], id=uuid4().hex, revision=uuid4().hex,
            archive_id=None, sha256=None, size=None, file_count=len(members),
        )
        study["projects"].append(project)
        db.execute("UPDATE workspace_researches SET payload=?", (json.dumps(study),))
        db.execute(
            "INSERT INTO workspace_project_revisions "
            "(id, research_id, project_id, generation, created_at, action, payload) "
            "VALUES (?, ?, ?, 1, 'now', 'copy', ?)",
            (project["revision"], rid, project["id"], json.dumps({"members": members})),
        )
    target = tmp_path / "backup"
    reason = "only its selected file" if additional_file else "cross-project"
    with pytest.raises(ValueError, match=reason):
        snapshot_runtime(root, target)
    assert not target.exists()


@pytest.mark.parametrize(
    "field,value",
    [
        ("public_source.size", 0),
        ("public_source", None),
        ("public_source.archive_file_id", None),
        ("archive.sha256", "0" * 64),
        ("archive.id", "other"),
    ],
)
def test_inconsistent_member_records_block_snapshot(store, tmp_path, field, value):
    root, *_ = store
    with sqlite3.connect(root / "state/accounts.sqlite3") as db:
        db.execute(
            "UPDATE workspace_researches SET payload=json_set(payload,?,?)",
            (f"$.files[1].{field}", value),
        )
    target = tmp_path / "backup"
    with pytest.raises(ValueError, match="archive"):
        snapshot_runtime(root, target)
    assert not target.exists()


@pytest.mark.parametrize("record", ["archive", "member"])
def test_even_consistent_sizes_must_match_the_original(store, tmp_path, record):
    root, *_ = store
    field = "public_source.size" if record == "archive" else "size"
    with sqlite3.connect(root / "state/accounts.sqlite3") as db:
        db.execute(
            "UPDATE workspace_researches SET payload=json_set(payload, ?, 123, ?, 123)",
            (f"$.files[0].{field}", f"$.files[1].{field}"),
        )
    target = tmp_path / "backup"
    reason = "archive size" if record == "archive" else "registered size"
    with pytest.raises(ValueError, match=reason):
        snapshot_runtime(root, target)
    assert not target.exists()
