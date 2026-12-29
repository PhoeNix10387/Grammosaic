"""Exercise the registered PDF, its local text and its independent metadata receipt."""

import io
import json
import sqlite3
from contextlib import closing
from threading import Event
from uuid import uuid4

import pymupdf
import pytest
from sqlalchemy import event

from grammosaic.app.accounts.service import AuthService
from grammosaic.config import ResourceConfig
from grammosaic.errors import ConflictError
from grammosaic.platform.database import Database
from grammosaic.research import files, privacy, upload_jobs, upload_text
from grammosaic.research.workspace import ResearchService
from grammosaic.storage.workspace import ArtifactRow, ResearchRecord, TaskRow
from scripts.ops.initialize_workspace import initialize
from scripts.ops.restore_workspace import restore_runtime, snapshot_runtime
from scripts.ops.workspace_maintenance import require_idle


def _service(root):
    cfg = ResourceConfig(runtime_root=root, database_url_override=None, web_provider="codex")
    return ResearchService(Database(cfg.database_url), None, config=cfg)


@pytest.fixture
def store(tmp_path):
    service = _service(tmp_path / "live")
    initialize(service.config)
    AuthService(service.database, session_lifetime_hours=1).register("alice", "synthetic")
    rid = str(uuid4())
    with service.database.session() as db:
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
        db.commit()
    privacy.before_recovery(service.database, service.config.runtime_root)
    try:
        yield service, rid
    finally:
        service.numerical_executor.shutdown()
        service.database.dispose()


def _upload(service, rid, *, blank=False):
    with pymupdf.open() as pdf:
        pdf.new_page()
        if not blank:
            page = pdf.new_page()
            page.insert_text((25, 30), "Two forms")
            page.insert_text((25, 180), "Distinct usages")
        data = pdf.tobytes()
    item = files.save_upload(
        service, "alice", rid, io.BytesIO(data), "private.pdf", "literature", uuid4().hex
    )
    return service.config.runtime_root / "uploads" / rid / item["id"]


def _prepare(directory, monkeypatch):
    with monkeypatch.context() as scoped:
        scoped.chdir(directory)
        upload_jobs.prepare("text")
    upload_jobs.save(
        directory,
        "metadata",
        {
            "status": "matched",
            "metadata_provider": "fixture",
            "fields": {"title": "Recorded"},
        },
    )


def _idle(service):
    require_idle(service.database.sqlite_path, service.config.runtime_root / "uploads")


@pytest.mark.parametrize("restart", [False, True])
def test_metadata_failure_receipt_does_not_repeat_registry_request(
    store, monkeypatch, caplog, restart
):
    from types import SimpleNamespace

    service, rid = store
    folder = _upload(service, rid)
    upload_jobs.save(folder, "text", {"status": "failed"})
    calls, deferred = [], []
    service.completion_retry = SimpleNamespace(defer=lambda *a: deferred.append(a))

    def interrupted(directory, kind, *, registry, readings):
        calls.append((kind, registry))
        raise OSError("private document")

    def unavailable(*args):
        raise OSError("private receipt")

    monkeypatch.setattr(upload_jobs, "_run_worker", interrupted)
    with closing(upload_jobs.UploadPreparation(service)) as jobs:
        with monkeypatch.context() as patch:
            patch.setattr(upload_jobs, "save", unavailable)
            jobs.schedule(folder)
            jobs.pools["metadata"].submit(lambda: None).result(5)
            assert len(deferred) == 1
            assert folder.name in caplog.text and "OSError" in caplog.text
            assert "private" not in caplog.text
            _, reconcile, *args = deferred[0]
            with pytest.raises(OSError):
                reconcile(*args)
            jobs.schedule(folder)
            jobs.pools["metadata"].submit(lambda: None).result(5)
            assert calls == [("metadata", True)]
        if not restart:
            reconcile(*args)
            assert not jobs.active
    with closing(upload_jobs.UploadPreparation(service)) as restarted:
        restarted.recover(service)
        restarted.pools["metadata"].submit(lambda: None).result(5)
    assert calls == [("metadata", True)]
    assert upload_jobs.load(folder, "metadata")["status"] == "failed"
    _idle(service)


