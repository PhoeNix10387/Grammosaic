"""Keep the original response once, and link the loop decision to its durable call."""

import asyncio
import threading

import pytest

from grammosaic.assistant.tasks.execution import LoggedClient
from tests.fixtures.assistant.advice import driver


def test_provider_error_without_cancellation_is_preserved():
    events = []

    class Client:
        async def respond(self, **kwargs):
            raise RuntimeError("Actual provider failure")

    def emit(kind, data):
        events.append((kind, data))
        return True

    logged = LoggedClient(Client(), emit, threading.Event())
    with pytest.raises(RuntimeError, match="Actual provider failure"):
        asyncio.run(logged.respond(name="research_step", input=[]))
    assert [kind for kind, _ in events] == ["model_started", "model_failed"]
    assert events[-1][1]["code"] == "RuntimeError"


def test_logged_surrogate_uses_the_same_model_event_boundary():
    events = []

    class Client:
        activity_source = "surrogate"

        async def respond(self, **kwargs):
            return {"output": []}, {}

    def emit(kind, data):
        events.append((kind, data))
        return True

    logged = LoggedClient(Client(), emit, threading.Event())
    asyncio.run(logged.respond(name="research_step", input=[]))
    assert [kind for kind, _ in events] == ["model_started", "model_completed"]
    assert events[0][1]["source"] == "surrogate"


def test_decisions_reference_the_saved_model_response_and_usage():
    events = []

    def emit(kind, data):
        events.append((kind, data))
        return True

    class Client:
        async def respond(self, **_):
            return {"output": []}, {"input_tokens": 12, "output_tokens": 5}

    logged = LoggedClient(Client(), emit, threading.Event())
    raw, metrics = asyncio.run(logged.respond(name="test", input=[]))
    agent = driver()
    agent.emit = emit
    agent.record_decision(metrics, "tool-1", feedback={"status": "invalid_parameters"})
    completed = next(data for kind, data in events if kind == "model_completed")
    decision = events[-1][1]
    assert completed["tool_narration_public"] is False
    assert completed["response"] == raw
    assert completed["metrics"] == {"input_tokens": 12, "output_tokens": 5}
    assert decision == {
        "model_call_id": completed["call_id"],
        "function_call_id": "tool-1",
        "feedback": {"status": "invalid_parameters"},
    }
    assert metrics["call_id"] == completed["call_id"]

    # Replayed decisions have no billed call to reference.
    agent.record_decision({"mode": "saved_response"}, "replay", feedback={"status": "error"})
    assert events[-1][1] == {"function_call_id": "replay", "feedback": {"status": "error"}}


def test_native_response_is_saved_once_and_preserves_reasoning_and_call_ids():
    events = []
    response = {
        "output": [
            {"type": "reasoning", "content": [{"type": "output_text", "text": "private"}]},
            {
                "type": "function_call",
                "call_id": "tool-1",
                "name": "workspace__read",
                "arguments": "{}",
            },
        ]
    }

    class Client:
        async def respond(self, **kwargs):
            assert kwargs["thinking"] == "high"
            return response, {"output_tokens": 8, "reasoning_tokens": 3}

    def emit(kind, data):
        events.append((kind, data))
        return True

    logged = LoggedClient(Client(), emit, threading.Event())
    actual, metrics = asyncio.run(
        logged.respond(name="research_step", input=[], tools=[], thinking="high")
    )
    assert actual == response
    assert events[-1][1]["response"] == response
    assert events[-1][1]["call_id"] == metrics["call_id"]
    assert events[-1][1]["metrics"] == {"output_tokens": 8, "reasoning_tokens": 3}


def test_native_provider_is_cancelled_without_dispatching_late_work():
    async def scenario():
        cancelled = threading.Event()
        stopped = asyncio.Event()
        events = []

        class Client:
            async def respond(self, **kwargs):
                cancelled.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()

        def emit(kind, data):
            events.append((kind, data))
            return True

        logged = LoggedClient(Client(), emit, cancelled)
        try:
            await logged.respond(name="research_step", input=[])
        except RuntimeError as exc:
            assert "cancellation" in str(exc)
        else:
            raise AssertionError("Cancelled provider returned a result")
        assert stopped.is_set()
        assert [kind for kind, _ in events] == ["model_started", "model_failed"]

    asyncio.run(scenario())


def test_model_started_and_cli_use_one_tool_projection_per_request(tmp_path):
    import json

    from grammosaic.platform.codex_cli import CodexClient
    from grammosaic.platform.model_requests import model_input_metrics

    events = []
    requests = []
    projected = []
    local = [{"type": "function", "name": "read_state"}]
    inputs = [{"role": "user", "content": "核对原表\n保留 {引号} 和 \"换行\""}]

    class Client(CodexClient):
        def project_tools(self, tools, *, schema=None):
            assert tools == local and schema is None
            projection = [*tools] if not projected else {"remove": ["read_state"], "upsert": []}
            projected.append(projection)
            return projection

        async def _run(self, prompt, schema, timeout):
            requests.append(json.loads(prompt.partition("Grammosaic request:\n")[2]))
            return {"text": "done", "calls": []}, {}

    def emit(kind, data):
        events.append((kind, data))
        return True

    client = Client(codex_home=tmp_path)
    client.executable = "probe"
    logged = LoggedClient(client, emit, threading.Event())
    for _ in range(2):
        _, metrics = asyncio.run(logged.respond(
            name="research_step", owner_id="researcher", input=inputs, tools=local,
        ))
        start = events[-2][1]
        assert requests[-1] == {"input": start["input"], "tools": start["tools"]}
        assert start["input_metrics"] == model_input_metrics(inputs, projected[-1])
        assert all(metrics[k] == v for k, v in start["input_metrics"].items())
    assert len(projected) == len(requests) == 2
    assert requests[0]["tools"] == local
    assert requests[1]["tools"] == {"remove": ["read_state"], "upsert": []}


@pytest.mark.parametrize("stopping", ["shutdown", "user", "expired"])
def test_stop_distinguishes_receipt_drain_from_user_cancellation(stopping):
    import time

    events = []
    stop = threading.Event()

    class Client:
        async def respond(self, **_kwargs):
            stop.set()
            await asyncio.sleep(0.35 if stopping == "shutdown" else 30)
            return {"output": "do not deliver"}, {"codex_thread_usage": {"input_tokens": 123}}

    deadline = {"shutdown": time.monotonic() + 5, "expired": time.monotonic() - 1, "user": 0}[
        stopping
    ]
    logged = LoggedClient(
        Client(), lambda kind, data: events.append((kind, data)) or True, stop,
        receipt_deadline=lambda: deadline,
    )
    with pytest.raises(
        RuntimeError, match="after provider receipt" if stopping == "shutdown" else "unknown"
    ):
        asyncio.run(asyncio.wait_for(logged.respond(name="research_step", input=[]), 2))
    terminal = "model_completed" if stopping == "shutdown" else "model_failed"
    assert [kind for kind, _ in events] == ["model_started", terminal]
    if stopping == "shutdown":
        assert events[-1][1]["metrics"]["codex_thread_usage"]["input_tokens"] == 123
    with pytest.raises(RuntimeError, match="before provider dispatch"):
        asyncio.run(logged.respond(name="research_step", input=[]))
    assert len(events) == 2
