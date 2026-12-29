"""Real write lifetimes, release identity and shutdown of the single API worker."""

import asyncio
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse

from grammosaic.app.http import PublishedRequests, create_app
from grammosaic.config import ResourceConfig
from grammosaic.platform.handover import accepting_writes, mark_transition, pause_writes, publishing
from scripts.ops import service_processes
from scripts.ops.initialize_workspace import initialize_schema
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import ORIGIN, create


def test_draining_does_not_abandon_a_started_request_or_admit_new_writes(tmp_path):
    started, finish, paused, release = (threading.Event() for _ in range(4))
    operations = []

    async def service(scope, receive, send):
        operations.append(scope["method"])
        await PlainTextResponse("ok")(scope, receive, send)
        if scope["method"] == "PATCH":
            # The response can be on the wire before the handler's last action.
            started.set()
            assert await asyncio.to_thread(finish.wait, 5)

    def publish():
        with pause_writes(tmp_path, timeout=4):
            paused.set()
            assert release.wait(5)

    client = TestClient(PublishedRequests(service, tmp_path))
    with ThreadPoolExecutor(2) as pool:
        active = pool.submit(client.patch, "/study")
        try:
            assert started.wait(5)
            with (
                pytest.raises(SystemExit, match="active HTTP write"),
                pause_writes(tmp_path, timeout=0),
            ):
                pytest.fail("The first operation was still running")
            change = pool.submit(publish)
            # Wait until the publisher has closed admission before ending the first request.
            for _ in range(200):
                if not accepting_writes(tmp_path):
                    break
                paused.wait(0.01)
            else:
                pytest.fail("Admission remained open")
            assert not paused.is_set()
            assert client.get("/study").text == "ok"
            assert client.delete("/study").status_code == 503
            finish.set()
            assert active.result().status_code == 200
            assert paused.wait(5)
            rejected = client.post("/study")
            assert rejected.status_code == 503
            assert rejected.json()["code"] == "service_updating"
            assert rejected.headers["retry-after"]
            assert rejected.headers["cache-control"] == "no-store"
            assert operations == ["PATCH", "GET"]
        finally:
            release.set()
            finish.set()
        change.result()
    assert client.put("/study").status_code == 200


def test_failed_publisher_releases_admission_and_blocks_competing_switches(tmp_path):
    with pytest.raises(KeyboardInterrupt), publishing(tmp_path), pause_writes(tmp_path, timeout=0):
        with pytest.raises(SystemExit, match="Another publication"), publishing(tmp_path):
            pytest.fail("Second publisher acquired the same installation")
        raise KeyboardInterrupt
    with publishing(tmp_path), pause_writes(tmp_path, timeout=0):
        pass


def test_unverified_switch_stays_readable_but_closed_across_worker_restarts(tmp_path):
    async def service(scope, receive, send):
        await PlainTextResponse("ok")(scope, receive, send)

    with publishing(tmp_path), pause_writes(tmp_path, timeout=0):
        mark_transition(tmp_path, pending=True)
    # All file descriptors have closed, as after a publisher crash.
    for _ in range(2):
        with closing(TestClient(PublishedRequests(service, tmp_path))) as client:
            assert client.get("/study").text == "ok"
            assert client.patch("/study").status_code == 503
    with publishing(tmp_path), pause_writes(tmp_path, timeout=0):
        with pytest.raises(SystemExit, match="interrupted release"):
            mark_transition(tmp_path, pending=True)
        mark_transition(tmp_path, pending=False)
        assert not accepting_writes(tmp_path)
    assert accepting_writes(tmp_path)


