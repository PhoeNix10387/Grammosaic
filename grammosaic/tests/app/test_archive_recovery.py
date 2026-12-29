"""Exercise public ZIP recovery without network requests or public data."""

import io
import sqlite3
import zipfile
from uuid import uuid4

import pytest

from grammosaic.app.accounts.service import AuthService
from grammosaic.config import ResourceConfig
from grammosaic.errors import NotFoundError
from grammosaic.platform.database import Database
from grammosaic.research import files, privacy
from grammosaic.research.workspace import ResearchService
from grammosaic.storage.workspace import ResearchRecord, TaskRow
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
    with app.database.session() as db:
        db.get(TaskRow, tid).status = "succeeded"
        db.commit()
    privacy.before_recovery(app.database, root)
    app.database.dispose()
    return root, rid, originals, archives


def test_restore_preserves_public_packages_and_all_members(store, tmp_path):
    root, rid, originals, archives = store
    snapshot, target = tmp_path / "backup", tmp_path / "restored"
    folder = root / "uploads" / rid / next(iter(archives))
    (folder / "prepare").write_text("unregistered")
    info = snapshot_runtime(root, snapshot)
    assert info["uploads"] == {"registered_files": 5, "public_archives": 2}
    restore_runtime(snapshot, target, current=root)
    app = service(target)
    try:
        assert len(archives) == 2
        for base in (snapshot, target):
            assert {
                p.name for p in (base / "uploads" / rid).iterdir()
            } == originals.keys() | archives.keys()
            assert not (base / folder.relative_to(root) / "prepare").exists()
        for key, data in originals.items():
            assert files.verified_original(app, "alice", rid, key)[1] == data
        for key, data in archives.items():
            assert files.verified_original(app, "alice", rid, key, include_archive=True)[1] == data
            with pytest.raises(NotFoundError):
                files.verified_original(app, "alice", rid, key)
            with pytest.raises(NotFoundError):
                files.verified_original(app, "bob", rid, key, include_archive=True)
    finally:
        app.database.dispose()


def test_receipt_identifies_a_public_zip_when_its_only_member_loses_source(store, tmp_path):
    root, _, _, _ = store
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
    root, rid, originals, archives = store
    with sqlite3.connect(root / "state/accounts.sqlite3") as db:
        # Remove the entire second ZIP and one member of the first. Keep both receipts.
        db.execute(
            "UPDATE workspace_researches SET payload="
            "json_remove(payload, '$.files[2]', '$.files[1]')"
        )
    target = tmp_path / "backup"
    info = snapshot_runtime(root, target)
    assert info["uploads"] == {"registered_files": 3, "public_archives": 1}
    first, _, _, local_a, local_b = originals
    assert {p.name for p in (target / "uploads" / rid).iterdir()} == {
        first, next(iter(archives)), local_a, local_b,
    }


@pytest.mark.parametrize("damage", ["missing", "changed", "external"])
@pytest.mark.parametrize("restore", [False, True])
def test_incomplete_packages_are_never_published(store, tmp_path, damage, restore):
    root, rid, _, archives = store
    source, target = root, tmp_path / "target"
    if restore:
        source = tmp_path / "backup"
        snapshot_runtime(root, source)
    path = source / "uploads" / rid / next(iter(archives)) / "original"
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
    root, _, _, _ = store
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
    root, _, _, _ = store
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
