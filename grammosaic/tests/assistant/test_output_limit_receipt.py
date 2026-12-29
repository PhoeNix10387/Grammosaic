import asyncio
import json
import threading
import zlib

import pytest
from sqlalchemy import select

from grammosaic.assistant.tasks.execution import LoggedClient
from grammosaic.platform.model_requests import ModelResponseError
from grammosaic.storage.workspace import EventRow, ModelResponseRow, TaskRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.mark.parametrize("late", [False, True])
def test_limit_keeps_exact_body_outside_workbench_events(clients, monkeypatch, late):
    browser, _, _ = clients
    runtime = browser.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    study = create(browser)
    root = f"/api/researches/{study['id']}/tasks"
    task = browser.post(root, json=op(expected_version=study["version"], question="查阅样本")).json()
    tid, gen = task["id"], task["generation"]
    store = runtime.store
    packet = {
        "id": "limited", "model": "test", "status": "incomplete",
        "incomplete_details": {"reason": "max_output_tokens"},
        "usage": {"input_tokens": 6, "output_tokens": 8, "output_tokens_details": {"reasoning_tokens": 5}},
        "output": [
            {"type": "reasoning", "content": [{"type": "reasoning_text", "text": "PRIVATE_思考"}]},
            {"type": "function_call", "name": "test_tool", "arguments": '{"partial":'},
        ],
        "provider_extension": {"explicit_null": None, "empty_list": []},
    }
    original = json.dumps(packet, ensure_ascii=False, indent=2).encode() + b"\n"

    class LimitedClient:
        async def respond(self, **kwargs):
            if late:
                with store.database.session() as s:
                    s.get(TaskRow, tid).status = "interrupted"
                    s.commit()
            raise ModelResponseError(
                code="output_limit", response_body=original, metrics={"reasoning_tokens": 5}
            )

    def emit(kind, data):
        accepted = store.write(tid, gen, kind, data)
        if not accepted:
            store.late_audit(tid, gen, kind, data)
        return accepted

    async def run():
        logged = LoggedClient(LimitedClient(), emit, threading.Event())
        with pytest.raises(ModelResponseError) as caught:
            await logged.respond(owner_id="test", name="research_step", input=[])
        assert caught.value.code == "output_limit"

    asyncio.run(run())
    with store.database.session() as s:
        event, archive = s.execute(
            select(EventRow, ModelResponseRow)
            .join(ModelResponseRow, ModelResponseRow.event_id == EventRow.id)
            .where(EventRow.task_id == tid)
        ).one()
        assert event.payload["kind"] == ("late_model_failed" if late else "model_failed")
        assert event.payload["data"]["metrics"]["reasoning_tokens"] == 5
        assert "response_body" not in event.payload["data"]
        assert zlib.decompress(archive.compressed) == original
        eid = event.id

    response = browser.get(f"{root}/{tid}/events")
    assert response.status_code == 200
    assert "PRIVATE_" not in response.text and "provider_extension" not in response.text
    assert all(e["kind"] not in {"tool_started", "result"} for e in response.json())
    with store.database.session() as s:
        s.delete(s.get(EventRow, eid))
        s.commit()
        assert s.get(ModelResponseRow, eid) is None
