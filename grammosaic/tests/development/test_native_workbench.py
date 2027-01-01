"""Native operations share a task and one CLI receipt, including on interruption."""

import asyncio
import json
from collections import deque
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.execution import LoggedClient
from grammosaic.assistant.tasks.usage import codex_usage_delta
from grammosaic.assistant.workflows.conversation import ModelExchange
from grammosaic.assistant.workflows.native_turn import NativeTurn
from grammosaic.platform.codex_cli import TERMINAL_SCHEMA, ContinuousCodexClient
from grammosaic.platform.codex_session import CodexSession
from grammosaic.platform.codex_web import WebSearch
from grammosaic.platform.codex_workbench import WORKBENCH, valid_invocation, verify_registration
from grammosaic.platform.model_requests import ModelResponseError


def _params(**changes):
    return {
        "callId": "op",
        "turnId": "t",
        "threadId": "r",
        "tool": "workbench",
        "namespace": None,
        "supportedResultFormat": "structuredContent",
        "arguments": {"calls": [{"name": "research__files", "arguments": {}}]},
        **changes,
    }


def _callback(number=2, **changes):
    return {"id": number, "method": "item/tool/call", "params": _params(**changes)}


def _event(method, **changes):
    return {"method": method, "params": {"turnId": "t", "threadId": "r", **changes}}


def _done(status="completed"):
    return _event("turn/completed", turn={"id": "t", "status": status})


def _session(events):
    session = CodexSession()
    session.workbench = True
    session.thread = "r"
    session.reset_receipt("r")
    lines = iter(events)
    sent = []

    async def read():
        return json.dumps(next(lines)).encode()

    async def send(event):
        sent.append(event)

    session.process = SimpleNamespace(stdout=SimpleNamespace(readline=read))
    session._send = send
    return session, sent


@pytest.mark.parametrize(
    "action", ["callback", "declined", "unnamed", "search", "delayed_search", "none"],
)
@pytest.mark.parametrize("final", ["missing", "duplicate", "before_text", "after_text"])
def test_only_new_readings_cover_another_response_after_tool_feedback(action, final):
    async def invoke(*args):
        return {"results": [{"value": 1}], "updates": [], "tools": None}

    def reading(sent, hit, output):
        return _event("thread/tokenUsage/updated", tokenUsage={"total": {
            "inputTokens": sent, "cachedInputTokens": hit, "outputTokens": output,
        }})

    first, last = reading(100, 60, 3), reading(300, 180, 40)
    events = [first]
    native = action in {"callback", "declined", "unnamed"}
    if action == "callback":
        events.append(_callback())
    if action == "declined":
        events.append(_callback(arguments={"calls": []}))
    if action == "unnamed":
        events.append(_callback(callId=None))
    if action in {"search", "delayed_search"}:
        events.append(_event("item/completed", item={"type": "webSearch", "id": "lookup"}))
    if action == "delayed_search":
        first = reading(130, 66, 6)
        events.append(first)
    events.append(_event("item/started", item={"type": "agentMessage", "id": "answer"}))
    if final == "before_text":
        events.append(last)
    events.append(_event("item/completed", item={
        "type": "agentMessage", "id": "answer", "text": '{"text":"ok"}',
    }))
    if final in {"after_text", "duplicate"}:
        events.append(first if final == "duplicate" else last)
    if action == "search":
        events.append(_event("item/completed", item={"type": "webSearch", "id": "lookup"}))
    if native:
        # A second rejection of the same call and requests from unrelated
        # turns cannot invalidate an intervening final reading.
        events.extend([
            _callback(3, callId="different", threadId="foreign"),
            _callback(4, callId="other", turnId="earlier"),
            _callback(callId=None) if action == "unnamed" else _callback(5, arguments={}),
        ])
    session, _ = _session([*events, _done()])
    session.web = WebSearch(action in {"search", "delayed_search"})
    session.receipt.update(codex_usage_incomplete=True, codex_resumed=False)
    session.receipt.pop("codex_not_sent")
    result, _ = asyncio.run(session._completion(
        "t", deque(), 1, native=SimpleNamespace(invoke=invoke) if native else None,
    ))
    assert result == {"text": "ok"}
    assert session.receipt.get("codex_native_callbacks", 0) == int(action == "callback")
    advanced = final in {"before_text", "after_text"}
    gap = action != "none" and not advanced
    baseline = 130 if action == "delayed_search" else 100
    assert session.receipt["codex_thread_usage"]["input_tokens"] == (300 if advanced else baseline)
    assert bool(session.receipt.get("codex_usage_incomplete")) == gap
    threads = {}
    counted = codex_usage_delta(session.receipt, threads)
    assert (counted is None) == gap
    following = codex_usage_delta({
        "codex_thread_id": "r", "codex_resumed": True,
        "codex_thread_usage": {
            "input_tokens": 500, "cached_input_tokens": 300, "output_tokens": 70,
        },
    }, threads)
    assert following.spans_gap == gap
    assert following.tokens["input_tokens"] == (500 if gap else 200 if advanced else 400)


