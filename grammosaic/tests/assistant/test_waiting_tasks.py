"""Exercise user controls through the real queue while a provider call is still open."""

import asyncio
import threading
import time

import pytest

from tests.fixtures.assistant.native import response
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def post(client, path, body):
    result = client.post(path, json=body)
    assert result.status_code in (200, 202), result.text
    return result.json()


def completed(client, path):
    deadline = time.monotonic() + 10
    while True:
        value = client.get(path).json()
        if value["status"] not in {"queued", "running"}:
            assert value["status"] == "succeeded", value.get("error")
            return value
        assert time.monotonic() < deadline, value["status"]
        time.sleep(0.02)


@pytest.fixture
def stalled(clients):
    a, b, _ = clients
    runtime = a.app.state.assistant
    ready, release = threading.Event(), threading.Event()
    calls = []

    class Client:
        client = on_progress = None
        activity_source = "surrogate"
        metered = True

        async def respond(self, **request):
            calls.append(str(request["input"]))
            self.on_progress("accepted")
            if len(calls) == 1:
                self.on_progress("retrying", "provider_connection")
                ready.set()
                try:
                    while not release.is_set():
                        await asyncio.sleep(0.01)
                    self.on_progress("resumed")
                    text = "Original comparison"
                except asyncio.CancelledError:
                    # The provider finishes in the cancellation race.
                    text = "Late obsolete comparison"
            elif "Independent question" in calls[-1]:
                text = "Independent answer"
            else:
                text = "Current answer"
            return response({"step": {"kind": "message", "text": text}}), {}

        async def close(self):
            pass

    runtime.client_factory = Client
    try:
        research = create(a)
        root = f"/api/researches/{research['id']}"
        request = op(question="Original question", expected_version=research["version"])
        first = post(a, root + "/tasks", request)
        assert ready.wait(10)
        assert post(a, root + "/tasks", request)["id"] == first["id"]
        path = root + "/tasks/" + first["id"]
        events = a.get(path + "/events").json()
        assert [e["data"] for e in events if e["kind"] == "model_progress"] == [
            {"state": "accepted"}, {"state": "retrying", "code": "provider_connection"},
        ]
        yield a, b, root, path, calls, release
    finally:
        release.set()
        runtime.close()


@pytest.mark.parametrize("cancel", ["question", "original"])
def test_stopping_one_attempt_keeps_the_other_and_a_separate_study_live(stalled, cancel):
    a, b, root, original, calls, release = stalled
    parent = a.get(original).json()
    body = op(question="Explain that table", parent_id=parent["id"],
              expected_version=a.get(root).json()["version"])
    child = post(a, root + "/tasks", body)
    assert child["interrupted_work"]["task_id"] == parent["id"]
    assert post(a, root + "/tasks", body)["id"] == child["id"]
    question = root + "/tasks/" + child["id"]
    sibling = create(b)
    other = f"/api/researches/{sibling['id']}/tasks"
    separate = post(
        b, other, op(question="Independent question", expected_version=sibling["version"])
    )
    assert completed(b, other + "/" + separate["id"])["result"]["text"] == "Independent answer"
    assert "Original question" not in calls[1]
    assert a.get(original).json()["status"] == "running"
    assert a.get(question).json()["status"] == "queued"
    stopped, remaining = (question, original) if cancel == "question" else (original, question)
    stop = op(expected_version=a.get(stopped).json()["version"])
    for _ in range(2):
        assert post(a, stopped + "/stop", stop)["status"] == "stopped"
    if cancel == "question":
        release.set()
    result = completed(a, remaining)
    expected = "Original comparison" if cancel == "question" else "Current answer"
    assert result["result"]["text"] == expected
    assert len(calls) == (2 if cancel == "question" else 3)
    assert a.get(stopped).json()["result"] is None
    assert not any(e["kind"] == "result" for e in a.get(stopped + "/events").json())
    assert sum(e["kind"] == "result" for e in a.get(remaining + "/events").json()) == 1


def test_rewrite_while_reconnecting_never_delivers_late_output(stalled):
    a, _, root, original, calls, _ = stalled
    message = next(e for e in a.get(original + "/events").json() if e["kind"] == "message")
    edit = op(event_id=message["id"], text="Revised question")
    revised = post(a, root + "/messages/replace", edit)
    assert post(a, root + "/messages/replace", edit)["id"] == revised["id"]
    assert a.get(original).status_code == 404
    path = root + "/tasks/" + revised["id"]
    assert completed(a, path)["result"]["text"] == "Current answer"
    assert len(calls) == 2 and "Revised question" in calls[-1]
    assert "Original question" not in calls[-1]
    assert "Late obsolete" not in str(a.get(root + "/tasks").json())
    assert sum(e["kind"] == "result" for e in a.get(path + "/events").json()) == 1