def test_worker_teardown_error_preserves_committed_pdf_receipt(store, monkeypatch, caplog):
    from types import SimpleNamespace

    service, rid = store
    folder = _upload(service, rid)
    deferred = []
    service.completion_retry = SimpleNamespace(defer=lambda *a: deferred.append(a))

    def teardown_error(directory, kind):
        if kind == "text":
            raise RuntimeError("private excerpt")
        upload_jobs.save(directory, kind, {"status": "matched"})
        raise RuntimeError("private title")

    with closing(upload_jobs.UploadPreparation(service)) as jobs:
        monkeypatch.setattr(jobs, "_prepare", teardown_error)
        jobs.schedule(folder)
        for pool in jobs.pools.values():
            pool.submit(lambda: None).result(5)
        assert len(deferred) == 2
        assert "RuntimeError" in caplog.text and "private" not in caplog.text
        for _, reconcile, *args in deferred:
            reconcile(*args)
        assert not jobs.active
    assert upload_jobs.load(folder, "text")["status"] == "failed"
    assert upload_jobs.load(folder, "metadata") == {"status": "matched"}
    _idle(service)


def _read(service, directory, view="status", **kwargs):
    return files.prepared_file(
        service, "alice", directory.parent.name, directory.name, view, **kwargs
    )


def _save_reading(service, rid, value):
    tid = str(uuid4())
    with service.database.session() as db:
        db.add(
            TaskRow(
                id=tid,
                research_id=rid,
                kind="assistant",
                status="succeeded",
                version=1,
                generation=1,
                payload={},
            )
        )
        db.flush()
        db.add(
            ArtifactRow(
                task_id=tid,
                ref="reading",
                payload={"tool": "research.files", "status": "ok", "data": {"value": value}},
            )
        )
        db.commit()


def test_upload_commit_and_abandoned_markers_are_distinct(store, monkeypatch, caplog):
    service, rid = store
    root = service.config.runtime_root / "uploads" / rid
    scheduled, during = [], []
    with closing(upload_jobs.UploadPreparation(service)) as jobs:
        monkeypatch.setattr(jobs, "schedule", scheduled.append)

        def before_commit(session):
            markers = list(root.glob("*/prepare"))
            if not markers:
                return
            during.append(markers[0].parent)
            # A separate DB connection cannot see the revision yet.
            jobs.recover(service)
            assert scheduled == []
            with pytest.raises(SystemExit, match="document preparation"):
                _idle(service)

        event.listen(service.database.session_factory, "before_commit", before_commit)
        directory = _upload(service, rid)
        event.remove(service.database.session_factory, "before_commit", before_commit)
        assert during == [directory]
        assert "Unregistered PDF" not in caplog.text
        with pytest.raises(SystemExit, match="document preparation"):
            _idle(service)
        jobs.recover(service)
        assert scheduled == [directory]
        _prepare(directory, monkeypatch)

        # These can remain after a pre-commit interruption or a research reset.
        for study in (root, root.parent / str(uuid4())):
            orphan = study / uuid4().hex
            orphan.mkdir(parents=True)
            (orphan / "prepare").write_text("registry")
            (orphan / "original").write_bytes((directory / "original").read_bytes())
        jobs.recover(service)
        assert scheduled == [directory]
        _idle(service)
        assert "retained for review: 2" in caplog.text
        assert len(list(root.parent.glob("*/*/prepare"))) == 3


@pytest.mark.parametrize(
    "damage,after_snapshot",
    [
        ("missing", False),
        ("corrupt", True),
        ("no_text", True),
        ("DROP TABLE passage", False),
        ("UPDATE passage SET search_text=''", True),
        ("UPDATE passage SET text='Replaced',search_text='replaced' WHERE block=2", True),
    ],
)
def test_recovery_repairs_only_unreadable_local_text(
    store, tmp_path, monkeypatch, damage, after_snapshot
):
    service, rid = store
    root = service.config.runtime_root
    snapshot, target = tmp_path / "backup", tmp_path / "target"
    folder = _upload(service, rid, blank=damage == "no_text")
    _prepare(folder, monkeypatch)
    metadata = (folder / "metadata.json").read_bytes()
    original = (folder / "original").read_bytes()
    before = _read(service, folder, "contents")
    search = _read(service, folder, "search", query="Distinct")
    assert search["total"] == (0 if damage == "no_text" else 1)
    service.database.dispose()
    jobs = []
    worker = upload_jobs._run_worker

    def local_only(directory, kind, *, registry=False, readings=()):
        assert kind == "text" and not registry
        jobs.append(kind)
        worker(directory, kind, readings=readings)

    monkeypatch.setattr(upload_jobs, "_run_worker", local_only)
    if after_snapshot:
        snapshot_runtime(root, snapshot)
        assert not jobs
    damaged = (snapshot if after_snapshot else root) / folder.relative_to(root)
    index = damaged / "passages.sqlite3"
    if damage in {"missing", "no_text"}:
        index.unlink()
    elif damage == "corrupt":
        index.write_bytes(b"not a database")
    else:
        with closing(sqlite3.connect(index)) as db, db:
            db.execute(damage)
    assert upload_jobs.load(damaged, "text")["status"] == "pending"
    if not after_snapshot:
        snapshot_runtime(root, snapshot)
    restore_runtime(snapshot, target, current=root)
    recovered = _service(target)
    try:
        directory = target / folder.relative_to(root)
        assert jobs == ["text"]
        assert _read(recovered, directory, "contents") == before
        assert _read(recovered, directory, "search", query="Distinct") == search
        if search["total"]:
            [hit] = search["items"]
            passage = _read(recovered, directory, "passage", passage_id=hit["passage_id"])
            assert passage["passage"] == hit
        assert (directory / "metadata.json").read_bytes() == metadata
        assert (directory / "original").read_bytes() == original
        assert upload_jobs.load(damaged, "text")["status"] == "pending"
        _idle(recovered)
    finally:
        recovered.numerical_executor.shutdown()
        recovered.database.dispose()


