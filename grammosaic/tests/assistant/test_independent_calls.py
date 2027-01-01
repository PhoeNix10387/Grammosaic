"""A public reading and an already specified calculation can make progress independently."""

import asyncio
import json
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from grammosaic.assistant.tasks.store import StartTask, observe_journal
from grammosaic.assistant.tools.handlers import public_text
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.independent_calls import _group, independent_calls
from grammosaic.research import code
from grammosaic.research.workbench.state import EditResearch
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import start, tools
from tests.fixtures.assistant.native import tool_receipts
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, edit_payload, op, study_clients

URL = "https://example.org/source"


def test_only_the_reader_that_reissued_a_parent_reference_can_replace_it():
    from grammosaic.assistant.tools.types import IssuedObservation
    from grammosaic.assistant.workflows.independent_calls import _merge

    def snapshot():
        return SimpleNamespace(
            results={"previous": {}, "other": {}},
            loaded_evidence_refs={"previous", "other"}, progress=0, unavailable_tools={},
        )

    current, reader, sibling = snapshot(), snapshot(), snapshot()
    reader.loaded_evidence_refs.remove("previous")
    reader.results["previous"] = IssuedObservation(status="ok")
    _merge(current, reader, "variables.source")
    _merge(current, sibling, "variables.source")
    assert current.loaded_evidence_refs == {"other"}
    assert current.results["previous"] is reader.results["previous"]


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
                first = batch(("open", "tools", {"names": ["web.fetch", "code.execute"]}))
                first["request_scope"] = dict(
                    mode="research", target="Calculate the share", products=[], forbid=[],
                )
                return first, {}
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
        fixture.close()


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


def test_only_frozen_inputs_may_overlap_an_independent_source_request():
    available = {"literature.read", "variables.read", "code.execute", "code.edit", "code.read"}
    agent = SimpleNamespace(
        ctx=SimpleNamespace(results={"result:seen": {}}),
        tools=SimpleNamespace(tools=available),
        requirements=SimpleNamespace(allowed_tools=None),
        call_arguments=lambda step: step.arguments,
    )

    def step(name, /, **args):
        return SimpleNamespace(step=SimpleNamespace(kind="tool", name=name, arguments=args)), name

    source = step("literature.read", source_ref="result:seen#/data/value")
    run = step("code.execute", files=[{"kind": "upload", "file_id": "original"}])
    assert len(_group(agent, [source, run], 0, 2)) == 2
    assert len(_group(agent, [run, source], 0, 2)) == 2
    for first in [
        step("literature.read", source_ref="result:unseen"),
        step("code.read", run_id="diagnose"),
        step("code.edit", name="fit.py"),
        step("code.execute", repeat_run_id="already-submitted"),
    ]:
        assert not _group(agent, [first, run, source], 0, 3)
    for fields in [
        {"workspace_entry": "live.py"}, {"assessment": {"target":"unknown"}},
        {"input_refs":[{"reference":"result:future#/data/value"}]},
        {"files":[{"kind":"sample"}]}, {"files":[{"kind":"observations"}]},
        {"files":[{"kind":"recovery_file"}]},
    ]:
        assert not _group(agent, [source, step("code.execute", **fields)], 0, 2)