@pytest.mark.parametrize("outcome", ["missing", "duplicate", "after_start", "after_answer"])
def test_snapshot_buffered_before_start_ack_does_not_cover_another_response(outcome):
    def usage(sent, hit, output):
        return _event("thread/tokenUsage/updated", tokenUsage={"total": {
            "inputTokens": sent, "cachedInputTokens": hit, "outputTokens": output,
        }})

    async def invoke(*args):
        return {"results": [{"value": 1}], "updates": [], "tools": None}

    async def run():
        old, new = usage(100, 60, 3), usage(300, 180, 40)
        events = [
            _callback(), old, {"id": 1, "result": {"turn": {"id": "t"}}},
            _event("item/started", item={"type": "agentMessage", "id": "answer"}),
        ]
        if outcome == "after_start":
            events.append(new)
        events.append(_event("item/completed", item={
            "type": "agentMessage", "id": "answer", "text": '{"text":"ok"}',
        }))
        if outcome in {"duplicate", "after_answer"}:
            events.append(old if outcome == "duplicate" else new)
        session, sent = _session([*events, _done()])
        session.web = WebSearch(False)
        session.receipt.update(codex_usage_incomplete=True, codex_resumed=False)
        session.receipt.pop("codex_not_sent")
        early = deque()
        await session._rpc("turn/start", {}, early=early)
        assert list(early) == [_callback(), old] and len(sent) == 1
        body, _ = await session._completion("t", early, 1, native=SimpleNamespace(invoke=invoke))
        assert body == {"text": "ok"} and sent[1]["result"]["success"]
        return session.receipt

    receipt = asyncio.run(run())
    gap = outcome in {"missing", "duplicate"}
    assert receipt["codex_thread_usage"]["input_tokens"] == (100 if gap else 300)
    assert (codex_usage_delta(receipt, {}) is None) == gap


def test_revocation_during_native_tool_preserves_feedback_and_disables_the_next_turn(tmp_path):
    client = ContinuousCodexClient(codex_home=tmp_path, native_web=True)
    client.executable = "unused"
    client.bind_research_thread(SimpleNamespace(
        claim=lambda: "r", save=lambda *a, **kw: None, prompt_state={},
        tool_catalog={}, cwd=tmp_path,
    ))
    allowed = True
    client.web_allowed = lambda: allowed
    answer = _event("item/completed", item={
        "type": "agentMessage", "text": '{"text":"ok","calls":[]}',
    })
    session, sent = _session([_callback(), answer, _done(), answer, _done()])
    modes = []

    async def invoke(*args):
        nonlocal allowed
        allowed = False
        return {"results": [{"value": 11}], "updates": [], "tools": None}

    async def step(*args, native, web, **kwargs):
        modes.append(web.mode)
        session.reset_receipt("r")
        session.web = web
        body, _ = await session._completion("t", deque(), 1, native=native)
        return body, session.receipt

    client.session = SimpleNamespace(step=step)
    for _ in range(2):
        response, _ = asyncio.run(client.respond(
            owner_id="owner", input=[], tools=[], native=SimpleNamespace(invoke=invoke, tools=[]),
        ))
        assert response["status"] == "completed"
    assert modes == ["live", "disabled"]
    feedback = {"results": [{"value": 11}], "updates": [], "tools": None}
    assert sent == [{"id": 2, "result": {"success": True, "structuredContent": feedback}}]


