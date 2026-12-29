"""Deletion should survive retries and private writers that outlive their task."""

import asyncio
import io
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import select

from grammosaic.errors import NotFoundError
from grammosaic.platform.codex_cli import ContinuousCodexClient
from grammosaic.research import code, code_environment, directory, files, privacy
from grammosaic.storage.workspace import CodeRunRow, ReceiptRecord, ReportRow, ResearchDeletion
from scripts.ops.maintain_privacy import maintain
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def remove(client, rid, body=None):
    route = f"/api/researches/{rid}"
    if body is None:
        body = op(expected_version=client.get(route).json()["version"])
    return client.request("DELETE", route, json=body)


def test_old_create_cannot_recreate_a_deleted_question_or_restart_assistant(clients, monkeypatch):
    client, other, config = clients
    runtime = client.app.state.assistant
    submits = []
    monkeypatch.setattr(runtime, "submit", lambda *args: submits.append(args))
    request = op(question="one-private-question", start_discussion=True)
    study = client.post("/api/researches", json=request).raise_for_status().json()
    rid = study["id"]
    waiting = remove(client, rid)
    assert waiting.status_code == 409
    assert waiting.json()["code"] == "research_busy"
    task = submits[0][-1]
    assert runtime.store.write(task["id"], task["generation"], "result", {}, status="succeeded")
    body = op(expected_version=client.get(f"/api/researches/{rid}").json()["version"])
    assert remove(client, rid, body).status_code == 200
    privacy.before_recovery(runtime.store.database, config.runtime_root)
    assert remove(client, rid, body).json() == {"id": rid, "deleted": True}
    retry = client.post("/api/researches", json=request)
    assert retry.status_code == 410 and retry.json()["code"] == "research_deleted"
    assert len(submits) == 1
    assert client.get("/api/researches").json() == []
    with runtime.store.database.session() as session:
        receipts = session.scalars(select(ReceiptRecord.result)).all()
        assert "one-private-question" not in str(receipts)
    # Operation IDs are account-local. A new request for the same question is intentional.
    assert other.post("/api/researches", json=request).raise_for_status().json()["id"] != rid
    new = client.post("/api/researches", json=op(question=request["question"]))
    assert new.raise_for_status().json()["id"] != rid


def test_lost_creation_response_after_delete_cannot_recreate_files_study(clients):
    a, _, _ = clients
    start = op(title="private upload")
    rid = a.post("/api/researches", json=start).json()["id"]
    assert a.post("/api/researches", json=start).json()["id"] == rid
    remove(a, rid).raise_for_status()
    assert a.post("/api/researches", json=start).status_code == 410
    assert a.get("/api/researches").json() == []


def test_committed_delete_acknowledges_before_unlink_and_survives_lost_worker(clients, monkeypatch):
    client, _, cfg = clients
    rid = create(client)["id"]
    original = cfg.runtime_root / "uploads" / rid / "example"
    original.parent.mkdir(parents=True)
    original.write_text("local")
    jobs = []
    with monkeypatch.context() as patch:
        patch.setattr(BackgroundTasks, "add_task", lambda self, fn, *args: jobs.append((fn, args)))
        assert remove(client, rid).json() == {"id": rid, "deleted": True}
    assert len(jobs) == 1 and original.exists()
    assert client.get(f"/api/researches/{rid}").status_code == 404
    assert rid in privacy.read_decisions(privacy.journal_path(cfg.runtime_root))[1]
    assert maintain(cfg)["pending_cleanup"] == [{"research_id": rid, "areas": ["uploads"]}]
    # Simulate restart before this response's background work could even start.
    assert privacy.before_recovery(client.app.state.database, cfg.runtime_root) == 0
    assert not original.exists() and maintain(cfg)["completed"] == 1
    fn, args = jobs[0]
    fn(*args)  # A late duplicate must be harmless.
    assert maintain(cfg)["completed"] == 1