@pytest.mark.parametrize("entry", ["startup", "read"])
def test_live_recovery_does_not_repeat_registry_lookup(store, monkeypatch, entry):
    service, rid = store
    folder = _upload(service, rid)
    _prepare(folder, monkeypatch)
    before = _read(service, folder, "passage", passage_id="p2-b2")
    assert (folder / "prepare").read_text() == "registry"
    (folder / "passages.sqlite3").unlink()
    if entry == "startup":
        (folder / "prepare").unlink()
    pending = _read(service, folder, "contents")
    assert pending["status"] == "queued" and pending["metadata"]["status"] == "matched"
    _idle(service)  # The previous service has not started the repair.
    with closing(upload_jobs.UploadPreparation(service)) as jobs:
        service.upload_preparation = jobs
        calls = []
        worker = upload_jobs._run_worker
        started, resume = Event(), Event()

        def local_only(directory, kind, *, registry=False, readings=()):
            calls.append((kind, registry))
            assert kind == "text" and not registry
            started.set()
            assert resume.wait(10)
            worker(directory, kind, readings=readings)

        monkeypatch.setattr(upload_jobs, "_run_worker", local_only)
        if entry == "startup":
            jobs.recover(service)
        else:
            _read(service, folder, "contents")
        try:
            assert started.wait(10)
            with pytest.raises(SystemExit, match="document preparation"):
                _idle(service)
        finally:
            resume.set()
        jobs.pools["text"].submit(lambda: None).result(timeout=30)
        jobs.recover(service)
        assert calls == [("text", False)]
        assert _read(service, folder, "passage", passage_id="p2-b2") == before
        _idle(service)


@pytest.mark.parametrize(
    "missing", [("anchors_sha256",), ("original_sha256",), ("anchors_sha256", "original_sha256")]
)
def test_incomplete_receipt_never_certifies_its_own_index(store, tmp_path, monkeypatch, missing):
    service, rid = store
    folder = _upload(service, rid)
    _prepare(folder, monkeypatch)
    original = _read(service, folder, "passage", passage_id="p2-b2")
    _save_reading(service, rid, original)
    metadata = (folder / "metadata.json").read_bytes()
    receipt = json.loads((folder / "text.json").read_bytes())
    for key in missing:
        receipt.pop(key)
    upload_jobs.save(folder, "text", receipt)
    assert _read(service, folder)["status"] == "queued"
    with closing(sqlite3.connect(folder / "passages.sqlite3")) as db, db:
        db.execute("UPDATE passage SET text='Other',search_text='other' WHERE block=2")
    pending = _read(service, folder, "passage", passage_id="p2-b2")
    assert pending["status"] == "queued" and "passage" not in pending
    _idle(service)
    calls = []
    worker = upload_jobs._run_worker

    def local_only(directory, kind, *, registry=False, readings=()):
        calls.append((kind, registry, len(readings)))
        assert kind == "text" and not registry
        worker(directory, kind, readings=readings)

    monkeypatch.setattr(upload_jobs, "_run_worker", local_only)
    if len(missing) == 2:
        root = service.config.runtime_root
        service.database.dispose()
        snapshot_runtime(root, tmp_path / "backup")
        restore_runtime(tmp_path / "backup", tmp_path / "target", current=root)
        folder = tmp_path / "target" / folder.relative_to(root)
    else:
        with closing(upload_jobs.UploadPreparation(service)) as jobs:
            jobs.recover(service)
            jobs.pools["text"].submit(lambda: None).result(timeout=30)
            jobs.recover(service)
    assert calls == [("text", False, 1)]
    assert upload_jobs.load(folder, "text")["status"] == "ready"
    assert upload_text.passage(folder / "passages.sqlite3", "p2-b2") == original["passage"]
    assert (folder / "metadata.json").read_bytes() == metadata


