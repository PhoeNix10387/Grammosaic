"""Public visual-discussion boundary on owned saved results; no fit or provider calls."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.storage.workspace import ReceiptRecord
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


@pytest.fixture
def owned(saved_csv, clients):
    a, service, owner, rid, run, _ = saved_csv
    root = f"/api/researches/{rid}"
    return SimpleNamespace(
        a=a,
        b=clients[1],
        service=service,
        owner=owner,
        root=root,
        research=a.get(root).json(),
        run_id=run.id,
    )


def discussion(o, **changes):
    return {
        "kind": "code",
        "run_id": o.run_id,
        "artifact_name": "data.csv",
        "row_indices": [1],
        **changes,
    }


def start_body(o, **changes):
    return op(
        expected_version=o.research["version"],
        question="解释当时查看的原对比",
        references=[discussion(o, **changes)],
    )


def test_http_discussion_retains_owned_result_after_browsing_and_retry(owned, monkeypatch):
    o = owned
    runtime = o.a.app.state.assistant
    submitted = []
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args[-1]))
    root = f"/api/researches/{o.research['id']}"
    body = start_body(o)
    response = o.a.post(root + "/tasks", json=body)
    assert response.status_code == 202, response.text
    task = response.json()
    frozen = task["references"][0]
    assert frozen["request"]["run_id"] == o.run_id
    assert frozen["request"]["artifact_name"] == "data.csv"
    assert frozen["selection"]["row_indices"] == [1]
    assert frozen["selection"]["rows"] == [["A", "3", "g2"]]
    assert task["input"]["view"] == o.research["view"]
    assert o.a.get(root).json()["view"] == o.research["view"]

    view = deepcopy(o.research["view"])
    view.update(center="exploration")
    changed = o.a.put(root + "/view", json=op(expected_version=1, view=view))
    assert changed.status_code == 200, changed.text
    assert o.a.get(root + "/tasks/" + task["id"]).json() == task
    assert [entry["id"] for entry in o.a.get(root + "/tasks").json()] == [task["id"]]
    # Retrying the original request recovers its original freeze, even after browsing changes.
    assert o.a.post(root + "/tasks", json=body).json() == task
    assert len(runtime.store.list(o.owner, o.research["id"])) == 1
    assert submitted[0]["references"] == [frozen]
    assert o.b.get(root + "/tasks/" + task["id"]).status_code == 404


@pytest.mark.parametrize(
    "changes,status",
    [({"row_indices": [10000]}, 409), ({"row_indices": [-1]}, 422)],
)
def test_invalid_discussion_does_not_create_or_schedule_task(owned, monkeypatch, changes, status):
    o = owned
    runtime = o.a.app.state.assistant
    submitted = []
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args[-1]))
    body = start_body(o, **changes)
    root = f"/api/researches/{o.research['id']}/tasks"
    response = o.a.post(root, json=body)
    assert response.status_code == status, response.text
    assert o.a.get(root).json() == []
    assert submitted == []
    with o.service.database.session() as session:
        assert session.get(ReceiptRecord, (o.owner, body["operation_id"])) is None
    assert o.a.get(f"/api/researches/{o.research['id']}").json() == o.research


def test_discussion_start_checks_ownership_before_reading_or_creating_task(owned, monkeypatch):
    o = owned
    runtime = o.a.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *args: pytest.fail("No unauthorized task"))
    response = o.b.post(f"/api/researches/{o.research['id']}/tasks", json=start_body(o))
    assert response.status_code == 404, response.text
    assert runtime.store.list(o.owner, o.research["id"]) == []
