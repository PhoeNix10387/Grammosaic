"""Real runtime, native tool loop and async sandbox over synthetic CSV only."""
# ruff: noqa: F401,F811

import hashlib
import json
import threading
from contextlib import ExitStack
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from grammosaic.app.http import create_app
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.research.code import read_artifact, read_run
from grammosaic.storage.workspace import ArtifactRow, CodeRunRow, EventRow, TaskRow
from tests.fixtures.workspace import clients, create


def native_call(name, arguments, call_id):
    return {
        "output": [
            {
                "type": "function_call",
                "name": name.replace(".", "__"),
                "arguments": json.dumps(arguments),
                "call_id": call_id,
            }
        ]
    }


def answer(text):
    return {
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text}],
            }
        ]
    }


def feedback(request, call_id):
    readings = []
    for item in request["input"]:
        if item.get("type") == "function_call_output":
            readings.append({"call_id": item["call_id"], "receipt": json.loads(item["output"])})
        elif item.get("role") == "user" and isinstance(item.get("content"), list):
            for part in item["content"]:
                text = part.get("text", "")
                if text.startswith('{"workbench_readings":'):
                    readings.extend(json.loads(text)["workbench_readings"])
    matching = [item["receipt"] for item in readings if item["call_id"] == call_id]
    assert len(matching) == 1, (call_id, [item["call_id"] for item in readings])
    value = matching[0]
    assert value["status"] == "ok", value
    return value["data"]["value"]


