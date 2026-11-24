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
