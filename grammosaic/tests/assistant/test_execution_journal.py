"""Keep the original response once, and link the loop decision to its durable call."""

import asyncio
import threading

import pytest

from grammosaic.assistant.tasks.execution import Journal, LoggedClient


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
    item = {"raw": raw, "metrics": metrics, "terminal_error": "rejected explanation"}
    journal = Journal(emit)
    journal.append(item)
    completed = next(data for kind, data in events if kind == "model_completed")
    decision = events[-1][1]
    assert completed["tool_narration_public"] is False
    assert completed["response"] == raw
    assert completed["metrics"] == {"input_tokens": 12, "output_tokens": 5}
    assert decision == {
        "model_call_id": completed["call_id"],
        "terminal_error": "rejected explanation",
    }
    assert journal[0] == item  # In-memory repair still has the full original response.
    assert metrics["call_id"] == completed["call_id"]

    replayed = {"raw": raw, "metrics": {"mode": "saved_response"}}
    journal.append(replayed)
    assert events[-1][1] == replayed  # No durable provider call to reference.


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
    journal = Journal(emit)
    journal.append({"raw": actual, "metrics": metrics, "decision": {"step": {"kind": "tool"}}})
    assert "raw" not in events[-1][1]
    assert events[-1][1]["model_call_id"] == metrics["call_id"]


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


def test_model_started_records_provider_declared_native_web_tools():
    events = []
    local = [{"type": "function", "name": "read_state"}]
    web = {"type": "web_search", "name": "deepseek_web_search"}

    class Client:
        def declared_tools(self, tools, *, schema=None):
            assert tools == local and schema is None
            return [*tools, web]

        async def respond(self, **kwargs):
            assert kwargs["tools"] == local
            return {"output": []}, {}

    def emit(kind, data):
        events.append((kind, data))
        return True

    asyncio.run(
        LoggedClient(Client(), emit, threading.Event()).respond(
            name="research_step", input=[], tools=local, schema=None
        )
    )
    assert events[0][1]["tools"] == [*local, web]
