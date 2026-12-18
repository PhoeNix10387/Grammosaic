"""Querying the workbench and giving new instructions never depend on usage totals."""

import pytest

from grammosaic.assistant.tasks import usage
from scripts.check.assistant_cost import read_tasks
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.mark.parametrize("action", ["start", "continue", "reply", "replace"])
def test_large_total_does_not_gate_any_research_command(clients, monkeypatch, action):
    client, other, _ = clients
    study = create(client)
    rid = study["id"]
    root = f"/api/researches/{rid}/tasks"
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    start = op(question="查阅原记录", expected_version=study["version"])
    initial = client.post(root, json=start)
    assert initial.status_code == 202
    task = initial.json()
    runtime.store.write(task["id"], task["generation"], "model_completed", {
        "call_id": "large",
        "metrics": {
            "codex_thread_id": "cli-thread", "codex_resumed": False,
            "codex_thread_usage": {
                "input_tokens": 12_000_000, "cached_input_tokens": 2_000_000, "output_tokens": 1,
            },
        },
    })
    runtime.store.write(
        task["id"], task["generation"], "error", {"message": "已中断"}, status="failed"
    )
    report = usage.ResearchUsage(runtime.store.database)
    assert report.total(rid) == (10_000_004, False)
    monkeypatch.setattr(
        usage.ResearchUsage, "total", lambda *args: pytest.fail("usage on hot path")
    )
    before = client.get(root)
    assert before.status_code == 200 and "X-Grammosaic-Assistant-Paused" not in before.headers
    assert other.get(root).status_code == 404
    assert other.post(root, json=start).status_code == 404
    assert client.post(root, json=start).json()["id"] == task["id"]
    assert client.get(root + "/" + task["id"] + "/events").is_success
    current = before.json()[0]
    if action == "start":
        url, body = root, op(question="再查一行", expected_version=study["version"])
    elif action == "replace":
        url = f"/api/researches/{rid}/messages/replace"
        body = op(event_id=current["editable_message"]["event_id"], text="只查第 116 行")
    else:
        url = f"{root}/{task['id']}/{action}"
        body = op(expected_version=current["version"])
        if action == "reply":
            body["reply"] = "继续查表"
    response = client.post(url, json=body)
    assert response.is_success, response.text
    assert response.json()["status"] == "queued"
    assert client.post(url, json=body).json()["id"] == response.json()["id"]


def test_cli_late_receipt_and_interrupted_dispatch_survive_restart(clients, monkeypatch):
    client, _, _ = clients
    study = create(client)
    rid = study["id"]
    root = f"/api/researches/{rid}/tasks"
    runtime = client.app.state.assistant
    store = runtime.store
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    first = client.post(root, json=op(question="第一项任务", expected_version=study["version"])).json()
    store.write(first["id"], first["generation"], "error", {"message": "已停止"}, status="failed")
    store.late_audit(first["id"], first["generation"], "model_completed", {
        "call_id": "with-receipt",
        "response": {"output": [{"text": "abandoned content"}]},
        "metrics": {
            "codex_thread_id": "first",
            "codex_resumed": False,
            "codex_thread_usage": {
                "input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 10,
            },
        },
    })
    second = client.post(root, json=op(question="第二项任务", expected_version=study["version"])).json()
    store.write(second["id"], second["generation"], "model_started", {
        "call_id": "without-receipt", "name": "research_step", "source": "surrogate",
        "input": [], "codex_thread_id": "first",
    })
    store.recover()
    report = usage.ResearchUsage(store.database)
    assert report.total(rid) == (100, True)
    assert "X-Grammosaic-Assistant-Paused" not in client.get(root).headers
    fresh = client.post(root, json=op(question="第三项任务", expected_version=study["version"]))
    assert fresh.status_code == 202 and fresh.json()["id"] != second["id"]
    current = fresh.json()
    store.write(current["id"], current["generation"], "model_completed", {
        "call_id": "after-restart",
        "metrics": {
            "codex_thread_id": "first", "codex_resumed": True,
            "codex_thread_usage": {
                "input_tokens": 140, "cached_input_tokens": 60, "output_tokens": 15,
            },
        },
    })
    assert report.total(rid) == (140, True)

    def read_current():
        unassigned = {}
        with store.database.session() as session:
            db = session.connection().connection.driver_connection
            tasks = read_tasks(db, [], unattributed=unassigned)
        return tasks[current["id"] + "/1"], unassigned

    stats, unassigned = read_current()
    assert stats["codex_weighted_tokens"] == 0
    assert unassigned[rid]["codex_weighted_tokens"] == 40
    store.late_audit(second["id"], second["generation"], "model_failed", {
        "call_id": "without-receipt", "metrics": {"codex_not_sent": True},
    })
    assert report.total(rid) == (140, False)
    stats, unassigned = read_current()
    assert stats["codex_weighted_tokens"] == 40 and not unassigned
    assert "X-Grammosaic-Assistant-Paused" not in client.get(root).headers