def test_callbacks_require_the_current_turn_exact_registration_and_one_dispatch():
    async def run():
        calls = []

        async def invoke(params, receipt, sources):
            calls.append((params["callId"], receipt["codex_native_callbacks"]))
            return {"results": [{"object_ref": "E1#/data/rows"}], "updates": [], "tools": None}

        session, sent = _session(
            [
                _callback(1, threadId="foreign"),  # Callback IDs may coincide with outgoing RPCs.
                {"id": 1, "result": {"turn": {"id": "t"}}},
                _callback(2, turnId="old"),
                _callback(3, namespace="another"),
                _callback(4, tool="shell"),
                _callback(5, arguments={"calls": []}),
                _callback(6, arguments={"calls": [{"name": "x", "arguments": "{}"}]}),
                {**_callback(9), "params": ["unexpected"]},
                _callback(7),
                _callback(8),
                _event("item/completed", item={"type": "dynamicToolCall"}),
                _event("item/completed", item={"type": "agentMessage", "text": '{"text":"ok"}'}),
                _done(),
            ]
        )
        early = deque()
        await session._rpc("turn/start", {}, early=early)
        result, _ = await session._completion("t", early, 1, native=SimpleNamespace(invoke=invoke))
        assert result["text"] == "ok" and calls == [("op", 1)]
        assert [r["id"] for r in sent if r.get("result", {}).get("success")] == [7]
        assert len(sent) == 10
        assert (
            sent[-2]["result"]["structuredContent"]["results"][0]["object_ref"] == "E1#/data/rows"
        )

    asyncio.run(run())


def test_unknown_rpc_and_workbench_in_stepped_exchange_never_run():
    for event, enabled in [(_callback(), False), ({**_callback(), "method": "approval"}, True)]:
        session, sent = _session([event])
        session.workbench = enabled
        with pytest.raises(ModelResponseError):
            asyncio.run(session._read())
        assert not sent


def test_interrupt_rejects_queued_callback_and_drains_usage_without_delivering(monkeypatch):
    clock = 0
    monkeypatch.setattr("grammosaic.platform.codex_session.monotonic", lambda: clock)

    async def invoke(params, receipt, sources):
        nonlocal clock
        clock = 45
        assert params["callId"] == "op"

    usage = {"inputTokens": 900, "cachedInputTokens": 400, "outputTokens": 3}
    session, sent = _session(
        [
            _callback(),
            {"id": 1, "result": {}},
            _callback(3, callId="queued"),
            _event("item/agentMessage/delta", itemId="old", delta='{"text":"late"}'),
            _event("thread/compacted"),
            _event("thread/tokenUsage/updated", tokenUsage={"total": usage}),
            _event("thread/tokenUsage/updated", tokenUsage={"total": usage}),
            _event("item/completed", item={"type": "agentMessage", "text": "stale"}),
            _done("interrupted"),
        ]
    )
    notices = []
    body, reading = asyncio.run(
        session._completion(
            "t",
            deque(),
            1,
            native=SimpleNamespace(invoke=invoke),
            on_progress=notices.append,
        )
    )
    assert not notices
    assert body == {} and reading["input_tokens"] == 900
    assert session.receipt["codex_usage_updates"] == 1
    assert session.receipt["codex_interrupted"]
    assert sent[0]["method"] == "turn/interrupt"
    assert sent[1]["id"] == 3 and not sent[1]["result"]["success"]


