"""A public reading and an already specified calculation can make progress independently."""

import asyncio
import json
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest

from grammosaic.app.research.contracts.research import EditResearch
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.handlers import public_text
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.independent_calls import _group, independent_calls
from grammosaic.research import code
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import start, tools
from tests.fixtures.assistant.native import tool_receipts
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, edit_payload, op, study_clients

URL = "https://example.org/source"


def batch(*calls):
    return {
        "output": [
            {"type": "function_call", "call_id": key, "name": name, "arguments": json.dumps(args)}
            for key, name, args in calls
        ]
    }


@pytest.mark.parametrize("page_first,unavailable", [(True, False), (True, True), (False, False)])
def test_web_and_calculation_finish_independently_and_return_in_request_order(
    tmp_path, monkeypatch, page_first, unavailable,
):
    fixture = study_clients(tmp_path, web_provider="codex")
    client, _, _ = next(fixture)
    state = client.app.state
    runtime = state.assistant
    owner = client.get("/api/auth/me").json()["id"]
    study = create(client)
    scope = owner, study["id"]
    started, release, calculated = threading.Event(), threading.Event(), threading.Event()
    requests, replies = [], []
    execute = code.execute

    def wait_for_page(url, **kwargs):
        requests.append(url)
        started.set()
        assert release.wait(20)
        if unavailable:
            raise ToolFailure("page_unavailable", "No text available")
        return url, "text/html", b"<p>Independent source text.</p>"

    def calculate(*args, **kwargs):
        assert started.wait(10)
        result = execute(*args, **kwargs)
        calculated.set()
        return result

    monkeypatch.setattr(public_text, "download", wait_for_page)
    monkeypatch.setattr(code, "execute", calculate)
    tasks = [
        ("page", "web__fetch", {"url": URL}),
        ("calc", "code__execute", {
            "language": "python", "title": "Share", "code": "print(round(488/1376*100,2))",
        }),
    ]
    if not page_first:
        tasks.reverse()

    class Client:
        calls = 0

        async def respond(self, **kw):
            self.calls += 1
            if self.calls == 1:
                return batch(("open", "tools", {"names": ["web.fetch", "code.execute"]})), {}
            if self.calls == 2:
                return batch(*tasks), {}
            assert self.calls == 3
            replies.extend(
                (r.get("tool"), r.get("status")) for r in tool_receipts(kw["input"])
                if r.get("tool") in {"web.fetch", "code.execute"}
            )
            return {"output": [{"type": "message", "role": "assistant", "content": [
                {"type": "output_text", "text": "488 of 1376 is 35.47%."}
            ]}]}, {}

        async def close(self):
            pass

    runtime.client_factory = Client
    try:
        row = runtime.store.command(*scope, "start", StartTask(**op(
            expected_version=study["version"], question="Calculate the share and read the source.",
        )))
        runtime.submit(*scope, row)
        task = runtime.active[row["id"], row["generation"]]
        assert calculated.wait(12)
        run, = code.list_runs(state.research, *scope)
        assert run.status == "succeeded"
        assert code.read_run(state.research, *scope, run.id).stdout.strip() == "35.47"
        assert not task.done()
        release.set()
        task.result(10)
        assert runtime.store.get(*scope, row["id"])["status"] == "succeeded"
        assert requests == [URL]
        assert len(code.list_runs(state.research, *scope)) == 1
        expected = [("web.fetch", "error" if unavailable else "ok"), ("code.execute", "ok")]
        assert replies == (expected if page_first else expected[::-1])
    finally:
        release.set()
        runtime.close()
        state.research.numerical_executor.shutdown()
        next(fixture, None)


def test_preflight_respects_dependencies_write_barriers_and_repeat_reads():
    agent = SimpleNamespace(
        ctx=SimpleNamespace(results={"result:known": {}}),
        tools=SimpleNamespace(tools={"code.execute", "web.fetch", "code.edit"}),
        requirements=SimpleNamespace(allowed_tools=None),
        call_arguments=lambda step: step.arguments,
    )

    def step(name, **kwargs):
        return SimpleNamespace(step=SimpleNamespace(kind="tool", name=name, arguments=kwargs)), name

    page = step("web.fetch", url=URL)
    new = step("code.execute", input_refs=[{"reference": "result:new#/values"}])
    ready = step("code.execute", input_refs=[{"reference": "result:known#/values"}])
    assert not _group(agent, [page, new], 0, 2)
    assert not _group(agent, [page, step("code.edit"), ready], 0, 3)
    assert not _group(agent, [page, page, ready], 0, 3)
    assert len(_group(agent, [page, ready], 0, 2)) == 2
    agent.requirements.allowed_tools = ["web.fetch"]
    assert not _group(agent, [page, ready], 0, 2)