def test_pending_boot_keeps_unsent_task_and_pdf_until_verified(clients, monkeypatch):
    import pymupdf

    from grammosaic.assistant.tasks.store import StartTask
    from grammosaic.research import upload_jobs

    seed, _, config = clients
    root = config.runtime_root
    owner = seed.get("/api/auth/me").json()["id"]
    study = create(seed)
    rid = study["id"]
    runtime = seed.app.state.assistant
    task = runtime.store.command(owner, rid, "start", StartTask(
        operation_id=uuid4().hex, expected_version=study["version"], question="Read my table.",
    ))
    # Leave a real committed upload with neither preparation receipt.
    files = f"/api/researches/{create(seed)['id']}/files"
    with monkeypatch.context() as patch, pymupdf.open() as pdf:
        patch.setattr(seed.app.state.research.upload_preparation, "schedule", lambda path: None)
        pdf.new_page()
        result = seed.post(files, content=pdf.tobytes(), params={
            "filename": "paper.pdf", "purpose": "literature", "operation_id": uuid4().hex,
        })
        assert result.status_code == 200
    status = f"{files}/{result.json()['id']}/prepared"
    sent, prepared = [], []
    dispatched = threading.Event()

    def execute(user, research, row):
        sent.append((user, research, row["id"], row["generation"]))
        dispatched.set()

    def prepare(directory, kind, **kwargs):
        prepared.append((directory.name, kind))
        upload_jobs.save(directory, kind, {"status": "failed"})

    monkeypatch.setattr(upload_jobs, "_run_worker", prepare)
    with publishing(root), pause_writes(root, timeout=0):
        mark_transition(root, pending=True)
    for release in ("interrupted", "restarted"):
        app = create_app(config, release_id=release)
        monkeypatch.setattr(app.state.assets, "warmup", lambda: None)
        monkeypatch.setattr(app.state.assistant, "_execute", execute)
        with TestClient(app, base_url=ORIGIN["Origin"], headers=ORIGIN) as client:
            client.cookies.update(dict(seed.cookies))
            assert client.get("/openapi.json").headers["x-grammosaic-release"] == release
            assert client.get(status).json()["status"] == "queued"
            assert client.post("/api/auth/logout").status_code == 503
            assert runtime.store.get(owner, rid, task["id"])["generation"] == 1
            assert not sent and not prepared
            if release == "restarted":
                with publishing(root), pause_writes(root, timeout=1):
                    mark_transition(root, pending=False)
                    assert not dispatched.wait(0.25)
                    assert not prepared
                assert dispatched.wait(5)
                for pool in app.state.research.upload_preparation.pools.values():
                    pool.submit(lambda: None).result(5)
                with pause_writes(root, timeout=1):
                    assert client.post("/api/auth/logout").status_code == 503
                assert client.post("/api/auth/logout").status_code == 204
        assert app.state.assistant.closing
    assert sent == [(owner, rid, task["id"], 2)]
    assert sorted(prepared) == [(result.json()["id"], kind) for kind in ("metadata", "text")]


@pytest.mark.parametrize("deferred", [False, True])
def test_recovery_failure_never_admits_writes_or_leaks_workers(tmp_path, monkeypatch, deferred):
    config = ResourceConfig(runtime_root=tmp_path, database_url_override=None)
    initialize_schema(config.database_url)
    app = create_app(config, release_id="candidate")
    monkeypatch.setattr(app.state.assets, "warmup", lambda: None)
    attempted = threading.Event()

    def fail():
        attempted.set()
        raise RuntimeError("cannot reconcile saved work")

    monkeypatch.setattr(app.state.assistant.store, "recover", fail)
    if deferred:
        with publishing(tmp_path), pause_writes(tmp_path, timeout=0):
            mark_transition(tmp_path, pending=True)
    with (
        pytest.raises(RuntimeError, match="cannot reconcile saved work"),
        TestClient(app) as client,
    ):
        assert deferred
        with publishing(tmp_path), pause_writes(tmp_path, timeout=1):
            mark_transition(tmp_path, pending=False)
        assert attempted.wait(5)
        assert client.post("/api/auth/login").status_code == 503
        probe = client.get("/openapi.json")
        assert probe.status_code == 503 and "cannot reconcile" not in probe.text
    assert app.state.assistant.closing
    assert app.state.research.upload_preparation.closed
    assert app.state.research.numerical_executor.closed


def test_open_tab_can_use_its_login_but_not_a_revoked_origin_or_session(tmp_path):
    allowed = "https://typology.example"
    config = ResourceConfig(
        runtime_root=tmp_path, database_url_override=None, extra_browser_origins=(allowed,),
        registration_invite_code="local-test", environment="test",
    )
    initialize_schema(config.database_url)
    first = create_app(config, release_id="one")
    payload = dict(username="tester", password="testpass", invite_code="local-test")
    with TestClient(first, headers={"Origin": allowed}) as client:
        assert client.post("/api/auth/register", json=payload).status_code == 200
        original_cookie = dict(client.cookies)
        with pause_writes(tmp_path, timeout=0):
            assert client.get("/api/auth/me").status_code == 200
            assert client.post("/api/auth/logout").status_code == 503
    second = create_app(config.model_copy(update={"extra_browser_origins": ()}), release_id="two")
    with TestClient(second, base_url="http://127.0.0.1:32321") as client:
        client.cookies.update(original_cookie)
        assert client.get("/openapi.json").headers["x-grammosaic-release"] == "two"
        for origin in (allowed, "http://127.0.0.1:9019"):
            assert client.post("/api/auth/logout", headers={"Origin": origin}).status_code == 403
        assert client.get("/api/auth/me").status_code == 200
        local = {"Origin": "http://127.0.0.1:32321"}
        assert client.post("/api/auth/logout", headers=local).status_code == 204
    with TestClient(create_app(config, release_id="three")) as client:
        client.cookies.update(original_cookie)
        assert client.get("/api/auth/me").status_code == 401