@pytest.mark.parametrize(
    "final_usage", [True, False, None], ids=["increased", "missing", "breakdown-only"],
)
def test_stalled_structural_whitespace_retires_only_this_turn_and_drains_usage(
    monkeypatch, final_usage,
):
    from grammosaic.platform import codex_session

    clock = 0
    monkeypatch.setattr(codex_session, "monotonic", lambda: clock)
    earlier = {"inputTokens": 60, "cachedInputTokens": 24, "outputTokens": 3}
    latest = {**earlier, "outputTokens": 300}
    events = [
        (1, _event("thread/tokenUsage/updated", tokenUsage={"total": earlier})),
        (2, _event("item/agentMessage/delta", itemId="msg", delta='{"text":"private",')),
        (3, _event("item/agentMessage/delta", itemId="msg", delta=" " * 100_000)),
        (45, _event("item/agentMessage/delta", itemId="msg", delta="\n\t")),
        (48, _event("item/agentMessage/delta", turnId="old", itemId="msg", delta="word")),
        (64, _event("item/agentMessage/delta", itemId="msg", delta="\r ")),
        (65, {"id": 1, "result": {}}),
        (65, _callback(3, callId="late")),
        (65, _event("item/completed", item={"type": "agentMessage", "text": "late"})),
    ]
    if final_usage:
        events.append((65, _event("thread/tokenUsage/updated", tokenUsage={"total": latest})))
    elif final_usage is None:
        events.append((65, _event("thread/tokenUsage/updated", tokenUsage={
            "total": {**earlier, "reasoningOutputTokens": 1},
        })))
    events.append((66, _done("interrupted")))

    def schedule():
        nonlocal clock
        for at, msg in events:
            clock = at
            yield msg

    session, sent = _session(schedule())
    session.receipt["codex_usage_incomplete"] = True
    notices = []
    with pytest.raises(ModelResponseError) as exc:
        asyncio.run(session._completion(
            "t", deque(), 300, native=SimpleNamespace(), on_progress=notices.append,
        ))
    assert exc.value.code == "provider_stalled_output"
    assert sent[0] == {
        "id": 1, "method": "turn/interrupt", "params": {"threadId": "r", "turnId": "t"},
    }
    assert len(sent) == 2 and sent[1]["id"] == 3 and not sent[1]["result"]["success"]
    assert not notices
    assert session.receipt["codex_padding_characters"] == 100_004
    assert session.receipt["codex_padding_ms"] == 61_000
    assert bool(session.receipt.get("codex_usage_incomplete")) is not bool(final_usage)
    assert session.receipt["codex_thread_usage"]["output_tokens"] == (300 if final_usage else 3)
    assert "private" not in json.dumps(session.receipt)


def test_padding_detector_preserves_escapes_normal_indentation_and_independent_items():
    from grammosaic.platform.codex_session import _MessageProgress

    progress = _MessageProgress()
    assert progress.advance('{"text":"script\\', 0)
    assert progress.advance('"', 1)
    assert progress.advance(' ' * 100_000, 2)
    assert progress.advance(' ' * 100_000, 600)
    assert not progress.stalled(600)
    assert progress.advance('end\\\\', 601)
    assert progress.advance('"', 602)
    assert not progress.advance('\n  \t', 603)
    assert not progress.stalled(1900)
    assert progress.advance(' ' * 80_000 + ',"value":3}', 1901)
    assert not progress.stalled(1901)
    assert not progress.advance(' ' * 80_000, 2000)
    assert not progress.stalled(2001)


