"""Guard the complete outbound context without changing its scientific contents."""

import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from grammosaic.assistant.tasks.execution import LoggedClient
from grammosaic.platform import model_requests
from grammosaic.platform.codex_cli import CodexClient


def test_unicode_count_and_exact_limit_leave_input_unchanged(monkeypatch):
    messages = [{"role": "user", "content": "领域知识与解释🙂"}]
    tools = [{"type": "function", "name": "read", "description": "完整定义"}]
    schema = {"type": "object"}
    original = json.dumps([messages, tools, schema], ensure_ascii=False)
    expected = len(
        json.dumps(
            {"input": messages, "tools": tools, "schema": schema},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )
    monkeypatch.setattr(model_requests, "MODEL_INPUT_CHARACTER_LIMIT", expected)
    metrics = model_requests.check_model_input(messages, tools, schema)
    assert metrics["request_characters"] == expected
    assert original == json.dumps([messages, tools, schema], ensure_ascii=False)
    monkeypatch.setattr(model_requests, "MODEL_INPUT_CHARACTER_LIMIT", expected - 1)
    with pytest.raises(model_requests.ModelResponseError) as error:
        model_requests.check_model_input(messages, tools, schema)
    assert error.value.code == "model_input_too_large"
    assert error.value.metrics["request_characters"] == expected


@pytest.mark.parametrize("large_part", ["input", "tools", "schema"])
def test_logged_client_rejects_before_persistence_or_substitute_call(monkeypatch, large_part):
    monkeypatch.setattr(model_requests, "MODEL_INPUT_CHARACTER_LIMIT", 300)
    kwargs = {"name": "research_step", "input": [], "tools": [], "schema": None}
    kwargs[large_part] = [{"text": "完整" * 200}]
    events = []
    provider = SimpleNamespace(respond=AsyncMock())
    client = LoggedClient(
        provider, lambda kind, data: events.append((kind, data)) or True, threading.Event()
    )
    with pytest.raises(model_requests.ModelResponseError):
        asyncio.run(client.respond(**kwargs))
    provider.respond.assert_not_called()
    assert len(events) == 1
    kind, data = events[0]
    assert kind == "model_failed" and data["outcome"] == "not_sent"
    assert data["metrics"]["request_characters"] > 300
    assert "input" not in data and "tools" not in data and "schema" not in data


def test_cli_guard_includes_tool_contract_before_launch(monkeypatch, tmp_path):
    monkeypatch.setattr(model_requests, "MODEL_INPUT_CHARACTER_LIMIT", 70)
    client = CodexClient(codex_home=tmp_path, native_web=True)
    client.executable = "codex"
    run = AsyncMock()
    monkeypatch.setattr(client, "_run", run)
    tools = [{"type": "function", "name": "read", "description": "x" * 120}]
    with pytest.raises(model_requests.ModelResponseError) as error:
        asyncio.run(client.respond(owner_id="alice", input=[], tools=tools))
    run.assert_not_called()
    assert error.value.metrics["tools_characters"] > len("[]")
