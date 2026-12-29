"""Visible work updates from the original journal, without exposing model internals."""

from concurrent.futures import Future
from copy import deepcopy

import pytest

from grammosaic.assistant.tools.contracts import ToolResult
from grammosaic.errors import NotFoundError
from grammosaic.storage.workspace import EventRow, ModelRequestRow, ResearchRecord
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_unsubmitted_start_has_distinct_version_error_and_safe_retry(clients, monkeypatch):
    client, _, _ = clients
    study = create(client)
    submitted = []
    queued = Future()

    def enqueue(*args):
        submitted.append(args[-1])
        return queued

    monkeypatch.setattr(client.app.state.assistant.turns, "submit", enqueue)
    path = f"/api/researches/{study['id']}/tasks"
    body = op(expected_version=study["version"] + 1, question="根据选中的资料比较")
    rejected = client.post(path, json=body)
    assert rejected.status_code == 409
    assert rejected.json()["code"] == "research_version_changed"
    assert not submitted and not client.get(path).json()

    body.update(expected_version=study["version"], question="只比较其中两个地区")
    started = client.post(path, json=body).json()
    assert client.post(path, json=body).json()["id"] == started["id"]
    assert len(client.get(path).json()) == 1
    queued.cancel()
    assert len(submitted) == 1
    assert submitted[0]["question"] == body["question"]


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


