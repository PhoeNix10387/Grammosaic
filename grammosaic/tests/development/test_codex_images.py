"""One authorized turn can receive page pixels without making them a tool message."""

import asyncio
import base64
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.execution import LoggedClient
from grammosaic.platform import codex_session
from grammosaic.platform.codex_cli import CodexClient, ContinuousCodexClient
from grammosaic.platform.codex_connections import CodexConnections
from grammosaic.platform.model_requests import ModelImage, ModelResponseError

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8A"
    "AQUBAScY42YAAAAASUVORK5CYII="
)


def test_page_bytes_are_ephemeral_even_on_a_reused_branch(tmp_path, monkeypatch):
    thread = str(uuid4())
    steps, events = [], []
    grants = [ModelImage("page 8 right column", PNG), ModelImage("continuation", PNG)]
    binding = SimpleNamespace(
        prompt_state={}, tool_catalog=None, cwd=tmp_path, claim=lambda: thread, save=Mock(),
    )
    process = SimpleNamespace(
        returncode=None, stdout=SimpleNamespace(at_eof=lambda: False),
        stdin=SimpleNamespace(is_closing=lambda: False), communicate=AsyncMock(),
    )
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=process))
    resumed = threading.Event()

    async def rpc(self, method, params, *, early=None):
        if method == "initialize":
            return {}
        if method == "config/read":
            return {"config": {}}
        if method == "thread/resume":
            resumed.set()
            return {"thread": {"id": thread}}
        assert method == "turn/start" and params["threadId"] == thread
        steps.append(params["input"])
        return {"turn": {"id": str(uuid4())}}

    def load():
        assert resumed.is_set()
        return tuple(grants)

    monkeypatch.setattr(codex_session.CodexSession, "_rpc", rpc)
    monkeypatch.setattr(codex_session.CodexSession, "_send", AsyncMock())
    monkeypatch.setattr(
        codex_session.CodexSession, "_completion",
        AsyncMock(return_value=({"text": "read", "calls": []}, {})),
    )
    pool = CodexConnections()
    receipt = [{"type": "function_call_output", "output": "page receipt"}]

    async def ask(**kwargs):
        client = ContinuousCodexClient(codex_home=tmp_path)
        client.executable = "codex"
        client.bind_research_thread(binding)
        client.session = pool.transport("owner", "study")
        logged = LoggedClient(
            client, lambda kind, data: events.append((kind, data)) or True, threading.Event()
        )
        _, metrics = await logged.respond(
            owner_id="owner", input=receipt, name="research_step", **kwargs
        )
        await client.session.release(thread)
        return metrics

    try:
        initial = asyncio.run(ask(image_inputs=load))
        later = asyncio.run(ask())
        grants.clear()
        revoked = asyncio.run(ask(image_inputs=load))
    finally:
        pool.close()
    assert initial["codex_image_count"] == 2
    assert later["codex_branch_reused"] and "codex_image_count" not in later
    assert revoked["codex_branch_reused"] and revoked["codex_image_count"] == 0
    assert [item["type"] for item in steps[0]] == ["text", "text", "image", "image"]
    assert json.loads(steps[0][0]["text"].split("Grammosaic request:\n")[1])["input"] == receipt
    labels = steps[0][1]["text"]
    assert labels.index("right column") < labels.index("continuation")
    encoded = base64.b64encode(PNG).decode()
    assert steps[0][2]["url"] == "data:image/png;base64," + encoded
    assert len(steps[1]) == 1 and all(item["type"] == "text" for item in steps[2])
    assert "unavailable" in steps[2][1]["text"] or "No requested" in steps[2][1]["text"]
    assert encoded not in json.dumps(events)
    assert "right column" not in json.dumps(events)


@pytest.mark.parametrize("mode", ["one_shot", "custom", "native"])
def test_images_never_enter_independent_or_native_calls(mode):
    client = CodexClient() if mode == "one_shot" else ContinuousCodexClient()
    client.executable = "codex"
    load = Mock()
    if client.persistent:
        client.bind_research_thread(
            SimpleNamespace(claim=lambda: None, prompt_state={}, tool_catalog=None)
        )
    with pytest.raises(ModelResponseError) as error:
        asyncio.run(client.respond(
            owner_id="owner", input=[], image_inputs=load,
            schema={} if mode == "custom" else None,
            native=object() if mode == "native" else None,
        ))
    assert error.value.metrics["codex_not_sent"]
    load.assert_not_called()


def test_page_loader_runs_only_after_a_successful_thread_check(tmp_path):
    session = codex_session.CodexSession()
    session.thread = "unrelated"
    session.process = object()
    load = Mock()
    with pytest.raises(ModelResponseError):
        asyncio.run(session.step(
            "unused", tmp_path, {}, "expected", "read", {}, image_inputs=load,
        ))
    assert session.receipt["codex_not_sent"]
    load.assert_not_called()


def test_unreadable_or_oversized_pages_do_not_forward_partial_evidence(monkeypatch):
    monkeypatch.setattr(codex_session, "MAX_MODEL_IMAGE_BYTES", len(PNG))
    page = ModelImage("p. 6", PNG)
    _, items = codex_session._page_images(lambda: (page,))
    assert len(items) == 1
    message, items = codex_session._page_images(lambda: (page, page))
    assert not items and "smaller" in message
    message, items = codex_session._page_images(Mock(side_effect=OSError("/private")))
    assert not items and "/private" not in message
    with pytest.raises(ValueError, match="PNG"):
        codex_session._page_images(lambda: (ModelImage("p. 7", b"/private"),))
