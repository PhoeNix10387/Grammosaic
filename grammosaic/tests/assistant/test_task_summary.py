"""Task lists preserve conversation delivery while immutable snapshots stay addressable."""

import json
from uuid import uuid4

import pytest

from grammosaic.app.research.contracts import CreateResearch
from grammosaic.app.storage import TaskRow
from grammosaic.assistant.tasks.store import StartTask, TaskOut, TaskStore, TaskSummary
from grammosaic.errors import NotFoundError
from grammosaic.research.objects import SaveWorkspacePlan
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_summary_keeps_delivery_and_reference_identity_without_execution_snapshots(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=uuid4().hex))
    plan = tools.service.save_plan(
        "alice", study["id"], SaveWorkspacePlan(operation_id=uuid4().hex, title="Original plan")
    )
    store = TaskStore(tools.service, tools.config)
    task = store.command(
        "alice", study["id"], "start",
        StartTask(
            operation_id=uuid4().hex, expected_version=study["version"],
            question="Explain this saved plan",
            references=[{"kind": "plan", "plan_id": plan["id"]}],
        ),
    )
    large = "private frozen scientific input " * 10000
    with tools.service.database.session() as session:
        row = session.get(TaskRow, task["id"])
        row.payload = {
            **row.payload,
            "input": {**row.payload["input"], "notes": large},
            "worker": {
                "title": "Independent reviewer", "parent_task_id": "parent",
                "review": {"retry_of": "prior-review", "subject": "report", "facts": large},
            },
            "reviewer_initial": {"summary": "A concern remains", "facts": large},
            "preparation_delivery_group": {"branches": [
                {"preparation_job_id": "ready", "generation": 2, "status": "ready"},
                {"preparation_job_id": "failed", "generation": 1, "status": "failed", "error": large},
            ]},
            "session_context": large,
            "result": {"text": "Original answer", "gaps": ["Unresolved source definition"]},
            "partial_sources": [],
        }
        session.commit()
    summary = TaskSummary.model_validate(store.list("alice", study["id"])[0])
    detail = TaskOut.model_validate(store.get("alice", study["id"], task["id"]))
    assert summary.preparation_members == detail.preparation_members
    assert [item.status for item in summary.preparation_members] == ["ready", "failed"]
    assert summary.result == detail.result
    assert summary.references[0].request == detail.references[0].request
    assert summary.references[0].label == "Original plan"
    assert summary.input_question == detail.input.question
    assert summary.worker["review"] == {"retry_of": "prior-review", "subject": "report"}
    assert summary.reviewer_initial == {"summary": "A concern remains"}
    assert detail.worker["review"]["facts"] == large
    assert detail.input.notes == large
    assert "private frozen" not in summary.model_dump_json()
    assert len(summary.model_dump_json()) < len(detail.model_dump_json()) / 10
    for key in ("input", "memory", "resources", "delegated_request"):
        assert key not in summary.model_dump()
    with pytest.raises(NotFoundError):
        store.list("bob", study["id"])
    # Both schemas must remain directly consumable by OpenAPI generation.
    assert "references" in json.dumps(TaskSummary.model_json_schema())