def test_request_archive_follows_event_lifecycle(clients, monkeypatch):
    from sqlalchemy import func, select

    client, _, _ = clients
    study = create(client)
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    task = client.post(
        f"/api/researches/{study['id']}/tasks",
        json=op(expected_version=study["version"], question="检查保存的输入"),
    ).json()
    store = runtime.store
    data = {"call_id": "test", "name": "read", "input": [{"text": "汉字"}],
            "tools": [], "schema": None}
    assert not store.write(task["id"], task["generation"] + 1, "model_started", data)
    with store.database.session() as session:
        assert session.scalar(select(func.count()).select_from(ModelRequestRow)) == 0
        owner = session.get(ResearchRecord, study["id"]).owner_id
        old = EventRow(task_id=task["id"], generation=task["generation"],
                       payload={"kind": "model_started", "data": data})
        session.add(old)
        session.commit()
        old_id = old.id
    assert store.model_request(owner, study["id"], task["id"], old_id) == data
    assert store.write(task["id"], task["generation"], "model_started", data)
    with store.database.session() as session:
        new_id = session.scalar(select(ModelRequestRow.event_id))
        session.delete(session.get(EventRow, new_id))
        session.rollback()
    assert store.model_request(owner, study["id"], task["id"], new_id) == data
    with store.database.session() as session:
        session.delete(session.get(EventRow, new_id))
        session.commit()
        assert session.get(ModelRequestRow, new_id) is None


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
        task_id, generation, "model_progress",
        {"state": "retrying", "code": "provider_overloaded", "diagnostic": "PRIVATE_INPUT"},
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
    runtime.store.write(
        task_id, generation, "tool_started", {"tool": "code.edit", "arguments": {
            "name": "analysis.py", "edits": [{"old_text": "PRIVATE_CODE", "new_text": ""}],
        }},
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
    retry = next(event for event in events if event["kind"] == "model_progress")
    assert retry["data"] == {"state": "retrying", "code": "provider_overloaded"}
    with runtime.store.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
        assert "input" not in session.get(EventRow, started["id"]).payload["data"]
        assert session.get(ModelRequestRow, started["id"]) is not None
    assert runtime.store.model_request(owner, research["id"], task_id, started["id"]) == {
        "name": "research_step", "input": "PRIVATE_INPUT", "source": "surrogate"
    }
    with pytest.raises(NotFoundError):
        runtime.store.model_request("another-owner", research["id"], task_id, started["id"])
    completed = next(event for event in events if event["kind"] == "model_completed")
    assert completed["data"] == {
        "metrics": {"latency_ms": 12},
    }
    assert "接下来检查实际覆盖" not in exposed.text
    later = client.get(url, params={"after": completed["id"]}).json()
    assert [event["kind"] for event in later] == ["tool_started", "tool_completed", "tool_started"]
    assert later[-1]["data"] == {"tool": "code.edit", "arguments": {"name": "analysis.py"}}
    assert client.get(root + f"/{task_id}").json()["result"] is None
    assert other.get(url).status_code == 404
    # Projection must not rewrite the original response or add a second stored message.
    with runtime.store.database.session() as session:
        stored = session.get(EventRow, completed["id"])
        assert stored.payload["data"]["response"] == saved


def test_long_reply_keeps_periodic_confirmations_and_exposes_only_a_writing_flag(
    clients, monkeypatch
):
    import asyncio
    from datetime import UTC, datetime, timedelta

    from grammosaic.assistant.tasks.execution import LoggedClient

    client, _, _ = clients
    study = create(client)
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    root = f"/api/researches/{study['id']}/tasks"
    task = client.post(root, json=op(expected_version=study["version"], question="查看资料")).json()
    key = task["id"], task["generation"]
    assert runtime.store.write(*key, "progress", {}, status="running")
    start = datetime.now(UTC)
    current = start
    monkeypatch.setattr("grammosaic.assistant.tasks.store.utc_now_iso", lambda: current.isoformat())

    class Reply:
        on_progress = None

        async def respond(self, **kwargs):
            nonlocal current
            for offset in (0, 1, 30, 60):
                current = start + timedelta(seconds=offset)
                self.on_progress("writing")
            self.on_progress("waiting")
            return {}, {}

    def emit(kind, data):
        return runtime.store.write(*key, kind, data)

    logged = LoggedClient(Reply(), emit, asyncio.Event())
    asyncio.run(logged.respond(name="research_step", input=[]))
    emit("model_progress", {"state": "responding", "writing": "PRIVATE", "delta": "PRIVATE"})
    events = client.get(f"{root}/{key[0]}/events").json()
    updates = [event["data"] for event in events if event["kind"] == "model_progress"]
    assert updates == [{"state": "responding", "writing": True}] * 3 + [
        {"state": "waiting"}, {"state": "responding"},
    ]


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
    stopped = client.post(task_url + "/stop", json=op(expected_version=task["version"]))
    assert stopped.status_code == 200, stopped.text
    assert not runtime.store.write(
        task["id"], task["generation"], "model_completed", {"response": raw}
    )
    response = client.get(task_url + "/events")
    assert response.status_code == 200, response.text
    assert "PRIVATE_SNIPPET" not in response.text
    assert "PRIVATE_PASSAGE" not in response.text
    assert [
        event["data"]["web_sources"] for event in response.json()
        if "web_sources" in event["data"]
    ] == [
        [{"title": "WALS Online", "url": "https://wals.info/", "scope": "search_snippet"}],
        [{"title": "Example Domain", "url": "https://example.com/", "scope": "title_only"}],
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


def test_unchanged_task_poll_skips_assembly_but_checks_owner(clients, monkeypatch):
    client, other, _ = clients
    research = create(client)
    url = f"/api/researches/{research['id']}/tasks"
    runtime = client.app.state.assistant
    calls = []
    original = runtime.store.summaries

    def counted(owner, research_id, **kwargs):
        calls.append(research_id)
        return original(owner, research_id, **kwargs)

    monkeypatch.setattr(runtime.store, "summaries", counted)
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    first = client.get(url)
    assert first.json() == []
    headers = {"If-None-Match": first.headers["ETag"]}
    for _ in range(3):
        unchanged = client.get(url, headers=headers)
        assert unchanged.status_code == 304 and not unchanged.content
    assert len(calls) == 1
    assert other.get(url, headers=headers).status_code == 404
    calls_before_workbench = len(calls)
    workbench = client.get(url, params={"view": "workbench"}, headers=headers)
    assert workbench.status_code == 200
    workbench_headers = {"If-None-Match": workbench.headers["ETag"]}
    assert workbench.headers["ETag"] != first.headers["ETag"]
    assert client.get(url, params={"view": "workbench"}, headers=workbench_headers).status_code == 304
    assert len(calls) == calls_before_workbench + 1
    task = client.post(url, json=op(expected_version=research["version"], question="测试刷新")).json()
    running = client.get(url, headers=headers)
    assert running.status_code == 200 and running.json()[0]["id"] == task["id"]
    assert running.headers["ETag"] != first.headers["ETag"]
    refreshed = client.get(url, params={"view": "workbench"}, headers=workbench_headers)
    assert refreshed.status_code == 200 and refreshed.json()[0]["id"] == task["id"]
    assert refreshed.headers["ETag"] != workbench.headers["ETag"]
    assert runtime.store.write(task["id"], task["generation"], "error", {"message": "测试结束"}, status="failed")
    finished = client.get(url, headers={"If-None-Match": running.headers["ETag"]})
    assert finished.status_code == 200 and finished.json()[0]["status"] == "failed"
    from grammosaic.assistant.tasks.store import TaskStore

    restarted = TaskStore(runtime.store.service, runtime.store.config)
    tag, rows = restarted.poll(
        client.get("/api/auth/me").json()["id"], research["id"], None, finished.headers["ETag"]
    )
    assert tag != finished.headers["ETag"] and rows[0].status == "failed"


def test_workbench_hides_live_disabled_worker_roles_but_keeps_saved_reviews(clients, monkeypatch):
    from grammosaic import policy

    client, _, _ = clients
    study = create(client)
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    monkeypatch.setattr(policy, "MULTI_AGENT_ENABLED", False)
    root = f"/api/researches/{study['id']}/tasks"
    parent = client.post(root, json=op(expected_version=study["version"], question="检查配对")).json()
    read_summaries = runtime.store.summaries

    def summaries(*args, **kwargs):
        rows = read_summaries(*args, **kwargs)
        return [*rows, rows[0].model_copy(update={
            "id": "retired-role", "status": "running", "worker": {"title": "分项分析"},
        }), rows[0].model_copy(update={
            "id": "saved-review", "status": "succeeded", "worker": {"title": "已完成审阅"},
        })]

    monkeypatch.setattr(runtime.store, "summaries", summaries)
    assert {row["id"] for row in client.get(root + "?view=workbench").json()} == {
        parent["id"], "saved-review",
    }
    assert {row["id"] for row in client.get(root).json()} == {
        parent["id"], "retired-role", "saved-review",
    }


def test_workbench_poll_lists_saved_scientific_files_during_the_turn(clients, monkeypatch):
    from grammosaic.research.code import CodeRun, _artifacts, _root
    from grammosaic.storage.workspace import CodeRunRow, ReportRow, TaskRow

    client, other, _ = clients
    study, foreign = create(client), create(client)
    root = f"/api/researches/{study['id']}"
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *_: None)
    task = client.post(
        root + "/tasks",
        json=op(expected_version=study["version"], question="比较两套分层的标准误"),
    ).json()
    task_id, generation = task["id"], task["generation"]
    assert runtime.store.write(task_id, generation, "progress", {}, status="running")
    workbench = root + "/tasks?view=workbench"
    first = client.get(workbench)
    assert first.json()[0]["products"] == []

    expected_table = "dataset,estimate,cluster_se\nSCCS247,0.12,0.09\n"
    with runtime.store.database.session() as session:
        for identity, research_id, status in [
            ("local", study["id"], "succeeded"),
            ("failed", study["id"], "failed"),
            ("foreign", foreign["id"], "succeeded"),
        ]:
            outputs = _root(runtime.store.service, research_id, identity) / "work" / "outputs"
            (outputs / "internal").mkdir(parents=True)
            (outputs / "gb058_区间比较.csv").write_text(expected_table)
            (outputs / "standard_error_test.png").write_bytes(b"test image")
            (outputs / "internal/partial.csv").write_text(expected_table)
            (outputs / "old.csv").write_text(expected_table)
            (outputs / "stdout.txt").write_text("a log")
            (outputs / "draft.html").write_text("<p>draft</p>")
            (outputs / "temporary.json").write_text("{}")
            (outputs / "empty.csv").touch()
            run = CodeRun(
                id=identity, research_id=research_id, status=status, operation_id=identity,
                title="区间比较", language="python", created_at="2026-12-09", code="print('done')",
            )
            run.artifacts = _artifacts(outputs.parent.parent, run)
            payload = {
                **run.model_dump(mode="json"),
                "task_context": {"task_id": task_id, "generation": generation},
                "artifact_replacements": {
                    "old.csv": {"run_id": identity, "name": "gb058_区间比较.csv"},
                },
            }
            session.add(CodeRunRow(
                id=identity, operation_id=identity, research_id=research_id, payload=payload,
            ))
        session.add(ReportRow(id="draft", research_id=study["id"], payload={
            "publication": "draft", "title": "Draft", "source_task_id": task_id,
        }))
        session.commit()

    headers = {"If-None-Match": first.headers["ETag"]}
    updated = client.get(workbench, headers=headers)
    assert updated.status_code == 200
    assert updated.headers["ETag"] != first.headers["ETag"]
    summary, = updated.json()
    assert summary["status"] == "running"
    assert summary["version"] == first.json()[0]["version"]
    links = {}
    for item in summary["products"]:
        target = item["target"]
        links[item["label"]] = (target["kind"], target["id"], target["artifact_name"])
    assert links == {
        "gb058 区间比较": ("code", "local", "gb058_区间比较.csv"),
        "standard error test": ("code", "local", "standard_error_test.png"),
    }
    path = root + "/code-runs/local/files/gb058_区间比较.csv"
    assert client.get(path).text == expected_table
    assert other.get(workbench, headers=headers).status_code == 404
    assert other.get(path).status_code == 404

    with runtime.store.database.session() as session:
        row = session.get(TaskRow, task_id)
        row.payload = {**row.payload, "withdrawn_from_generation": generation}
        session.commit()
    withdrawn = client.get(workbench, headers={"If-None-Match": updated.headers["ETag"]})
    assert withdrawn.status_code == 200 and withdrawn.json()[0]["products"] == []
    assert withdrawn.headers["ETag"] != updated.headers["ETag"]