def test_partial_startup_closes_workers_even_when_a_shutdown_step_fails(tmp_path, monkeypatch):
    config = ResourceConfig(runtime_root=tmp_path, database_url_override=None)
    initialize_schema(config.database_url)
    app = create_app(config, prewarm_retrieval=True, release_id="candidate")
    state = app.state
    closed = []

    def warmup_error():
        raise RuntimeError("retrieval warmup")

    def upload_error():
        closed.append("uploads")
        raise RuntimeError("upload shutdown")

    monkeypatch.setattr(state.assistant, "start_retrieval_warmup", warmup_error)
    monkeypatch.setattr(state.research.upload_preparation, "close", upload_error)
    dispose = state.database.dispose

    def final():
        dispose()
        closed.append("database")

    monkeypatch.setattr(state.database, "dispose", final)
    with pytest.raises(RuntimeError, match="upload shutdown") as raised, TestClient(app):
        pytest.fail("Broken startup must not accept user work")
    assert "retrieval warmup" in str(raised.value.__context__)
    assert state.assistant.closing
    assert closed == ["uploads", "database"]


@pytest.mark.parametrize("bad", ["old_api", "old_proxy", "old_home", None])
def test_probes_require_the_candidate_on_both_ports(tmp_path, monkeypatch, bad):
    home = tmp_path / "frontend/dist/index.html"
    home.parent.mkdir(parents=True)
    home.write_bytes(b"new-ui")
    seen = []

    def open_url(url, timeout):
        seen.append(url)
        response = SimpleNamespace(status=200, geturl=lambda: url, headers={})
        if url.endswith("/"):
            response.read = lambda: b"old-ui" if bad == "old_home" else home.read_bytes()
        else:
            stale = bad == ("old_api" if ":3832/" in url else "old_proxy")
            response.headers["X-Grammosaic-Release"] = "other" if stale else tmp_path.name
        return nullcontext(response)

    monkeypatch.setattr(
        service_processes.urllib.request, "build_opener", lambda *_: SimpleNamespace(open=open_url)
    )
    with pytest.raises(RuntimeError, match="healthy") if bad else nullcontext():
        service_processes.check_endpoints(tmp_path, 3831, 3832, timeout=0)
    if not bad:
        assert len(seen) == 3


@pytest.mark.parametrize("active", [(service_processes.NAME,), service_processes.APPS])
def test_rollback_requires_an_identified_api(tmp_path, monkeypatch, active):
    # The same API schema can be served by different software revisions.
    home = tmp_path / "frontend/dist/index.html"
    home.parent.mkdir(parents=True)
    home.write_bytes(b"former")
    headers = {}

    def open_url(url, timeout):
        return nullcontext(SimpleNamespace(
            status=200, geturl=lambda: url, headers=headers,
            read=lambda: home.read_bytes() if url.endswith("/") else b'{"paths":{"/test":{}}}',
        ))

    monkeypatch.setattr(
        service_processes.urllib.request, "build_opener", lambda *_: SimpleNamespace(open=open_url)
    )
    for version in (None, "unexpected", tmp_path.name):
        if version:
            headers["X-Grammosaic-Release"] = version
        if version == tmp_path.name:
            service_processes.check_endpoints(tmp_path, 3831, 3832, timeout=0, active=active)
        else:
            with pytest.raises(RuntimeError, match="healthy"):
                service_processes.check_endpoints(tmp_path, 3831, 3832, timeout=0, active=active)


def test_cli_proxy_probe_checks_the_first_hop_without_sending_credentials(monkeypatch):
    from scripts.ops.serve_workspace import check_proxy

    monkeypatch.delenv("GRAMMOSAIC_CODEX_PROXY_URL", raising=False)
    assert not check_proxy()
    with socket.socket() as proxy:
        proxy.bind(("127.0.0.1", 0))
        monkeypatch.setenv(
            "GRAMMOSAIC_CODEX_PROXY_URL", f"http://user:never-print@127.0.0.1:{proxy.getsockname()[1]}"
        )
        with pytest.raises(RuntimeError, match="first hop") as exc:
            check_proxy()
        assert "never-print" not in str(exc.value)
        proxy.listen()
        assert check_proxy()
        client, _ = proxy.accept()
        with client:
            assert client.recv(20) == b""


def test_secure_session_is_not_replayed_on_cleartext_requests(tmp_path):
    origin = "https://typology.example"
    config = ResourceConfig(
        runtime_root=tmp_path, database_url_override=None, extra_browser_origins=(origin,),
        registration_invite_code="for-this-test", environment="production",
    )
    initialize_schema(config.database_url)
    with TestClient(create_app(config, release_id="secure"), base_url=origin) as client:
        result = client.post(
            "/api/auth/register", headers={"Origin": origin},
            json=dict(username="tester", password="testpass", invite_code="for-this-test"),
        )
        assert result.status_code == 200
        cookie = result.headers["set-cookie"].lower()
        assert "secure" in cookie and "httponly" in cookie
        assert client.get("/api/auth/me").status_code == 200
        assert client.get("http://typology.example/api/auth/me").status_code == 401