def test_only_advancing_object_deltas_report_writing_at_the_existing_interval(monkeypatch):
    from grammosaic.platform import codex_session

    clock = 0
    monkeypatch.setattr(codex_session, "monotonic", lambda: clock)
    comment = {"type": "agentMessage", "phase": "commentary", "id": "c"}
    answer = {"type": "agentMessage", "phase": "final_answer", "id": "a"}

    def delta(item, text):
        return _event("item/agentMessage/delta", itemId=item, delta=text)

    def events():
        nonlocal clock
        for at, event in [
            (30, _event("item/reasoning/textDelta", delta='{"private":"reasoning"}')),
            (31, _event("item/started", item=comment)),
            (60, delta("c", '{"private":"commentary"}')),
            (61, _event("item/completed", item=comment)),
            (90, delta("p", "private prose")),
            (91, _event("item/started", item=answer)),
            (120, delta("a", " \n\t")),
            (121, delta("a", '{"text":')),
            (122, delta("a", '"private')),
            (150, delta("a", " reply")),
            (151, delta("a", '"')),
            (181, delta("a", " \n ")),
            (182, delta("a", "}")),
            (212, _event("item/completed", item={**answer, "text": '{"text":"private reply"}'})),
            (213, _done()),
        ]:
            clock = at
            yield event

    session, sent = _session(events())
    notices = []
    body, _ = asyncio.run(session._completion(
        "t", deque(), 300, on_progress=lambda state: notices.append((clock, state)),
    ))
    assert body == {"text": "private reply"} and not sent
    assert notices == [
        (30, "responding"), (60, "responding"), (90, "responding"),
        (121, "writing"), (151, "writing"), (182, "writing"), (212, "responding"),
    ]
    assert "private" not in json.dumps([notices, session.receipt])


def test_compaction_reports_only_observed_boundaries_without_changing_receipts():
    first = {"type": "contextCompaction", "id": "a"}
    second = {"type": "contextCompaction", "id": "b"}
    session, sent = _session([
        _event("item/started", item=first, threadId="other"),
        _event("item/started", item=first, turnId="previous"),
        _event("item/completed", item=first),
        _event("thread/compacted"),
        _event("item/started", item=second),
        _event("item/started", item=second),
        _event("thread/compacted"),
        _event("item/completed", item=second),
        _event("item/completed", item={"type": "agentMessage", "text": '{"ok":true}'}),
        _done(),
    ])
    notices = []
    body, _ = asyncio.run(session._completion(
        "t", deque(), 300, on_progress=notices.append, native=SimpleNamespace(),
    ))
    assert body == {"ok": True} and not sent
    assert notices == ["compacted", "compacting", "compacted"]
    assert session.receipt["codex_context_compacted"]
    assert session.receipt["codex_compaction_epoch"] == 6


@pytest.mark.parametrize("oversized", [False, True])
def test_stall_during_health_probe_survives_late_ack_and_failed_drain(monkeypatch, oversized):
    from grammosaic.platform import codex_session

    async def run():
        session, sent = _session([])
        session.receipt["codex_usage_incomplete"] = True
        reader = asyncio.StreamReader(limit=4_000_000)
        session.process.stdout = reader
        times = iter([1, 60, 62, 63, 63, 63])
        clock = 0
        monkeypatch.setattr(codex_session, "monotonic", lambda: clock)
        read = reader.readline

        async def advance():
            nonlocal clock
            clock = next(times)
            return await read()

        reader.readline = advance
        for event in [
            _event("item/agentMessage/delta", itemId="m", delta=" " * 70_000),
            _event("item/agentMessage/delta", itemId="m", delta="\n"),
            _event("item/agentMessage/delta", itemId="m", delta="\t"),
            {"id": 1, "result": {"thread": {"id": "r", "status": {"type": "active"}}}},
            {"id": 2, "result": {}},
        ]:
            reader.feed_data(json.dumps(event).encode() + b"\n")
        if oversized:
            reader.feed_data(b" " * 4_000_001 + b"\n")
        reader.feed_eof()
        with pytest.raises(ModelResponseError) as exc:
            await session._completion("t", deque(), 300, on_progress=None)
        assert exc.value.code == "provider_stalled_output"
        assert session.receipt["codex_usage_incomplete"]
        assert [e["method"] for e in sent] == ["thread/read", "turn/interrupt"]
        assert not session._retired_checks

    asyncio.run(run())


