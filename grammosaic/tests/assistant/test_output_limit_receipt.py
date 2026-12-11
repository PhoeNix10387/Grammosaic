import asyncio
import json
import threading
import zlib

import httpx
import pytest
from openai import AsyncOpenAI
from sqlalchemy import select

from grammosaic.app.storage import EventRow, ModelResponseRow, TaskRow
from grammosaic.assistant.tasks.execution import LoggedClient
from grammosaic.platform.deepseek import DeepSeekClient, DeepSeekResponseError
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

    def transport(_):
        if late:
            with store.database.session() as s:
                s.get(TaskRow, tid).status = "interrupted"
                s.commit()
        return httpx.Response(200, content=original, headers={"Content-Type": "application/json"})

    def emit(kind, data):
        accepted = store.write(tid, gen, kind, data)
        if not accepted:
            store.late_audit(tid, gen, kind, data)
        return accepted

    async def run():
        client = DeepSeekClient(api_key="test", base_url="https://example.test", model="test")
        await client.close()
        client.client = AsyncOpenAI(
            base_url="https://example.test", api_key="test",
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport)),
        )
        try:
            logged = LoggedClient(client, emit, threading.Event())
            with pytest.raises(DeepSeekResponseError) as caught:
                await logged.respond(owner_id="test", name="research_step", input=[])
            assert caught.value.code == "output_limit"
        finally:
            await client.close()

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