@pytest.mark.parametrize("pause", ["live", "auto", "exit", "registered", "notified", "closing"])
def test_real_background_code_native_tools_resume_original_request_once(
    clients, monkeypatch, pause
):
    from grammosaic.research import code

    client, _, config = clients
    research = create(client)
    runtime = client.app.state.assistant
    service = runtime.store.service
    owner = client.get("/api/auth/me").json()["id"]
    original = (
        "只运行一次短合成 Python：保存 CSV category,value 的 a,2；"
        "后台完成后读取原文件、保存工作台柱状图并解释，不拟合模型。"
    )
    table = "category,value\na,2\n"
    delivery_text = "已读取原合成 CSV 并保存图形：类别 a 的数值是 2；没有进行模型拟合。"
    shared = {}
    clients_created = []
    child_closed = threading.Event()
    stopped_at_boundary = threading.Event()
    restarted = ExitStack()

    class ScriptedNativeClient:
        client = None

        def __init__(self):
            self.turn = len(clients_created)
            assert self.turn < 2, "Unexpected extra assistant continuation"
            self.calls = 0
            clients_created.append(self)

        async def respond(self, **request):
            step = self.calls
            self.calls += 1
            if self.turn == 0:
                if step == 0:
                    result = native_call("tools", {"names": ["code.execute"]}, "discover-code")
                    result["request_scope"] = dict(
                        mode="research", target=original, products=["table", "figure"], forbid=[],
                    )
                elif step == 1:
                    result = native_call(
                        "code.execute",
                        {
                            "title": "Synthetic background CSV",
                            "language": "python",
                            "code": (
                                "from pathlib import Path\n"
                                "Path('outputs/synthetic.csv').write_text('category,value\\na,2\\n')\n"
                            ),
                            "background": pause != "auto",
                        },
                        "execute-once",
                    )
                elif step == 2:
                    receipt = feedback(request, "execute-once")
                    assert receipt["status"] in {"queued", "running"}, receipt
                    shared["receipt"] = receipt
                    result = native_call(
                        "finish",
                        {
                            "disposition": "wait_background",
                            "text": "短合成计算已提交后台。",
                            "report": None,
                        },
                        "wait-for-csv",
                    )
                else:
                    raise AssertionError("Unexpected extra source model call")
            else:
                run_id = shared["receipt"]["id"]
                if step == 0:
                    result = native_call(
                        "tools",
                        {"names": ["code.read", "code.artifact", "chart.save"]},
                        "discover-reads",
                    )
                elif step == 1:
                    result = native_call("code.read", {"run_id": run_id}, "read-saved-run")
                elif step == 2:
                    saved = feedback(request, "read-saved-run")
                    assert saved["id"] == run_id and saved["status"] == "succeeded"
                    assert [item["name"] for item in saved["artifacts"]] == ["synthetic.csv"]
                    result = native_call(
                        "code.artifact",
                        {"run_id": run_id, "name": "synthetic.csv"},
                        "read-original-csv",
                    )
                elif step == 3:
                    saved = feedback(request, "read-original-csv")
                    assert saved["run_id"] == run_id and saved["content"] == table
                    result = native_call(
                        "chart.save",
                        {
                            "run_id": run_id,
                            "title": "合成类别数值",
                            "primary": True,
                            "chart": {
                                "kind": "bar",
                                "source": {"artifact_name": "synthetic.csv"},
                                "x": "category",
                                "y": "value",
                            },
                        },
                        "save-native-chart",
                    )
                elif step == 4:
                    saved = feedback(request, "save-native-chart")
                    shared["chart"] = saved["artifact"]["name"]
                    assert saved["reference"]["run_id"] == run_id
                    result = native_call(
                        "finish",
                        {
                            "disposition": "deliver",
                            "text": delivery_text,
                            "report": None,
                        },
                        "deliver-chart",
                    )
                else:
                    raise AssertionError("Unexpected extra delivery model call")
            return result, {"source": "synthetic_native_response"}

        async def close(self):
            if self.turn == 1:
                child_closed.set()
                if pause == "closing":
                    raise ConnectionError("Lost connection closing the completed client")

    def restart():
        app = create_app(config, assistant_client_factory=ScriptedNativeClient)
        monkeypatch.setattr(app.state.assets, "warmup", lambda: None)
        restarted.enter_context(TestClient(app))
        return app.state.assistant

    def pause_here(*args, **kwargs):
        stopped_at_boundary.set()

    runtime.client_factory = ScriptedNativeClient
    source = runtime.store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id=uuid4().hex, expected_version=research["version"], question=original
        ),
    )
    # Hold all slots until the queued state and handoff are observed.
    submitted = []
    submit = service.numerical_executor.submit_run

    def track(*args):
        future = submit(*args)
        submitted.append(future)
        return future

    monkeypatch.setattr(service.numerical_executor, "submit_run", track)
    release_numerical = threading.Event()
    if pause == "auto":
        monkeypatch.setattr(code, "FOREGROUND_WAIT_SECONDS", 0.05)
    blockers = [
        submit(
            SimpleNamespace(
                id=str(i), research_id="other-study", background=False, assessment=None
            ),
            release_numerical.wait,
        )
        for i in range(service.numerical_executor.slots)
    ]
    try:
        # Run the actual foreground worker synchronously. Its background code
        # receipt returns before the numerical executor is released.
        runtime._execute(owner, research["id"], source)
        first = runtime.store.get(owner, research["id"], source["id"])
        assert first["status"] == "succeeded", json.dumps(
            runtime.store.events(owner, research["id"], source["id"]), ensure_ascii=False
        )
        run_id = shared["receipt"]["id"]
        visible = client.get(f"/api/researches/{research['id']}/code-runs/{run_id}")
        assert visible.status_code == 200 and visible.json()["status"] == "queued"
        with monkeypatch.context() as patch:
            if pause == "exit":
                patch.setattr(code, "_publish", pause_here)
            if pause == "registered":
                patch.setattr(service, "code_completed", pause_here)
            if pause == "notified":
                patch.setattr(runtime, "submit", pause_here)
            release_numerical.set()
            assert all(blocker.result(timeout=5) for blocker in blockers)
            # The delivery clock starts after the actual worker, including a
            # possible cold inventory of installed packages, has returned.
            assert len(submitted) == 1
            submitted[0].result(timeout=180)
            if pause in {"exit", "registered", "notified"}:
                assert stopped_at_boundary.wait(10)
                runtime.close()
                service.numerical_executor.shutdown()
                code.recover(service, shutting_down=True)
        if stopped_at_boundary.is_set():
            assert len(clients_created) == 1
            runtime = restart()
        assert child_closed.wait(15), "Background completion did not reach its real child turn"
        with runtime.lock:
            futures = list(runtime.active.values())
        for future in futures:
            future.result(timeout=10)
        if pause not in {"live", "auto"}:
            restarted.close()
            assert not restart().active
        with service.database.session() as session:
            tasks = list(
                session.scalars(select(TaskRow).where(TaskRow.research_id == research["id"]))
            )
            runs = list(
                session.scalars(select(CodeRunRow).where(CodeRunRow.research_id == research["id"]))
            )
            assert len(tasks) == 2 and len(runs) == 1
            child = next(row for row in tasks if row.id != source["id"])
            assert child.status == "succeeded"
            assert child.payload["parent_id"] == source["id"]
            assert child.payload["delegated_request"]["text"] == original
            assert child.payload["delegated_request"]["task_id"] == source["id"]
            assert child.payload["background_delivery"] is False
            assert child.payload["origin"] == "host_continuation"
            assert child.payload["result"]["disposition"] == "deliver"
            assert (
                child.payload["result"]["text"]
                == delivery_text
            )
            assert runs[0].payload["task_context"] == {
                "task_id": source["id"],
                "generation": source["generation"],
            }
            assert runs[0].payload["continuation_task_id"] == child.id
            events = list(
                session.scalars(
                    select(EventRow).join(TaskRow).where(TaskRow.research_id == research["id"])
                )
            )
            real_requests = [
                event
                for event in events
                if event.payload.get("data", {}).get("source") == "user_request"
            ]
            assert len(real_requests) == 1 and real_requests[0].payload["data"]["text"] == original
            child_messages = [
                event
                for event in events
                if event.task_id == child.id and event.payload.get("kind") == "message"
            ]
            assert all(
                event.payload["data"]["source"] == "host_continuation" for event in child_messages
            )
            assert [
                e.payload["kind"] for e in events
                if e.task_id == child.id and e.payload["kind"] in {"result", "error", "interrupted"}
            ] == ["result"]
            artifacts = list(
                session.scalars(
                    select(ArtifactRow).join(TaskRow).where(TaskRow.research_id == research["id"])
                )
            )
            assert (
                len([item for item in artifacts if item.payload.get("tool") == "code.execute"]) == 1
            )
            child_reads = {
                item.payload.get("tool") for item in artifacts if item.task_id == child.id
            }
            assert {"code.read", "code.artifact", "chart.save"} <= child_reads
        saved = read_run(service, owner, research["id"], run_id)
        assert saved.status == "succeeded" and saved.background
        assert saved.auto_background == (pause == "auto")
        path, _ = read_artifact(service, owner, research["id"], run_id, "synthetic.csv")
        assert path.read_text() == table
        assert saved.artifacts[0].sha256 == hashlib.sha256(table.encode()).hexdigest()
        assert [item.calls for item in clients_created] == [3, 5]
        chart = client.get(
            f"/api/researches/{research['id']}/code-runs/{run_id}/views/{shared['chart']}"
        )
        assert chart.status_code == 200, chart.text
        assert chart.json()["rows"] == [["a", "2"]]
    finally:
        release_numerical.set()
        restarted.close()
        runtime.close()
        service.numerical_executor.shutdown()