def test_independent_pages_keep_request_order_scope_and_each_failure(action_lab, monkeypatch):
    lab = action_lab
    row = start(lab)
    tool, ctx = tools(lab, row)
    started = threading.Barrier(3)
    released = threading.Event()
    urls = [URL + ending for ending in ("/a", "/b", "/c")]
    requests = []

    def download(url, **kwargs):
        requests.append(url)
        started.wait(timeout=7)
        if url == urls[0]:
            assert released.wait(5)
            return url, "text/html", b"<p>Chapter</p>"
        if url == urls[1]:
            raise public_text.PageUnavailable("transfer_limit", "Too large")
        return url, "text/html", b'<section role="doc-abstract">Abstract text</section>'

    record = tool.on_tool_completed

    def completed(ctx, name, args, *args2, **kwargs):
        result = record(ctx, name, args, *args2, **kwargs)
        if args["url"] == urls[1]:
            released.set()
        return result

    monkeypatch.setattr(public_text, "download", download)
    monkeypatch.setattr(tool, "on_tool_completed", completed)
    agent = SimpleNamespace(
        ctx=ctx, tools=tool,
        requirements=SimpleNamespace(allowed_tools=None, background_delivery=False),
        call_arguments=lambda step: step.arguments,
    )
    calls = [
        (SimpleNamespace(step=SimpleNamespace(
            kind="tool", name="web.fetch", arguments={"url": url},
        )), f"call{i}") for i, url in enumerate(urls)
    ]
    receipts = asyncio.run(independent_calls(agent, calls, 0, len(calls), None))
    assert sorted(requests) == urls
    assert list(receipts) == ["call0", "call1", "call2"]
    assert [r["arguments"]["url"] for r in ctx.trace] == urls
    assert [r.status for _, r in receipts.values()] == ["ok", "error", "ok"]
    assert receipts["call2"][1].data["value"]["reading_scope"] == "abstract_only"
    assert set(ctx.results) == {receipts[key][1].result_ref for key in ("call0", "call2")}
    events = lab.a.get(f"{lab.root}/tasks/{row['id']}/events").json()
    by_attempt = {e["data"]["web_attempt"]: e["data"]["arguments"]["url"]
                  for e in events if e["kind"] == "tool_started"}
    assert len(by_attempt) == 3
    failed, = [e["data"] for e in events if e["data"].get("status") == "error"]
    assert by_attempt[failed["web_attempt"]] == urls[1]
    assert failed["web_failure"] == "transfer_limit"
    cached = tool.call(ctx, "web.fetch", {"url": urls[0]})
    assert cached.result_ref == receipts["call0"][1].result_ref
    assert len(requests) == 3


def test_current_web_permission_is_checked_before_transfer(action_lab, monkeypatch):
    lab = action_lab
    row = start(lab)
    tool, ctx = tools(lab, row)
    downloads = []

    def read(url, **kwargs):
        downloads.append(url)
        return url, "text/html", b"<p>Source text.</p>"

    monkeypatch.setattr(public_text, "download", read)
    original = tool.call(ctx, "web.fetch", {"url": URL})
    assert original.status == "ok"
    current = lab.service.get(lab.owner, lab.research["id"])
    lab.service.command(
        lab.owner, "edit", EditResearch(**edit_payload(current), web_search_enabled=False),
        current["id"],
    )
    cached = tool.call(ctx, "web.fetch", {"url": URL})
    assert cached.result_ref == original.result_ref
    result = tool.call(ctx, "web.fetch", {"url": URL, "refresh": True})
    assert result.error.code == "invalid_authorization"
    assert downloads == [URL]


def test_stop_closes_a_stalled_page_read(monkeypatch):
    started, closed, stop = threading.Event(), threading.Event(), threading.Event()

    async def send(client, request, **kwargs):
        started.set()
        try:
            await asyncio.sleep(30)
        finally:
            closed.set()

    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **kw: [(None,) * 4 + (("93.184.216.34", 443),)]
    )
    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(public_text.download, URL, cancelled=stop)
        try:
            assert started.wait(5)
        finally:
            stop.set()
        with pytest.raises(ToolFailure) as exc:
            future.result(3)
        assert exc.value.code == "cancelled" and closed.is_set()