def test_listing_in_flight_does_not_restore_a_removed_question_in_memory(clients, monkeypatch):
    client, _, _ = clients
    rid = create(client)["id"]
    same_owner = create(client)["id"]
    service = client.app.state.research
    original = directory._read
    started, release = Event(), Event()

    def delayed(row):
        if row.id == rid:
            started.set()
            assert release.wait(10)
        return original(row)

    monkeypatch.setattr(directory, "_read", delayed)
    with ThreadPoolExecutor(1) as pool:
        response = pool.submit(service.list, "user_a")
        try:
            assert started.wait(10)
            remove(client, rid).raise_for_status()
        finally:
            release.set()
        assert [row["id"] for row in response.result(timeout=10)] == [same_owner]
    assert ("user_a", rid) not in service.directory._entries


def bundle():
    return packed(
        ("records/a.csv", b"word\nprivate\n"),
        ("notes/a.csv", b"word\nsecond\n"),
        ("notes/private-name.bin", b"skipped"),
    )


def test_old_report_archive_and_workbench_addresses_lose_access_together(clients):
    client, other, cfg = clients
    rid = create(client)["id"]
    root = f"/api/researches/{rid}"
    batch = send(client, rid, bundle()).raise_for_status().json()
    sibling = create(client)["id"]
    retained = send(client, sibling, bundle()).raise_for_status().json()
    with client.app.state.database.session() as session:
        session.add(
            ReportRow(
                id="edition",
                research_id=rid,
                payload={
                    "id": "edition",
                    "research_id": rid,
                    "publication": "published",
                    "title": "Saved report",
                    "created_at": "2026-12-18T00:00:00Z",
                    "final_review_limitations": [],
                    "html": "<p>Original statement</p>",
                },
            )
        )
        session.commit()
    report = root + "/reports/edition"
    assert "Original statement" in client.get(report).raise_for_status().json()["html"]
    links = [
        report,
        root + "/reports",
        root + "/files/archive/skipped?archive_id=" + batch["files"][0]["archive"]["id"],
        *(root + "/files/" + row["id"] + "/download" for row in batch["files"]),
    ]
    for link in links:
        assert client.get(link).status_code == 200
        assert other.get(link).status_code == 404
    poll = root + "/tasks?view=workbench"
    headers = {"If-None-Match": client.get(poll).headers["etag"]}
    assert client.get(poll, headers=headers).status_code == 304
    remove(client, rid).raise_for_status()
    missing = client.get(poll, headers=headers)
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"
    for link in links:
        assert client.get(link).status_code == 404
    assert not (cfg.runtime_root / "uploads" / rid).exists()
    for row in retained["files"]:
        link = f"/api/researches/{sibling}/files/{row['id']}/download"
        assert client.get(link).status_code == 200
    with client.app.state.database.session() as session:
        assert session.get(ReportRow, "edition") is None


def test_archive_finishing_after_deletion_cannot_rebuild_the_upload_tree(clients, monkeypatch):
    client, _, config = clients
    service = client.app.state.research
    rid = create(client)["id"]
    stage, release = Event(), Event()
    original = files._register_original

    def delayed(*args):
        stage.set()
        assert release.wait(10)
        return original(*args)

    monkeypatch.setattr(files, "_register_original", delayed)
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(
            files.save_upload,
            service,
            "user_a",
            rid,
            io.BytesIO(bundle()),
            "data.zip",
            "auto",
            op()["operation_id"],
            archive=True,
        )
        try:
            assert stage.wait(10)
            remove(client, rid).raise_for_status()
            assert client.get(f"/api/researches/{rid}").status_code == 404
            assert maintain(config, retry=True)["pending"] == 1
        finally:
            release.set()
        with pytest.raises(NotFoundError):
            result.result(timeout=10)
    assert not (config.runtime_root / "uploads" / rid).exists()
    assert maintain(config)["pending"] == 0


