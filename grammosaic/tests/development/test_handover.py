"""Real write lifetimes, release identity and shutdown of the single API worker."""

import asyncio
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse

from grammosaic.app.http import PublishedRequests, create_app
from grammosaic.config import ResourceConfig
from grammosaic.platform.handover import accepting_writes, mark_transition, pause_writes, publishing
from scripts.ops import service_processes
from scripts.ops.initialize_workspace import initialize_schema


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