def test_free_text_and_host_computation_do_not_consume_padding_time(monkeypatch):
    from grammosaic.platform import codex_session

    clock = 0
    monkeypatch.setattr(codex_session, "monotonic", lambda: clock)

    async def work(*args):
        nonlocal clock
        clock += 900
        return {"observations": []}

    def events():
        nonlocal clock
        progress = {"type": "agentMessage", "id": "p", "phase": "commentary"}
        yield _event("item/started", item=progress)
        for _ in range(3):
            clock += 45
            yield _event("item/agentMessage/delta", itemId="p", delta=" " * 72_000)
        yield _event("item/completed", item=progress)
        yield _event("item/agentMessage/delta", itemId="f", delta="{" + "\t" * 72_000)
        yield _callback()
        yield _event("item/agentMessage/delta", itemId="f", delta=" ")
        final = {"type": "agentMessage", "id": "f", "text": '{"ok":true}'}
        yield _event("item/completed", item=final)
        yield _done()

    session, sent = _session(events())
    body, _ = asyncio.run(session._completion(
        "t", deque(), 300, native=SimpleNamespace(invoke=work), on_progress=None,
    ))
    assert body == {"ok": True} and len(sent) == 1 and sent[0]["result"]["success"]
    assert "codex_padding_ms" not in session.receipt


def test_question_during_acceptance_wakes_only_its_own_turn():
    async def run():
        first = True

        async def respond(**kwargs):
            nonlocal first
            if first:
                first = False
                # The request thread wakes before the CLI listener is installed.
                assert await asyncio.to_thread(native.notify_question)
                assert native.notify_question()
                await asyncio.wait_for(native.wait_for_question(), 1)
                return {}, {"codex_interrupted": True}
            listener = asyncio.create_task(native.wait_for_question())
            await asyncio.sleep(0)
            assert not listener.done()
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)
            return {}, {}

        native = NativeTurn(
            SimpleNamespace(
                client=SimpleNamespace(respond=respond),
                request=lambda *args: {},
                check_active=lambda: None,
            )
        )
        _, metrics = await native.advance([], [])
        assert metrics["codex_interrupted"] and not native.notify_question()
        assert await native.advance([], []) == ({}, {})
        assert not native.notify_question()

    asyncio.run(run())


def test_resume_checks_session_identity_home_and_full_persisted_definition(tmp_path):
    home = tmp_path / "home"
    base = home / "sessions"
    base.mkdir(parents=True)
    path = base / "session.jsonl"
    thread = {"id": "r", "path": str(path)}
    env = {"CODEX_HOME": str(home)}

    def write(tools, key="r"):
        path.write_text(
            json.dumps(
                {
                    "type": "session_meta",
                    "payload": {"id": key, "dynamic_tools": tools},
                }
            )
            + "\nnot part of registration\n"
        )

    write([WORKBENCH])
    verify_registration(thread, env, True)
    with pytest.raises(ModelResponseError):
        verify_registration(thread, env, False)
    for tools, key in [
        ([], "r"),
        ([WORKBENCH], "foreign"),
        ([{**WORKBENCH, "outputSchema": {}}], "r"),
    ]:
        write(tools, key)
        with pytest.raises(ModelResponseError) as exc:
            verify_registration(thread, env, True)
        assert exc.value.code == "conversation_not_found"
    write([])
    verify_registration(thread, env, False)
    write([WORKBENCH])
    path.rename(tmp_path / "other")
    path.symlink_to(tmp_path / "other")
    with pytest.raises(ModelResponseError):
        verify_registration(thread, env, True)


