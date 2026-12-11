"""Persisted receipts gate new assistant turns while saved work remains readable."""

from grammosaic.assistant.tasks import usage
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_limit_rejects_new_turns_but_preserves_prior_receipt_and_readers(clients, monkeypatch):
    client, other, _ = clients
    study = create(client)
    rid = study["id"]
    root = f"/api/researches/{rid}/tasks"
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    monkeypatch.setattr(usage, "RESEARCH_TOKEN_LIMIT", 10)
    start = op(question="第一项任务", expected_version=study["version"])
    initial = client.post(root, json=start)
    assert initial.status_code == 202
    task = initial.json()
    runtime.store.write(task["id"], task["generation"], "model_completed", {
        "metrics": {"cache_miss_tokens": 6, "output_tokens": 1},
    })
    assert "X-Grammosaic-Assistant-Paused" not in client.get(root).headers
    runtime.store.write(task["id"], task["generation"], "model_completed", {
        "metrics": {
            "codex_thread_id": "cli-thread",
            "codex_resumed": False,
            "codex_thread_usage": {
                "input_tokens": 8,
                "cached_input_tokens": 2,
                "output_tokens": 1,
            },
        },
    })
    before = client.get(root)
    assert before.headers["X-Grammosaic-Assistant-Paused"] == "usage-limit"
    assert other.get(root).status_code == 404
    assert client.post(root, json=start).json()["id"] == task["id"]
    for url, body in [
        (root, op(question="为什么失败？", expected_version=study["version"])),
        (root + "/" + task["id"] + "/continue", op(expected_version=1)),
        (root + "/" + task["id"] + "/reply", op(expected_version=1, reply="继续")),
    ]:
        blocked = client.post(url, json=body)
        assert blocked.status_code == 409 and blocked.json()["code"] == "research_token_limit"
    assert client.get(root).json() == before.json()
    assert client.get(root + "/" + task["id"] + "/events").is_success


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
        "input": [],
    })
    store.recover()
    report = usage.ResearchUsage(store.database)
    report.provider = "codex"
    assert report.total(rid) == (100, True)
    assert client.get(root).headers["X-Grammosaic-Assistant-Paused"] == "usage-unavailable"
    refused = client.post(root, json=op(question="第三项任务", expected_version=study["version"]))
    assert refused.status_code == 409 and refused.json()["code"] == "research_usage_unavailable"
    store.late_audit(second["id"], second["generation"], "model_failed", {
        "call_id": "without-receipt", "metrics": {"codex_not_sent": True},
    })
    assert report.total(rid) == (100, False)
    assert "X-Grammosaic-Assistant-Paused" not in client.get(root).headers
