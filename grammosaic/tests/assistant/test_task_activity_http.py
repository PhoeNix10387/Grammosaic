"""Visible work updates from the original journal, without exposing model internals."""

from copy import deepcopy

from grammosaic.app.storage import EventRow
from grammosaic.assistant.tools.contracts import ToolResult
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_single_artifact_reads_only_requested_owned_result(clients, monkeypatch):
    client, other, _ = clients
    research = create(client)
    another = create(client)
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    root = f"/api/researches/{research['id']}/tasks"
    task = client.post(
        root, json=op(expected_version=research["version"], question="读取原材料")
    ).json()
    original = ToolResult(
        tool="code.read",
        status="ok",
        research_id=research["id"],
        evidence=None,
        result_ref="result:chosen",
        data={"value": {"original": "unchanged"}},
    ).model_dump(mode="json")
    runtime.store.write(task["id"], task["generation"], "tool_completed", {}, artifact=original)

    def no_whole_task(*args):
        raise AssertionError("Single artifact must not load the whole task")

    monkeypatch.setattr(runtime.store, "artifacts", no_whole_task)
    path = f"{root}/{task['id']}/artifacts/result:chosen"
    assert client.get(path).json() == original
    assert client.get(path.replace("result:chosen", "result:missing")).status_code == 404
    assert client.get(path.replace(research["id"], another["id"])).status_code == 404
    assert other.get(path).status_code == 404


def test_running_updates_show_actual_tool_order_without_provider_narration(
    clients, monkeypatch
):
    client, other, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    root = f"/api/researches/{research['id']}/tasks"
    response = client.post(
        root, json=op(expected_version=research["version"], question="先核查资料")
    )
    assert response.status_code == 202, response.text
    task = response.json()
    task_id, generation = task["id"], task["generation"]
    runtime.store.write(
        task_id, generation, "progress", {"text": "准备研究上下文"}, status="running"
    )
    raw = {
        "output": [
            {
                "type": "reasoning",
                "content": [{"type": "output_text", "text": "PRIVATE_REASONING"}],
            },
            {
                "type": "message",
                "role": "assistant",
                "content": [
                    {"type": "output_text", "text": "已核对原定义。"},
                    {"type": "output_text", "text": "接下来检查实际覆盖。"},
                ],
            },
            {"type": "function_call", "name": "code__execute", "arguments": "PRIVATE_CODE"},
        ]
    }
    saved = deepcopy(raw)
    runtime.store.write(
        task_id, generation, "model_started",
        {"name": "research_step", "input": "PRIVATE_INPUT", "source": "surrogate"},
    )
    runtime.store.write(
        task_id, generation, "model_completed", {"response": raw, "metrics": {"latency_ms": 12}}
    )
    runtime.store.write(
        task_id,
        generation,
        "tool_started",
        {"tool": "variables.read", "arguments": {"ids": ["measurement"]}},
    )
    runtime.store.write(
        task_id,
        generation,
        "tool_completed",
        {"tool": "variables.read", "status": "ok", "duration_ms": 8},
    )
    url = root + f"/{task_id}/events"
    exposed = client.get(url)
    assert exposed.status_code == 200
    assert all(
        value not in exposed.text
        for value in ("PRIVATE_REASONING", "PRIVATE_INPUT", "PRIVATE_CODE")
    )
    events = exposed.json()
    started = next(event for event in events if event["kind"] == "model_started")
    assert started["data"] == {"name": "research_step", "source": "surrogate"}
    completed = next(event for event in events if event["kind"] == "model_completed")
    assert completed["data"] == {
        "metrics": {"latency_ms": 12},
    }
    assert "接下来检查实际覆盖" not in exposed.text
    later = client.get(url, params={"after": completed["id"]}).json()
    assert [event["kind"] for event in later] == ["tool_started", "tool_completed"]
    assert client.get(root + f"/{task_id}").json()["result"] is None
    assert other.get(url).status_code == 404
    # Projection must not rewrite the original response or add a second stored message.
    with runtime.store.database.session() as session:
        stored = session.get(EventRow, completed["id"])
        assert stored.payload["data"]["response"] == saved


