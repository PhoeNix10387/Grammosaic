"""Native web is a restricted CLI capability, separate from workbench tool calls."""

import asyncio
import json
from collections import deque
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.web_sources import web_artifacts
from grammosaic.platform.codex_cli import CodexClient
from grammosaic.platform.codex_session import CodexSession
from grammosaic.platform.codex_web import WebSearch
from grammosaic.platform.model_requests import ModelResponseError


def test_live_exec_stream_keeps_the_final_answer_and_separates_web_observations(
    tmp_path, monkeypatch
):
    progress = []
    thread = str(uuid4())
    observation = {
        "type": "web_search",
        "id": "item_1",
        "call_id": "call_1",
        "action": {"type": "search", "query": "chapter"},
        "results": [{"url": "https://example.org/", "snippet": "Returned discovery text"}],
    }
    events = [
        {"type": "thread.started", "thread_id": thread},
        {"type": "item.started", "item": {**observation, "action": {"type": "other"}}},
        {"type": "item.completed", "item": observation},
        {"type": "item.completed", "item": observation},
        {
            "type": "item.completed",
            "item": {
                "type": "agent_message",
                "phase": "commentary",
                "text": "Looking it up.",
            },
        },
        {
            "type": "item.completed",
            "item": {
                "type": "agent_message",
                "phase": "final_answer",
                "text": json.dumps({"text": "Final answer", "calls": []}),
            },
        },
        {
            "type": "turn.completed",
            "usage": {"input_tokens": 36, "cached_input_tokens": 16, "output_tokens": 6},
        },
    ]

    async def launch(*args, **kwargs):
        assert (
            'web_search="live"' in args and "--ignore-user-config" in args and "--ephemeral" in args
        )
        assert "--disable" in args and "shell_tool" in args and "multi_agent" in args
        assert "DEEPSEEK_API_KEY" not in kwargs["env"]
        stdout, stderr = asyncio.StreamReader(), asyncio.StreamReader()
        for event in events:
            stdout.feed_data(json.dumps(event).encode() + b"\n")
        stdout.feed_eof()
        stderr.feed_eof()

        async def wait():
            assert progress == ["web_active", "web_finished"]

        stdin = SimpleNamespace(
            write=lambda _: None, drain=lambda: asyncio.sleep(0), close=lambda: None
        )
        return SimpleNamespace(stdout=stdout, stderr=stderr, stdin=stdin, returncode=0, wait=wait)

    monkeypatch.setenv("DEEPSEEK_API_KEY", "unrelated")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    client = CodexClient(codex_home=tmp_path, native_web=True)
    client.executable = "codex"
    client.on_progress = progress.append
    response, metrics = asyncio.run(client.respond(owner_id="x", input=[], tools=[]))
    assert metrics["codex_web_actions"] == 1 and metrics["codex_web_mode"] == "live"
    assert metrics["codex_thread_usage"]["input_tokens"] == 36
    (message,) = response["output"]
    assert message["content"][0]["text"] == "Final answer"
    assert "discovery" not in json.dumps(response["output"])
    (source,) = web_artifacts(response, research_id="study")
    assert source["input"]["call_id"] == "call_1"
    assert source["data"]["value"]["reading"]["scope"] == "search_snippet"


def test_only_current_resident_events_count_and_open_is_not_full_text():
    progress = []
    session = CodexSession()
    session.reset_receipt(None)
    session.thread = "ours"
    session.web = WebSearch(True, progress.append)
    page = {
        "type": "webSearch",
        "id": "open",
        "action": {"type": "openPage"},
        "results": [{"url": "https://example.org/", "snippet": "Total lines: 137"}],
    }
    find = {
        "type": "webSearch",
        "id": "find",
        "action": {"type": "findInPage", "url": "https://example.org/", "pattern": "fact"},
    }
    events = deque()

    def emit(method, **params):
        events.append({"method": method, "params": {"threadId": "ours", "turnId": "now", **params}})

    def usage(count):
        emit(
            "thread/tokenUsage/updated",
            tokenUsage={
                "total": {
                    "inputTokens": count,
                    "cachedInputTokens": 4,
                    "outputTokens": 2,
                }
            },
        )

    emit("item/completed", threadId="other", item={**page, "id": "foreign"})
    emit("item/completed", turnId="old", item={**page, "id": "stale"})
    emit("item/started", item={**page, "action": None})
    emit("item/started", item=find)
    usage(8)
    emit("item/completed", item=page)
    emit("item/completed", item=find)
    emit(
        "item/completed",
        item={"type": "agentMessage", "text": '{"answer":1}', "phase": "final_answer"},
    )
    usage(32)
    emit("turn/completed", turn={"id": "now", "status": "completed"})
    body, totals = asyncio.run(session._completion("now", events, 1))
    assert body == {"answer": 1} and totals["input_tokens"] == 32
    assert progress == ["web_active", "web_finished"]
    calls = list(session.web.completed.values())
    assert [c["action"] for c in calls] == ["open_page", "find_in_page"]
    sources = web_artifacts({"web_calls": calls}, research_id="study")
    assert len(sources) == 2 and "Total lines" not in str(sources)
    assert sources[1]["input"]["action"]["pattern"] == "fact"
    for result in sources:
        value = result["data"]["value"]
        assert value["reading"]["scope"] == "citation_only" and not value["content"]


@pytest.mark.parametrize("done", [True, False])
def test_disabled_rejects_even_unexpected_native_web_notifications(done):
    with pytest.raises(ModelResponseError, match="Unexpected native web"):
        WebSearch().observe({"id": "unexpected"}, done=done)


def test_structured_extraction_never_inherits_public_retrieval(tmp_path, monkeypatch):
    client = CodexClient(codex_home=tmp_path, native_web=True)
    client.executable = "codex"

    async def reply(prompt, schema, timeout):
        assert "built-in web search" not in prompt
        assert not client.web.enabled
        return {"value": 3}, {}

    monkeypatch.setattr(client, "_run", reply)
    response, metrics = asyncio.run(
        client.respond(owner_id="x", input=[], schema={"type": "object"})
    )
    assert "web_calls" not in response and metrics["codex_web_mode"] == "disabled"


def test_exec_rechecks_permission_before_writing_stdin(tmp_path, monkeypatch):
    launches, sent = [], []

    async def communicate(prompt):
        sent.append(prompt)
        return b"\n".join(json.dumps(event).encode() for event in [
            {"type": "thread.started", "thread_id": str(uuid4())},
            {"type": "item.completed", "item": {
                "type": "agent_message", "text": '{"text":"ok","calls":[]}',
            }},
            {"type": "turn.completed"},
        ]), b""

    async def launch(*args, **kwargs):
        launches.append(args)
        return SimpleNamespace(returncode=0, wait=lambda: asyncio.sleep(0), communicate=communicate)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    client = CodexClient(codex_home=tmp_path, native_web=True)
    client.web_allowed = lambda: not launches
    client.executable = "offline"
    _, metrics = asyncio.run(client.respond(owner_id="x", input=[], tools=[]))
    first, second = launches
    assert 'web_search="live"' in first and 'web_search="disabled"' in second
    (prompt,) = sent
    assert b"built-in web search" not in prompt and b"Web access is now disabled" in prompt
    assert metrics["codex_web_mode"] == "disabled"