def test_recovery_never_rebinds_a_passage_to_different_wording(store, tmp_path, monkeypatch):
    service, rid = store
    folder = _upload(service, rid)
    _prepare(folder, monkeypatch)
    path = folder / "text.json"
    receipt = json.loads(path.read_bytes())
    index = folder / "passages.sqlite3"
    with closing(sqlite3.connect(index)) as db, db:
        db.execute("UPDATE passage SET text='Old',search_text='old' WHERE block=2")
    receipt["anchors_sha256"] = upload_text.checked_state(index)["anchors_sha256"]
    upload_jobs.save(folder, "text", receipt)
    index.unlink()
    service.database.dispose()
    target = tmp_path / "unverified"
    with pytest.raises(ValueError, match="passage anchors"):
        snapshot_runtime(service.config.runtime_root, target)
    assert not target.exists() and not index.exists()
    assert _read(service, folder, "passage", passage_id="p2-b2")["status"] == "queued"
    with closing(upload_jobs.UploadPreparation(service)) as jobs:
        jobs.recover(service)
        jobs.pools["text"].submit(lambda: None).result(timeout=30)
        failed = _read(service, folder, "passage", passage_id="p2-b2")
        assert failed["status"] == "failed" and "passage" not in failed
        assert failed["metadata"]["status"] == "matched"
        assert not index.exists()
        _idle(service)


def test_preparation_does_not_rebuild_from_changed_original(store, monkeypatch):
    service, rid = store
    folder = _upload(service, rid)
    _prepare(folder, monkeypatch)
    _read(service, folder, "contents")
    path = folder / "original"
    size = path.stat().st_size
    path.unlink()
    path.write_bytes(b"x" * size)
    with pytest.raises(ConflictError, match="无法确认来源"):
        _read(service, folder, "contents")
    (folder / "passages.sqlite3").unlink()
    with closing(upload_jobs.UploadPreparation(service)) as jobs:
        monkeypatch.setattr(jobs, "schedule", lambda directory: pytest.fail("unsafe rebuild"))
        jobs.recover(service)
        _idle(service)


@pytest.mark.parametrize("view", ["passage", "search", "unchanged", "missing_original_digest"])
def test_saved_receipts_protect_positions_even_when_text_receipt_is_lost(
    store, tmp_path, monkeypatch, view
):
    service, rid = store
    folder = _upload(service, rid)
    _prepare(folder, monkeypatch)
    if view in {"passage", "missing_original_digest"}:
        value = _read(service, folder, "passage", passage_id="p2-b2")
        value["passage"]["text"] = value["text"] = "Previously read"
    else:
        value = _read(service, folder, "search", query="Distinct")
        if view == "search":
            value["items"][0]["text"] = "Previously read"
    _save_reading(service, rid, value)
    service.database.dispose()
    if view == "missing_original_digest":
        receipt = json.loads((folder / "text.json").read_bytes())
        receipt.pop("original_sha256")
        upload_jobs.save(folder, "text", receipt)
    elif view == "passage":
        (folder / "text.json").write_bytes(b"invalid")
    else:
        (folder / "text.json").unlink()
        (folder / "metadata.json").unlink()
    if view != "missing_original_digest":
        (folder / "passages.sqlite3").unlink()
    target = tmp_path / "unverified"
    if view == "unchanged":
        snapshot_runtime(service.config.runtime_root, target)
        contents = upload_text.passage(
            target / folder.relative_to(service.config.runtime_root) / "passages.sqlite3", "p2-b2"
        )
        assert contents == value["items"][0]
        return
    with pytest.raises(ValueError, match="passage anchors"):
        snapshot_runtime(service.config.runtime_root, target)
    assert not target.exists()


def test_repeated_reads_reuse_only_the_checked_file_version(store, monkeypatch):
    service, rid = store
    folder = _upload(service, rid)
    _prepare(folder, monkeypatch)
    assert _read(service, folder)["status"] == "ready"
    with monkeypatch.context() as scoped:

        def no_scan(*args):
            pytest.fail("Rechecked the full PDF on a routine read")

        scoped.setattr(upload_text, "_anchors", no_scan)
        scoped.setattr(upload_jobs.hashlib, "file_digest", no_scan)
        for _ in range(2):
            assert _read(service, folder, "search", query="Distinct")["total"] == 1
        scoped.setattr(upload_jobs, "_original_digest", no_scan)
        _idle(service)
    index = folder / "passages.sqlite3"
    with closing(sqlite3.connect(index)) as db, db:
        db.execute("UPDATE passage SET text='Changed',search_text='changed' WHERE block=2")
    assert _read(service, folder, "search", query="Changed")["status"] == "queued"
