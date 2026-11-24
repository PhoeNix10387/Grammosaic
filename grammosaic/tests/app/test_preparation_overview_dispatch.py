"""Overview dispatch commits its preparation link before a worker can write."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from grammosaic.app.storage import PreparationRow, ResearchRecord, TaskRow
from grammosaic.research.delegations import begin, feedback
from grammosaic.research.objects import WorkspacePlan
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


@pytest.fixture
def dispatch(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    owner = client.get("/api/auth/me").json()["id"]
    preparations = client.app.state.preparations
    with preparations.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        plan = WorkspacePlan(id="original-plan", version=1, scope=None).model_dump(mode="json")
        record.payload = {**record.payload, "plans": [plan]}
        session.add(
            PreparationRow(
                id="ready-preparation",
                owner_id=owner,
                research_id=research["id"],
                status="ready",
                generation=1,
                binding={},
                payload={
                    "source_preparation_id": "original-source",
                    "preparation_id": "original-wide",
                    "input": {"research_version": research["version"]},
                    "overview_error": "previous submission failed",
                },
            )
        )
        session.flush()
        begin(
            session,
            record,
            plan,
            session.get(PreparationRow, "ready-preparation"),
            "preparation",
            deliverable="preparation_overview",
        )
        session.commit()
    submitted = []
    monkeypatch.setattr(
        preparations.research.actions.runtime, "submit", lambda *a: submitted.append(a)
    )
    return SimpleNamespace(
        preparations=preparations, research=research, owner=owner, submitted=submitted
    )


def test_worker_sees_committed_overview_link_and_can_write(dispatch, monkeypatch):
    d = dispatch

    def submit(owner, research_id, task):
        assert (owner, research_id) == (d.owner, d.research["id"])
        # Use a fresh connection just as the real worker does. The task command
        # and the preparation association must both have committed by now.
        with d.preparations.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            preparation = session.get(PreparationRow, "ready-preparation")
            assert preparation.payload["overview_task_id"] == task["id"]
            assert preparation.payload["overview_error"] is None
            row = session.get(TaskRow, task["id"])
            assert row.payload["preparation_overview"] == {
                "preparation_job_id": "ready-preparation",
                "expected_generation": 1,
                "source_preparation_id": "original-source",
                "preparation_id": "original-wide",
            }
            row.status = "running"
            session.commit()
        d.submitted.append(task)

    monkeypatch.setattr(d.preparations.research.actions.runtime, "submit", submit)
    feedback(d.preparations.research, "preparation", "ready-preparation", 1)
    assert len(d.submitted) == 1


def test_failed_command_rolls_back_task_and_preparation_link(dispatch, monkeypatch):
    from grammosaic.assistant.tasks import session as task_session

    d = dispatch
    initialize_turn = task_session.initialize_turn

    def fail_after_task_flush(session, research, row, *args, **kwargs):
        initialize_turn(session, research, row, *args, **kwargs)
        preparation = session.get(PreparationRow, "ready-preparation")
        assert preparation.payload["overview_task_id"] == row.id
        assert preparation.payload["overview_error"] is None
        assert session.get(TaskRow, row.id) is row
        raise RuntimeError("Cannot persist task event")

    monkeypatch.setattr(task_session, "initialize_turn", fail_after_task_flush)
    feedback(d.preparations.research, "preparation", "ready-preparation", 1)
    assert not d.submitted
    with d.preparations.database.session() as session:
        assert session.scalars(select(TaskRow)).all() == []
        preparation = session.get(PreparationRow, "ready-preparation")
        assert "overview_task_id" not in preparation.payload
        assert preparation.payload["overview_error"] == "previous submission failed"
        delegation = session.get(ResearchRecord, d.research["id"]).payload["delegations"][-1]
        assert delegation["status"] == "failed"
        assert delegation["preparation_job_id"] == "ready-preparation"
        assert delegation["waiting"] is None and delegation["task_id"] is None
        assert delegation["feedback"]


@pytest.mark.parametrize("change", ["stop", "new_generation", "delete"])
def test_ineligible_preparation_creates_no_task(dispatch, change):
    d = dispatch
    with d.preparations.database.session() as session:
        row = session.get(PreparationRow, "ready-preparation")
        if change == "stop":
            row.status = "stopped"
        elif change == "delete":
            session.delete(row)
        else:
            row.generation += 1
        session.commit()
    feedback(d.preparations.research, "preparation", "ready-preparation", 1)
    assert not d.submitted
    with d.preparations.database.session() as session:
        assert session.scalars(select(TaskRow)).all() == []


@pytest.mark.parametrize("outcome", ["mixed", "all_failed", "all_stopped", "stale_branch"])
def test_one_author_turn_for_preparations_registered_by_the_same_message(dispatch, outcome):
    from grammosaic.assistant.tasks.store import StartTask
    from grammosaic.research.delegations import find, put, update_from_task
    from grammosaic.research.preparation_delivery import dispatch as deliver_group
    from tests.fixtures.workspace import op

    d = dispatch
    actions = d.preparations.research.actions
    task = actions.tasks.command(
        d.owner,
        d.research["id"],
        "start",
        StartTask(**op(expected_version=d.research["version"], question="Describe the group.")),
    )
    with d.preparations.database.session() as session:
        record = session.get(ResearchRecord, d.research["id"])
        source = session.get(TaskRow, task["id"])
        source.status = "running"
        original = record.payload["delegations"][0]
        # The saved records use separate delegations, all linked to the
        # same original task and user message event.
        message = SimpleNamespace(
            text="Describe the group.", event_id=source.payload["user_message_event_id"]
        )
        original = put(
            record,
            {
                **original,
                "origin": "user_message",
                "request": message.text,
                "source_task_id": source.id,
                "message_event_id": message.event_id,
            },
        )
        siblings = []
        for identity in ("second-ready", "third-failed"):
            row = PreparationRow(
                id=identity,
                owner_id=d.owner,
                research_id=record.id,
                status="running",
                generation=1,
                binding={},
                payload={
                    "source_preparation_id": "source-" + identity,
                    "preparation_id": "wide-" + identity,
                },
            )
            session.add(row)
            siblings.append(
                begin(
                    session,
                    record,
                    original["plan"],
                    row,
                    "preparation",
                    source=source,
                    message=message,
                    deliverable="preparation_overview",
                )
            )
        session.commit()

    feedback(d.preparations.research, "preparation", "ready-preparation", 1)
    assert not d.submitted
    with d.preparations.database.session() as session:
        session.get(TaskRow, task["id"]).status = "succeeded"
        early_status = {"all_failed": "failed", "all_stopped": "stopped"}.get(outcome, "ready")
        for identity in ("ready-preparation", "second-ready"):
            row = session.get(PreparationRow, identity)
            row.status = early_status
            if early_status == "failed":
                row.payload = {**row.payload, "error": "Original preparation failed."}
        session.commit()
    feedback(d.preparations.research, "preparation", "second-ready", 1)
    deliver_group(d.preparations.research, d.owner, d.research["id"], task_id=task["id"])
    assert not d.submitted

    with d.preparations.database.session() as session:
        failed = session.get(PreparationRow, "third-failed")
        if outcome == "stale_branch":
            failed.generation = 2  # The replacement still runs; the old request must settle.
        elif outcome == "all_stopped":
            failed.status = "stopped"
        else:
            failed.status = "failed"
            failed.payload = {**failed.payload, "error": "Source asset unavailable."}
        session.commit()
    feedback(d.preparations.research, "preparation", "third-failed", 1)
    feedback(d.preparations.research, "preparation", "second-ready", 1)
    if outcome in {"all_failed", "all_stopped"}:
        assert not d.submitted
        with d.preparations.database.session() as session:
            record = session.get(ResearchRecord, d.research["id"])
            assert [find(record, value["id"])["status"] for value in [original, *siblings]] == [
                early_status,
                early_status,
                early_status,
            ]
            children = session.scalars(
                select(TaskRow).where(TaskRow.payload["parent_id"].as_string() == task["id"])
            ).all()
            if outcome == "all_stopped":
                assert not children
            else:
                (notice,) = children
                assert notice.status == "succeeded"
                assert "Source asset unavailable." in notice.payload["result"]["text"]
                assert notice.payload["result"]["text"].count("Original preparation failed.") == 2
        return
    assert len(d.submitted) == 1
    _, _, child = d.submitted[0]
    assert child["parent_id"] == task["id"]

    with d.preparations.database.session() as session:
        row = session.get(TaskRow, child["id"])
        record = session.get(ResearchRecord, d.research["id"])
        group = row.payload["preparation_delivery_group"]
        assert [target["preparation_job_id"] for target in group["targets"]] == [
            "ready-preparation",
            "second-ready",
        ]
        if outcome == "stale_branch":
            assert group["branches"][-1]["status"] == "stale"
            assert group["branches"][-1]["generation"] == 1
        else:
            assert group["branches"][-1]["error"] == "Source asset unavailable."
        for identity in ("ready-preparation", "second-ready"):
            assert session.get(PreparationRow, identity).payload["overview_task_id"] == row.id
        update_from_task(session, actions.research, row, "succeeded")
        assert [find(record, value["id"])["status"] for value in [original, *siblings]] == [
            "completed",
            "completed",
            "needs_input" if outcome == "stale_branch" else "failed",
        ]


@pytest.mark.parametrize("all_stopped", [False, True])
def test_ordinary_research_waits_for_all_registered_preparation_notices(dispatch, all_stopped):
    from grammosaic.research.delegations import find, put

    d = dispatch
    service = d.preparations.research
    with d.preparations.database.session() as session:
        record = session.get(ResearchRecord, d.research["id"])
        value = put(record, {**record.payload["delegations"][0], "deliverable": "research"})
        ready = session.get(PreparationRow, "ready-preparation")
        ready.binding = {**ready.binding, "preparation_overview_origin": "same-origin"}
        if all_stopped:
            ready.status = "stopped"
        session.add(
            PreparationRow(
                id="sibling-preparation",
                owner_id=d.owner,
                research_id=record.id,
                status="stopped" if all_stopped else "failed",
                generation=1,
                binding={
                    "delegation_id": value["id"],
                    "preparation_overview_origin": "same-origin",
                },
                payload={"error": "Original branch failure"},
            )
        )
        session.commit()

    # The sibling has already committed its state, but its callback has not yet
    # recorded the completion notice. Only the second callback may wake the author.
    feedback(service, "preparation", "ready-preparation", 1)
    assert not d.submitted
    feedback(service, "preparation", "sibling-preparation", 1)
    if all_stopped:
        assert not d.submitted
        with d.preparations.database.session() as session:
            for identity in ("ready-preparation", "sibling-preparation"):
                row = session.get(PreparationRow, identity)
                assert row.binding["background_notice"]["pending"] is False
        return
    assert len(d.submitted) == 1
    _, _, task = d.submitted[0]
    assert "ready-preparation" in task["question"]
    assert "sibling-preparation" in task["question"]
    assert "Original branch failure" in task["question"]
    with d.preparations.database.session() as session:
        record = session.get(ResearchRecord, d.research["id"])
        assert find(record, value["id"])["task_id"] == task["id"]
        for identity in ("ready-preparation", "sibling-preparation"):
            assert session.get(PreparationRow, identity).binding["background_notice"] == {
                "delegation_id": value["id"],
                "generation": 1,
                "pending": False,
                "delivered_task_id": task["id"],
            }