def test_native_research_loop_returns_typed_readings_and_logs_one_turn_across_loops(tmp_path):
    thread_id = str(uuid4())
    scope = {"mode": "read", "target": "原表", "products": [], "forbid": ["compute"]}
    expanded = {**scope, "mode": "delegate", "forbid": []}
    schema = WORKBENCH["inputSchema"]
    assert "request_scope" not in schema["required"]
    assert schema["properties"]["request_scope"] == (
        TERMINAL_SCHEMA["properties"]["request_scope"]["anyOf"][0]
    )
    wire = []
    journal = []
    first = [{"type": "function", "name": "read", "parameters": {}}]
    changed = [{"type": "function", "name": "read", "parameters": {"type": "object"}}]

    async def run():
        client = ContinuousCodexClient(codex_home=tmp_path, native_web=True)
        client.executable = "unused"
        client.bind_research_thread(
            SimpleNamespace(
                claim=lambda: None,
                prompt_state={},
                tool_catalog={},
                save=lambda *_a, **_kw: None,
                cwd=tmp_path,
            )
        )
        receipt = {"codex_thread_id": thread_id, "codex_turn_id": "t"}

        async def step(*args, native, **kw):
            assert args[5] == TERMINAL_SCHEMA
            web = kw["web"]
            web.observe({
                "id": "earlier", "action": {"type": "openPage", "url": "https://example.org/first"}
            }, done=True)
            for idx in range(3):
                if idx == 1:
                    receipt.update(codex_context_compacted=True, codex_compaction_epoch=1)
                params = _params(
                    threadId=thread_id,
                    callId=f"c{idx}",
                    arguments={
                        "calls": [{"name": "read", "arguments": {"id": idx}}],
                        "work_intent": "我会核对原表。",
                    },
                )
                if idx == 0:
                    params["arguments"]["request_scope"] = scope
                elif idx == 1:
                    # Compaction does not create another researcher message.
                    params["arguments"]["request_scope"] = expanded
                assert valid_invocation(params)
                wire.append(
                    await asyncio.to_thread(
                        asyncio.run,
                        native.invoke(params, receipt, list(web.completed.values())),
                    )
                )
            web.observe({
                "id": "final", "action": {"type": "openPage", "url": "https://example.org/last"}
            }, done=True)
            return {
                "text": "完成", "calls": [], "research_title": None, "request_scope": expanded,
            }, receipt

        client.session = SimpleNamespace(step=step)
        logged = LoggedClient(client, lambda k, d: journal.append((k, d)) or True, asyncio.Event())
        conversation = ModelExchange(logged, "owner", None, "high", None, lambda: None)
        conversation.opening = True
        exchange = NativeTurn(conversation)
        messages, tools = [{"role": "user", "content": "看一下"}], first
        for idx in range(3):
            response, metrics = await exchange.advance(messages, tools)
            assert [s["id"] for s in response.get("web_calls", [])] == (
                ["earlier"] if idx == 0 else []
            )
            assert response["work_intent"] == "我会核对原表。"
            if idx == 0:
                assert response["request_scope"] == scope
                conversation.opening = False
            else:
                assert "request_scope" not in response
            assert metrics["call_id"] == journal[0][1]["call_id"]
            assert metrics["codex_context_compacted"] == (idx == 1)
            (call,) = response["output"]
            assert json.loads(call["arguments"]) == {"id": idx}
            tools = changed
            messages = [
                {"role": "developer", "content": {"version": idx}},
                {
                    "type": "function_call_output",
                    "call_id": call["call_id"],
                    "output": {"value": [idx, 10], "object_ref": "E2#/data"},
                },
            ]
        response, metrics = await exchange.advance(messages, tools)
        assert metrics["codex_context_compacted"] and metrics["codex_projection_refreshed"]
        assert metrics["codex_web_actions"] == 2
        assert [s["id"] for s in response["web_calls"]] == ["final"]
        assert client.project_tools(changed) is None
        assert response["output"][0]["content"][0]["text"] == "完成"
        assert "request_scope" not in response
        await exchange.interrupt()

    asyncio.run(run())
    assert [x["tools"] for x in wire] == [{"upsert": changed, "remove": []}, changed, None]
    for idx, msg in enumerate(wire):
        assert msg["results"] == [{"value": [idx, 10], "object_ref": "E2#/data"}]
        assert msg["updates"] == [{"role": "developer", "content": {"version": idx}}]
    assert [d["state"] for k, d in journal if k == "model_progress"] == [
        "web_finished", "web_finished"
    ]
    assert [k for k, _ in journal if k != "model_progress"] == [
        "model_started",
        *(["native_request", "native_feedback"] * 3),
        "model_completed",
    ]
