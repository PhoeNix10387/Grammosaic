"""Automatic research keeps one original authorization and frozen material scope."""

from copy import deepcopy

import pytest

from grammosaic.errors import ConflictError
from grammosaic.research import autoresearch as auto
from grammosaic.research import delegations as d
from grammosaic.storage.workspace import ResearchRecord, TaskRow
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.parallel_materials import adopt
from tests.fixtures.research_journey import journey as journey


def launch(journey, monkeypatch, **values):
    f = journey
    actions = f.a.app.state.actions
    selected = adopt(f, "grambank:Y1")
    submitted = []
    monkeypatch.setattr(actions.runtime, "submit", lambda *args: submitted.append(args))
    command = d.StartResearchDelegation(
        operation_id="research-operation-001",
        targets=[{"kind": "material", "id": selected["id"]}],
        request="Explain the selected relationship and its limitations.",
    )
    result = d.start_research(actions.research, f.owner, f.research["id"], command)
    [value] = result["delegations"]
    return f, actions, command, value, submitted


def test_expert_correction_preserves_request_and_initial_materials(journey, monkeypatch):
    f, actions, _, value, _ = launch(journey, monkeypatch)
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        task = session.get(TaskRow, value["task_id"])
        materials = deepcopy(record.payload["materials"])
        materials[0]["name"] = "Expert correction"
        record.payload = {**record.payload, "materials": materials}
        assert auto.active_for_task(record, task)["targets"] == value["targets"]
        assert task.payload["input"]["materials"][0]["name"] != "Expert correction"
        assert d.find(record, value["id"])["request"] == value["request"]
        d.put(record, {**value, "status": "stopped"})
        with pytest.raises(ConflictError):
            auto.finalize(record, task)


def test_reply_continues_original_scope_but_stopped_task_cannot_reopen(journey, monkeypatch):
    from grammosaic.assistant.tasks.store import TaskCommand
    from grammosaic.research.objects import Operation

    f, actions, _, value, _ = launch(journey, monkeypatch)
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
        assert current["targets"] == value["targets"]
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