def test_saved_foreground_table_survives_lost_receipt_and_rejected_chart(clients, monkeypatch):
    """Lose the tool reply, resume from the original CSV and fix only the chart's field."""
    from grammosaic.assistant.tasks.store import TaskCommand
    from tests.fixtures.assistant.native import current_frame

    client, _, _ = clients
    research = create(client)
    owner, rid = client.get("/api/auth/me").json()["id"], research["id"]
    runtime = client.app.state.assistant
    store = runtime.store
    service = store.service
    table = "group,count\na,3\n"
    seen = {}
    calls = []

    class LostConnection(BaseException):
        pass

    def lose_receipt(task_id, generation, kind, data, **kwargs):
        if kind == "tool_completed" and data["tool"] == "code.execute":
            assert data["status"] == "ok"
            raise LostConnection
        return write(task_id, generation, kind, data, **kwargs)

    class Client:
        client = None

        async def respond(self, **request):
            step = len(calls)
            calls.append(step)
            if step == 0:
                call = native_call("tools", {"names": ["code.execute"]}, "open")
                call["request_scope"] = dict(
                    mode="research", target="Save counts and draw the chart",
                    products=["table", "figure"], forbid=[],
                )
            elif step == 1:
                call = native_call("code.execute", {
                    "title": "Saved table", "language": "python",
                    "code": f"open('outputs/sizes.csv', 'w').write({table!r})",
                }, "execute")
            elif step == 2:
                [recovered] = current_frame(request["input"])["completed_code_runs"]
                assert recovered["status"] == "succeeded"
                seen["run"] = recovered["read"]["arguments"]["run_id"]
                call = native_call("tools", {"names": ["code.artifact", "chart.save"]}, "reads")
            elif step == 3:
                call = native_call("code.artifact", {
                    "run_id": seen["run"], "name": "sizes.csv",
                }, "csv")
            elif step in (4, 5):
                if step == 4:
                    assert feedback(request, "csv")["content"] == table
                else:
                    # Only the plotting command should need repair.
                    assert "wrong" in json.dumps(request["input"])
                call = native_call("chart.save", {
                    "run_id": seen["run"], "title": "类别数量", "primary": True,
                    "chart": {
                        "kind": "bar", "source": {"artifact_name": "sizes.csv"},
                        "x": "group", "y": "wrong" if step == 4 else "count",
                    },
                }, f"chart-{step}")
            else:
                assert step == 6
                seen["chart"] = feedback(request, "chart-5")["artifact"]["name"]
                call = native_call(
                    "finish", {"disposition": "answer", "text": "a 组有 3 项。"}, "end"
                )
            return call, {}

        async def close(self):
            pass

    runtime.client_factory = Client
    row = store.command(owner, rid, "start", StartTask(
        operation_id=uuid4().hex, expected_version=research["version"],
        question="请只计算一次，保存分组表，然后制图并说明结果。",
    ))
    try:
        write = store.write
        with monkeypatch.context() as patch:
            patch.setattr(store, "write", lose_receipt)
            with pytest.raises(LostConnection):
                runtime._execute(owner, rid, row)
        assert store.recover() == []
        interrupted = store.get(owner, rid, row["id"])
        assert interrupted["status"] == "interrupted"
        resumed = store.command(owner, rid, "continue", TaskCommand(
            operation_id=uuid4().hex, expected_version=interrupted["version"],
        ), row["id"])
        runtime._execute(owner, rid, resumed)
        result = store.get(owner, rid, row["id"])
        assert result["status"] == "succeeded", result["error"]
        events = store.events(owner, rid, row["id"])
        assert [e["data"]["status"] for e in events if e["kind"] == "tool_completed"
                and e["data"]["tool"] == "chart.save"] == ["error", "ok"]
        assert len(calls) == 7
        assert sum(e["kind"] == "result" for e in events) == 1
        with service.database.session() as session:
            [run] = session.scalars(select(CodeRunRow).where(CodeRunRow.research_id == rid))
            assert run.id == seen["run"] and not run.payload["background"]
        original, _ = read_artifact(service, owner, rid, seen["run"], "sizes.csv")
        assert original.read_text() == table
        plot = client.get(f"/api/researches/{rid}/code-runs/{seen['run']}/views/{seen['chart']}")
        assert plot.status_code == 200 and plot.json()["rows"] == [["a", "3"]]
    finally:
        runtime.close()
        service.numerical_executor.shutdown()