def test_final_or_late_model_text_is_not_presented_as_active_work(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    root = f"/api/researches/{research['id']}/tasks"
    response = client.post(
        root, json=op(expected_version=research["version"], question="读取现有材料")
    )
    assert response.status_code == 202, response.text
    task = response.json()
    message = {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": "FINAL_OR_LATE"}],
    }
    runtime.store.write(
        task["id"], task["generation"], "model_completed", {"response": {"output": [message]}}
    )
    runtime.store.write(
        task["id"], task["generation"], "error", {"message": "已停止"}, status="failed"
    )
    runtime.store.late_audit(
        task["id"],
        task["generation"],
        "model_completed",
        {"response": {"output": [message, {"type": "function_call", "name": "unused"}]}},
    )
    response = client.get(root + f"/{task['id']}/events")
    assert response.status_code == 200
    assert "FINAL_OR_LATE" not in response.text
    assert all("messages" not in event["data"] for event in response.json())


def test_stopped_task_exposes_committed_web_receipts_without_raw_content(clients, monkeypatch):
    client, other, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    root = f"/api/researches/{research['id']}/tasks"
    task = client.post(
        root, json=op(expected_version=research["version"], question="查网页")
    ).json()
    task_url = f"{root}/{task['id']}"
    raw = {
        "output": [{
            "type": "web_search_call",
            "status": "completed",
            "action": {
                "type": "search",
                "sources": [{
                    "title": "WALS Online",
                    "url": "https://wals.info/",
                    "snippet": "PRIVATE_SNIPPET",
                }],
            },
        }],
    }
    assert runtime.store.write(
        task["id"], task["generation"], "model_completed", {"response": raw}
    )
    artifact = ToolResult(
        tool="web.fetch",
        status="ok",
        research_id=research["id"],
        evidence=None,
        result_ref="result:web-fetch",
        data={"value": {
            "title": "Example Domain",
            "url": "https://example.com/",
            "passages": ["PRIVATE_PASSAGE"],
            "reading_scope": "title_only",
        }},
    ).model_dump(mode="json")
    assert runtime.store.write(
        task["id"], task["generation"], "tool_completed",
        {"tool": "web.fetch", "status": "ok", "result_ref": artifact["result_ref"]},
        artifact=artifact,
    )
    search = {
        **artifact,
        "tool": "web.search",
        "result_ref": "result:web-search",
        "data": {"items": [{
            "title": "Glottolog",
            "url": "https://glottolog.org/",
            "snippet": "PRIVATE_SEARCH",
        }]},
    }
    assert runtime.store.write(
        task["id"], task["generation"], "tool_completed",
        {"tool": "web.search", "status": "ok", "result_ref": search["result_ref"]},
        artifact=search,
    )
    stopped = client.post(task_url + "/stop", json=op(expected_version=task["version"]))
    assert stopped.status_code == 200, stopped.text
    assert not runtime.store.write(
        task["id"], task["generation"], "model_completed", {"response": raw}
    )
    response = client.get(task_url + "/events")
    assert response.status_code == 200, response.text
    assert "PRIVATE_SNIPPET" not in response.text
    assert "PRIVATE_PASSAGE" not in response.text
    assert "PRIVATE_SEARCH" not in response.text
    assert [
        event["data"]["web_sources"] for event in response.json()
        if "web_sources" in event["data"]
    ] == [
        [{"title": "WALS Online", "url": "https://wals.info/", "scope": "search_snippet"}],
        [{"title": "Example Domain", "url": "https://example.com/", "scope": "title_only"}],
        [{"title": "Glottolog", "url": "https://glottolog.org/", "scope": "search_snippet"}],
    ]
    assert other.get(task_url + "/events").status_code == 404


def test_successful_tool_response_preserves_failed_code_execution(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    root = f"/api/researches/{research['id']}/tasks"
    response = client.post(
        root, json=op(expected_version=research["version"], question="展示已执行分析")
    )
    task = response.json()
    value = {
        "status": "failed",
        "title": "生成描述图",
        "error": "Interactive view: Choose one primary view for this code run",
        "code": "PRIVATE_CODE",
        "inputs": {"raw": "PRIVATE_DATA"},
    }
    runtime.store.write(
        task["id"],
        task["generation"],
        "tool_completed",
        {"tool": "code.execute", "status": "ok", "error": None, "result_ref": "result:run"},
        artifact={
            "tool": "code.execute",
            "status": "ok",
            "result_ref": "result:run",
            "data": {"value": value},
        },
    )
    response = client.get(root + f"/{task['id']}/events")
    assert response.status_code == 200
    completed = next(event for event in response.json() if event["kind"] == "tool_completed")
    assert completed["data"]["status"] == "ok"
    assert completed["data"]["execution"] == {
        key: value[key] for key in ("status", "title", "error")
    }
    assert "PRIVATE_CODE" not in response.text and "PRIVATE_DATA" not in response.text