def test_stopped_calculation_finishing_after_deletion_cannot_publish(clients, monkeypatch):
    client, _, config = clients
    service = client.app.state.research
    rid = create(client)["id"]
    started, release = Event(), Event()

    def late_script(args, stdout, stderr, active, deadline, timing, stop):
        started.set()
        assert release.wait(10)
        return 0

    # Synchronize on execution, independently of cold interpreter/package scans.
    # Keep the actual manifest store, script, command, logs and lifecycle.
    monkeypatch.setattr(
        code_environment, "_manifest",
        lambda language, _: {"language": language, "version": "test", "methods": {}},
    )
    monkeypatch.setattr(code, "_invoke", late_script)
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(
            code.execute,
            service,
            "user_a",
            rid,
            code.CodeCommand(**op(language="python", title="echo", code="print(1)")),
        )
        try:
            assert started.wait(15)
            with service.database.session() as session:
                run = session.scalar(select(CodeRunRow.id).where(CodeRunRow.research_id == rid))
            assert remove(client, rid).status_code == 409
            code.stop(service, "user_a", rid, run)
            remove(client, rid).raise_for_status()
            assert maintain(config, retry=True)["pending"] == 1
        finally:
            release.set()
        with pytest.raises(NotFoundError):
            result.result(timeout=10)
    with service.database.session() as session:
        assert not session.get(ResearchDeletion, rid).pending
        assert session.get(CodeRunRow, run) is None
    assert not (config.runtime_root / "code-runs" / rid).exists()


def test_cli_can_finish_closing_without_leaving_history_or_deleting_login(clients, monkeypatch):
    client, _, cfg = clients
    runtime = client.app.state.assistant
    rid = create(client)["id"]
    cfg.codex_home.mkdir(parents=True, exist_ok=True)
    login = cfg.codex_home / "auth.json"
    login.write_text("isolated-login")
    home = cfg.codex_home / "researches" / rid
    scratch = cfg.runtime_root / "codex-surrogate" / rid
    context = SimpleNamespace(owner="user_a", research_id=rid)

    async def stop_and_close(cli, *_):
        assert cli.codex_home == home and (home / "auth.json").samefile(login)
        (home / "sessions").mkdir()
        (scratch / "request").write_text("private")
        remove(client, rid).raise_for_status()
        assert client.get(f"/api/researches/{rid}").status_code == 404
        assert maintain(cfg, retry=True)["pending_cleanup"] == [
            {"research_id": rid, "areas": ["assistant"]}
        ]
        (home / "sessions" / "late").write_text("late")
        (scratch / "late").write_text("late")

    monkeypatch.setattr(runtime, "client_factory", ContinuousCodexClient)
    monkeypatch.setattr(runtime, "_assist_with_client", stop_and_close)
    args = SimpleNamespace(web_provider="codex"), context, {}, None
    asyncio.run(runtime._assist(*args))
    with pytest.raises(NotFoundError):
        asyncio.run(runtime._assist(*args))
    assert not home.exists() and not scratch.exists()
    assert maintain(cfg)["completed"] == 1
    assert login.read_text() == "isolated-login"


def test_pdf_in_progress_finishes_but_queued_preparation_cannot_restart(clients, monkeypatch):
    client, _, cfg = clients
    rid = create(client)["id"]
    service = client.app.state.research
    worker = service.upload_preparation
    parent = cfg.runtime_root / "uploads" / rid
    directory = parent / "document"
    directory.mkdir(parents=True)
    (directory / "original").write_bytes(b"private")
    started, release = Event(), Event()
    attempted = []

    def prepare(path, kind):
        attempted.append(kind)
        if kind == "text":
            started.set()
            assert release.wait(10)
            (path / "passages.sqlite3").write_bytes(b"late result")

    monkeypatch.setattr(worker, "_prepare", prepare)
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(worker.run, directory, "text")
        try:
            assert started.wait(10)
            remove(client, rid).raise_for_status()
            assert maintain(cfg)["pending_cleanup"] == [{"research_id": rid, "areas": ["uploads"]}]
            worker.run(directory, "metadata")
        finally:
            release.set()
        job.result(timeout=10)
    assert attempted == ["text"]
    assert not parent.exists()
    assert maintain(cfg)["completed"] == 1