def test_deliveries_follow_the_actual_background_turn_and_latest_activity(tools):
    from grammosaic.app.storage import CodeRunRow, ReportRow
    from grammosaic.assistant.tasks.session import initialize_turn, new_turn
    from grammosaic.research.activities import SaveActivity, read, record_operation_sources, save
    from grammosaic.research.activity_organization import update

    store = TaskStore(tools.service, tools.config)
    study = tools.service.command("alice", "create", CreateResearch(operation_id=uuid4().hex))
    research_id = study["id"]
    first, revised = [
        save(
            tools.service, "alice", research_id,
            SaveActivity(operation_id=uuid4().hex, title=label),
        )
        for label in ("原格数比较", "二值建模")
    ]
    with store.database.session() as session:
        research = store.service.owned(session, "alice", research_id)
        original = new_turn(
            session, research, owner="alice", question="Fit", resources={},
            activity_id=first.id,
        )
        initiative = new_turn(
            session, research, owner="alice", question="Read another comparison", resources={},
            parent_id=original.id,
        )
        resumed = new_turn(
            session, research, owner="alice", question="Resume", resources={},
            parent_id=original.id, origin="host_continuation",
        )
        initialize_turn(
            session, research, resumed, source="host_continuation", message="已保存模型",
            continuation_from={
                "task_id": original.id, "generation": 1, "reason": "background_work",
            },
        )
        for run_id, name, title, task in [
            ("fit", "effects.view.json", "优势比", original),
            ("predictions", "probability.view.json", "预测概率", resumed),
        ]:
            session.add(CodeRunRow(
                id=run_id, operation_id=run_id, research_id=research_id,
                payload={
                    "title": title, "status": "succeeded",
                    ("execution_origin" if task is original else "task_context"): {
                        "task_id": task.id,
                    },
                    "artifacts": [{"name": name, "view": {"title": title}}],
                },
            ))
        for identity, publication in (("draft", "draft"), ("report", "published")):
            session.add(ReportRow(
                id=identity, research_id=research_id,
                payload={
                    "publication": publication, "title": identity, "source_task_id": resumed.id,
                },
            ))
        session.commit()
        original_id, resumed_id, initiative_id = original.id, resumed.id, initiative.id
    update(
        store.service, "alice", research_id,
        {
            "operation_id": uuid4().hex,
            "id": revised.id,
            "sources": [{"kind": "task", "id": original_id}],
        },
    )
    with store.database.session() as session:
        research = store.service.owned(session, "alice", research_id)
        record_operation_sources(
            session, research, operation_id="finished-by-resumed-turn",
            operation="execute_code", origin={"task_id": resumed_id},
            inputs=[], outputs=[], targets=[], outcome="succeeded",
        )
        session.commit()
    history = read(store.service, "alice", research_id, activity_id=revised.id)
    assert any(
        item.ref.kind == "operation"
        and item.task_id == resumed_id
        and item.primary_activity_id == revised.id
        for item in history.sources
    )

    summaries = {item["id"]: item for item in store.list("alice", research_id)}
    assert summaries[original_id]["primary_activity_id"] == revised.id
    assert summaries[resumed_id]["primary_activity_id"] == revised.id
    assert summaries[initiative_id]["primary_activity_id"] == revised.id
    assert summaries[initiative_id]["products"] == []
    assert {
        (value["target"]["id"], value["target"]["artifact_name"])
        for value in summaries[resumed_id]["products"]
    } == {
        ("fit", "effects.view.json"), ("predictions", "probability.view.json"), ("report", None),
    }
    assert store.get("alice", research_id, resumed_id, include_products=True)["products"] == (
        summaries[resumed_id]["products"]
    )


@pytest.mark.parametrize(("updates", "discussion_only"), [
    ([("analysis.model_comparison", "ok", False)], True),
    ([("research.record.save", "error", False)], True),
    ([("research.record.save", "ok", True), ("analysis.result", "ok", False)], False),
    ([("workspace.requirement.save", "ok", True)], False),
])
def test_delivery_reflects_committed_changes_in_this_generation(tools, updates, discussion_only):
    from grammosaic.assistant.tasks.session import new_turn
    from grammosaic.app.storage import ResearchRecord

    store = TaskStore(tools.service, tools.config)
    study = tools.service.command("alice", "create", CreateResearch(operation_id=uuid4().hex))
    with store.database.session() as session:
        task = new_turn(session, session.get(ResearchRecord, study["id"]), owner="alice",
                        question="Explain this original comparison", resources={})
        task.generation = 2
        task.payload = {**task.payload, "history_change_generation": 1}
        session.commit()
        identity = task.id
    for i, (name, status, changed) in enumerate(updates):
        ref = f"result:{i}"
        data = {"tool": name, "status": status, "result_ref": ref}
        assert store.write(identity, 2, "tool_completed", {**data, "workspace_changed": changed},
                           artifact={**data, "data": {}})
    assert store.write(identity, 2, "result", {"text": "The local contrast is different.",
                       "disposition": "answer"}, status="succeeded")
    returned = store.summaries("alice", study["id"], workbench=True)[0].result
    assert returned.discussion_only is discussion_only
