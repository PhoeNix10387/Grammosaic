"""Persisted background delivery lifecycle, using only isolated study records."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from grammosaic.research import delegations as d
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import clients as clients
from tests.fixtures.workspace import op


@pytest.fixture
def outstanding(action_lab):
    f = action_lab
    value = d.start_research(
        f.service,
        f.owner,
        f.research["id"],
        d.StartResearchDelegation(**op(request="Describe this sample.")),
    )["delegations"][0]
    return f, f.actions, value, f.submitted


def saved(outstanding):
    f, actions, value, _ = outstanding
    with actions.database.session() as session:
        return deepcopy(d.find(session.get(ResearchRecord, f.research["id"]), value["id"]))


def test_background_resources_are_read_before_write_transaction(outstanding, monkeypatch):
    from grammosaic.research.objects import Operation

    f, actions, value, submitted = outstanding
    submitted.clear()
    d.control(f.service, f.owner, f.research["id"], value["id"], Operation(**op()))
    original = actions.tasks.resources
    reads = []

    def resources():
        with actions.database.session() as session:
            session.execute(text("PRAGMA busy_timeout=10"))
            session.execute(text("BEGIN IMMEDIATE"))
            session.commit()
        reads.append(True)
        return original()

    monkeypatch.setattr(actions.tasks, "resources", resources)
    d.control(f.service, f.owner, f.research["id"], value["id"], Operation(**op()), resume=True)
    assert reads == [True]
    assert len(submitted) == 1
    assert submitted[0]["resources"] == original()


@pytest.mark.parametrize("status, expected", [("succeeded", "active"), ("failed", "failed")])
def test_only_latest_delivery_task_can_finish_shared_request(outstanding, status, expected):
    f, actions, value, _ = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        d.put(record, {**value, "status": "delivering", "task_id": "latest"})
        stale = SimpleNamespace(
            id="older",
            research_id=record.id,
            payload={"delegation_id": value["id"], "error": "old failure"},
        )
        d.update_from_task(session, actions.research, stale, status)
        assert d.find(record, value["id"])["status"] == "delivering"
        latest = SimpleNamespace(
            id="latest",
            research_id=record.id,
            payload={"delegation_id": value["id"], "error": "Delivery unavailable"},
        )
        d.update_from_task(session, actions.research, latest, status)
        session.commit()
    assert saved(outstanding)["status"] == expected
    if status == "failed":
        assert saved(outstanding)["feedback"] == "Delivery unavailable"


@pytest.mark.parametrize("operation", ["stop", "resume"])
def test_delegation_controls_require_research_owner(outstanding, operation):
    f, _, value, submitted = outstanding
    response = f.b.post(
        f"/api/researches/{f.research['id']}/delegations/{value['id']}/{operation}",
        json=op(),
    )
    assert response.status_code == 404, response.text
    assert saved(outstanding)["status"] == value["status"]
    assert len(submitted) == 1


def test_resume_does_not_replace_delivery_waiting_for_user_answer(outstanding):
    from sqlalchemy import select

    from grammosaic.storage.workspace import TaskRow

    f, actions, value, submitted = outstanding
    task = submitted[0]
    assert actions.tasks.write(
        task["id"],
        task["generation"],
        "message",
        {"role": "assistant", "text": "Which coverage limitation should I explain first?"},
        status="waiting_for_input",
    )
    before = saved(outstanding)
    assert before["status"] == "needs_input" and before["task_id"] == task["id"]
    with actions.database.session() as session:
        original_ids = list(session.scalars(select(TaskRow.id)))
    response = f.a.post(
        f"/api/researches/{f.research['id']}/delegations/{value['id']}/resume",
        json=op(),
    )
    assert response.status_code == 409, response.text
    assert saved(outstanding) == before
    assert actions.tasks.get(f.owner, f.research["id"], task["id"])["status"] == "waiting_for_input"
    with actions.database.session() as session:
        assert list(session.scalars(select(TaskRow.id))) == original_ids
@pytest.mark.parametrize(
    "disposition,expected",
    [
        ("wait_background", "waiting"),
        ("blocked", "blocked"),
        ("wait_researcher", "needs_input"),
        ("answer", "active"),
        ("deliver", "active"),
    ],
)
def test_research_turn_disposition_does_not_complete_the_mandate(
    outstanding, disposition, expected
):
    f, actions, value, _ = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        d.put(
            record,
            {**value, "status": "delivering", "task_id": "current"},
        )
        row = SimpleNamespace(
            id="current",
            research_id=record.id,
            payload={
                "delegation_id": value["id"],
                "result": {"disposition": disposition, "text": "Actual current answer or obstacle"},
            },
        )
        d.update_from_task(session, actions.research, row, "succeeded")
        session.commit()
    assert saved(outstanding)["status"] == expected
    if disposition in {"blocked", "wait_researcher"}:
        assert saved(outstanding)["feedback"] == "Actual current answer or obstacle"
