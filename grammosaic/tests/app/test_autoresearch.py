"""Automatic research keeps one original authorization and frozen material scope."""

from copy import deepcopy

import pytest

from grammosaic.app.storage import ResearchRecord, TaskRow
from grammosaic.errors import ConflictError
from grammosaic.research import autoresearch as auto
from grammosaic.research import delegations as d
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.autoresearch import outstanding as outstanding  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401


def launch(outstanding, monkeypatch, **values):
    f, actions, plan, _, _ = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        record.payload = {**record.payload, "delegations": []}
        session.commit()
    submitted = []
    monkeypatch.setattr(actions.runtime, "submit", lambda *args: submitted.append(args))
    command = d.StartResearchDelegation(
        operation_id="research-operation-001",
        targets=[{"kind": "plan", "id": plan["id"]}],
        request="Explain the selected relationship and its limitations.",
    )
    result = d.start_research(actions.research, f.owner, f.research["id"], command)
    value = next(v for v in result["delegations"] if v["deliverable"] == "research")
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        auto.plan_saved(record, session.get(TaskRow, value["task_id"]), plan)
        value = d.find(record, value["id"])
        session.commit()
    return f, actions, command, value, submitted


def test_expert_correction_preserves_request_and_initial_materials(outstanding, monkeypatch):
    f, actions, _, value, _ = launch(outstanding, monkeypatch)
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        task = session.get(TaskRow, value["task_id"])
        materials = deepcopy(record.payload["materials"])
        materials[0]["name"] = "Expert correction"
        record.payload = {**record.payload, "materials": materials}
        assert auto.active_for_task(record, task)["initial_materials"] == value["initial_materials"]
        assert d.find(record, value["id"])["request"] == value["request"]
        d.put(record, {**value, "status": "stopped"})
        with pytest.raises(ConflictError):
            auto.finalize(record, task)


def test_real_prepare_entry_keeps_one_chain_and_stop_is_final(outstanding, monkeypatch):
    from grammosaic.app.storage import PreparationRow
    from grammosaic.research.objects import Operation, PrepareWorkspacePlan

    f, actions, _, value, submitted = launch(outstanding, monkeypatch)
    monkeypatch.setattr(actions.research.preparations.assets, "ready", lambda: object())
    monkeypatch.setattr(
        actions.research.preparations,
        "create_in_session",
        lambda *args, **kwargs: (deepcopy(f.payload), True),
    )
    monkeypatch.setattr(actions.research.preparations, "dispatch", lambda *args: None)
    with actions.database.session() as session:
        task = session.get(TaskRow, value["task_id"])
        task.status = "running"
        session.commit()
    plan = value["plan"]
    actions.research.prepare_plan(
        f.owner,
        f.research["id"],
        plan["id"],
        PrepareWorkspacePlan(operation_id="auto-prepare-entry", expected_version=plan["version"]),
        task_context={"task_id": value["task_id"], "generation": 1},
    )
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        task = session.get(TaskRow, value["task_id"])
        assert session.get(PreparationRow, f.payload["id"]).binding["delegation_id"] == value["id"]
        task.status = "succeeded"  # TaskStore commits this before updating the delegation.
        d.update_from_task(session, actions.research, task, "succeeded")
        assert d.find(record, value["id"])["status"] == "waiting"
        assert (
            len([v for v in record.payload["delegations"] if v["deliverable"] == "research"]) == 1
        )
        session.commit()
    d.feedback(actions.research, "preparation", f.payload["id"], 1)
    assert len(submitted) == 2
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        current = d.find(record, value["id"])
        assert current["task_id"] != value["task_id"]
        assert current["status"] == "delivering"
    d.control(
        actions.research,
        f.owner,
        f.research["id"],
        value["id"],
        Operation(operation_id="auto-stop-entry"),
    )
    d.feedback(actions.research, "preparation", f.payload["id"], 1)
    assert len(submitted) == 2
    with actions.database.session() as session:
        assert (
            d.find(session.get(ResearchRecord, f.research["id"]), value["id"])["status"]
            == "stopped"
        )


def test_reply_continues_original_scope_but_stopped_task_cannot_reopen(outstanding, monkeypatch):
    from grammosaic.assistant.tasks.store import TaskCommand
    from grammosaic.research.objects import Operation

    f, actions, _, value, _ = launch(outstanding, monkeypatch)
    assert actions.tasks.write(
        value["task_id"],
        1,
        "result",
        {"question": "Which interpretation should this research focus on?"},
        status="waiting_for_input",
    )
    before = actions.tasks.get(f.owner, f.research["id"], value["task_id"])
    reply = actions.tasks.command(
        f.owner,
        f.research["id"],
        "reply",
        TaskCommand(
            operation_id="auto-clarification-reply",
            expected_version=before["version"],
            reply="Use the association interpretation.",
        ),
        task_id=value["task_id"],
    )
    assert reply["delegation_id"] == value["id"]
    assert reply["generation"] == 2
    with actions.database.session() as session:
        current = d.find(session.get(ResearchRecord, f.research["id"]), value["id"])
        assert current["status"] == "delivering"
        assert current["request"] == value["request"]
        assert current["initial_materials"] == value["initial_materials"]
    d.control(
        actions.research,
        f.owner,
        f.research["id"],
        value["id"],
        Operation(operation_id="auto-stop-after-answer"),
    )
    stopped = actions.tasks.get(f.owner, f.research["id"], value["task_id"])
    with pytest.raises(ConflictError, match="不能重开旧任务"):
        actions.tasks.command(
            f.owner,
            f.research["id"],
            "continue",
            TaskCommand(operation_id="auto-reopen-old-task", expected_version=stopped["version"]),
            task_id=value["task_id"],
        )