@pytest.mark.parametrize("stop_run", [False, True])
def test_catalogues_have_own_connections_and_survive_failed_sibling_and_calculation(
    action_lab, monkeypatch, stop_run,
):
    row = start(action_lab)
    assert action_lab.runtime.store.write(
        row["id"], row["generation"], "progress", {}, status="running"
    )
    tool, ctx = tools(action_lab, row)
    ctx.native_origin = ("turn", "batch")
    agent = SimpleNamespace(
        ctx=ctx, tools=tool,
        requirements=SimpleNamespace(allowed_tools=None, background_delivery=False),
        emit=tool.emit,
        call_arguments=lambda step: tool.tools[step.name].input.model_validate(
            step.arguments, strict=True
        ).model_dump(mode="json"),
    )
    calls = [
        (SimpleNamespace(step=SimpleNamespace(kind="tool", name=name, arguments=args)), key)
        for key, name, args in [
            # Holdings read the thread's SQLite catalogue and remain reusable even
            # in an empty library. A title search can return an uncached no_matches.
            ("first", "literature.catalogue", {}),
            ("failure", "literature.catalogue", {"query": "unavailable"}),
            ("counts", "code.execute",
             {"language": "python", "title": "Count", "code": "print(440+457)"}),
        ]
    ]
    all_started = threading.Barrier(3, timeout=12)
    calculated = threading.Event()
    threads = set()
    original = tool.library()
    lookup = tool.tools["literature.catalogue"]
    execute = tool.tools["code.execute"]
    running, release = threading.Event(), threading.Event()
    jobs = []
    if stop_run:
        # Make the single scheduled job span both reads and publication of
        # the batch. Control the user stop independently of machine speed.
        scheduler = action_lab.service.numerical_executor
        submit = scheduler.submit_run

        def hold(*args):
            running.set()
            assert release.wait(30)
            return 0

        def watch(*args):
            job = submit(*args)
            jobs.append(job)
            return job

        monkeypatch.setattr(code, "_invoke", hold)
        monkeypatch.setattr(code, "FOREGROUND_WAIT_SECONDS", 0.01)
        monkeypatch.setattr(scheduler, "submit_run", watch)

    def read(reader, args):
        assert reader is not ctx and reader.results is not ctx.results
        assert reader.cancelled is ctx.cancelled and reader.native_origin == ctx.native_origin
        thread = threading.get_ident()
        reader_library = tool.library()
        assert reader_library is not original
        threads.add(thread)
        all_started.wait()
        if args.query == "unavailable":
            raise ToolFailure("not_found", "No source here")
        assert calculated.wait(16)
        return lookup.handler(reader, args)

    def count(local, args):
        assert local.code_operation_id
        all_started.wait()
        return execute.handler(local, args)

    save = tool.on_tool_completed

    def completed(context, name, *args, **kwargs):
        result = save(context, name, *args, **kwargs)
        if name == "code.execute":
            calculated.set()
        return result

    monkeypatch.setattr(tool, "on_tool_completed", completed)
    monkeypatch.setitem(tool.tools, lookup.name, replace(lookup, handler=read))
    monkeypatch.setitem(tool.tools, execute.name, replace(execute, handler=count))
    try:
        receipts = asyncio.run(independent_calls(agent, calls, 0, len(calls), lambda: None))
        assert len(threads) == 2 and threading.get_ident() not in threads, [
            item.error for _, item in receipts.values()
        ]
        assert tool.library() is original
        assert list(receipts) == ["first", "failure", "counts"]
        success, failure, result = [entry[1] for entry in receipts.values()]
        assert result.status == "ok", result.error
        assert success.status == "ok", success.error
        assert success.data["holdings"] is not None
        assert success.result_ref in ctx.results
        assert failure.error.code == "not_found"
        assert [item["arguments"] for item in ctx.trace] == [p[0] for p in receipts.values()]
        scope = action_lab.service, action_lab.owner, action_lab.research["id"]
        run, = code.list_runs(*scope)
        if stop_run:
            assert running.wait(10) and code.read_run(*scope, run.id).auto_background
            assert code.stop(*scope, run.id).status == "stopped"
            release.set()
            assert len(jobs) == 1 and jobs[0].result(10).status == "stopped"
            assert not code.read_run(*scope, run.id).artifacts
        else:
            assert code.read_run(*scope, run.id).stdout.strip() == "897"
        saved = action_lab.a.get(f"{action_lab.root}/tasks/{row['id']}/events").json()
        started = {
            e["data"]["invocation_id"]: e["data"] for e in saved if e["kind"] == "tool_started"
        }
        ended = [e["data"] for e in saved if e["kind"] == "tool_completed"]
        assert len(started) == len(ended) == 3
        assert all(e["callback_id"] == "batch" and e["model_call_id"] == "turn" for e in ended)
        assert [started[e["invocation_id"]]["arguments"]["query"] for e in ended
                if e.get("error")] == ["unavailable"]
        assert ended[-1]["result_ref"] == success.result_ref
        # A second read uses the original result. Do not re-enter the barrier.
        assert tool.call(ctx, lookup.name, receipts["first"][0]).result_ref == success.result_ref
    finally:
        release.set()
        tool.close()


def test_independent_pages_keep_request_order_scope_and_each_failure(
    action_lab, monkeypatch, caplog,
):
    lab = action_lab
    row = start(lab)
    assert lab.runtime.store.write(row["id"], 1, "progress", {}, status="running")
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
    with caplog.at_level("INFO"), observe_journal(row["id"], row["generation"]):
        receipts = asyncio.run(independent_calls(agent, calls, 0, len(calls), None))
    logs = [r.message for r in caplog.records if "Assistant journal" in r.message]
    # All three starts and all three receipts, including the failed sibling.
    assert len(logs) == 1 and f"task={row['id']} generation=1 writes=6 " in logs[0]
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
    assert lab.runtime.store.write(row["id"], 1, "progress", {}, status="running")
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
