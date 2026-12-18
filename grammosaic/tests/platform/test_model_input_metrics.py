"""Application request sizes are observations only, including for large tool receipts."""

import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from grammosaic.assistant.tasks.execution import LoggedClient
from grammosaic.platform.codex_cli import CodexClient
from grammosaic.platform.model_requests import model_input_metrics


def test_unicode_measurement_uses_json_characters_and_leaves_input_unchanged():
    messages = [{"role": "user", "content": "领域知识与解释🙂\n"}]
    tools = [{"type": "function", "name": "read", "description": "完整定义"}]
    schema = {"type": "object"}
    parts = {"input": messages, "tools": tools, "schema": schema}

    def encode(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    original = encode(parts)
    metrics = model_input_metrics(messages, tools, schema)
    assert metrics == {
        "request_characters": len(original),
        **{name + "_characters": len(encode(value)) for name, value in parts.items()},
    }
    assert encode(parts) == original


@pytest.mark.parametrize("large_part", ["input", "tools", "schema"])
def test_logged_client_sends_large_inputs_once_without_truncation(large_part):
    kwargs = {"name": "research_step", "input": [], "tools": [], "schema": None}
    value = {"description": "完整" * 500_001 + "末尾"}
    kwargs[large_part] = value if large_part == "schema" else [value]
    events = []
    provider = SimpleNamespace(respond=AsyncMock(return_value=({"output": []}, {})))
    client = LoggedClient(
        provider, lambda kind, data: events.append((kind, data)) or True, threading.Event()
    )
    asyncio.run(client.respond(**kwargs))
    provider.respond.assert_awaited_once_with(**kwargs)
    assert [kind for kind, _ in events] == ["model_started", "model_completed"]
    data = events[0][1]
    assert data["input_metrics"][large_part + "_characters"] > 1_000_000
    assert data[large_part] == kwargs[large_part]


def test_cli_sends_complete_tool_contract_and_reports_wire_dimensions(monkeypatch, tmp_path):
    client = CodexClient(codex_home=tmp_path)
    client.executable = "codex"
    run = AsyncMock(return_value=({"text": "done", "calls": []}, {}))
    monkeypatch.setattr(client, "_run", run)
    tools = [{"type": "function", "name": "read", "description": "x" * 1_000_001}]
    response, metrics = asyncio.run(client.respond(owner_id="alice", input=[], tools=tools))
    run.assert_awaited_once()
    prompt = run.await_args.args[0]
    assert json.loads(prompt.split("Grammosaic request:\n", 1)[1])["tools"] == tools
    assert response["status"] == "completed"
    assert metrics["tools_characters"] > 1_000_000
