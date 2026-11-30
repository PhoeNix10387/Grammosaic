"""Real task-bound organization and delivery without extra scientific work."""

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from grammosaic.app.storage import MemoryRow, ResearchActivityRow, ResearchRecord, TaskRow
from grammosaic.assistant.tasks.session import initialize_turn, new_turn
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.errors import NotFoundError, StaleVersionError
from grammosaic.research.activities import ActivitySourceRef
from grammosaic.research.activities import read as history
from grammosaic.research.activity_organization import (
    ActivityRead,
    ActivityUpdate,
    UpdateActivity,
    context_summary,
    read,
    update,
)
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def actual_turn(tools, ctx):
    with tools.service.database.session() as session:
        record = session.get(ResearchRecord, ctx.research_id)
        task = new_turn(session, record, owner=ctx.owner, question="核查共同样本", resources={})
        initialize_turn(
            session,
            record,
            task,
            source="user_request",
            message="核查共同样本，不拟合",
            operation_id=str(uuid4()),
        )
        task.status = "running"
        ctx.task_id, ctx.task_generation = task.id, task.generation
        session.commit()
    return {"task_id": ctx.task_id, "generation": ctx.task_generation}


def command(**kwargs):
    return UpdateActivity(operation_id=str(uuid4()), **kwargs)


@pytest.mark.parametrize("legacy_receipt", [False, True])
def test_edit_reads_and_updates_the_shared_activity_as_of_the_fork(tools, legacy_receipt):
    from grammosaic.app.storage import ArtifactRow, ReceiptRecord
    from grammosaic.assistant.tasks.store import StartTask, TaskStore
    from grammosaic.research.activities import SaveActivity, save

    ctx = begin(tools)
    service, owner, rid = tools.service, ctx.owner, ctx.research_id
    store = TaskStore(service, tools.config)

    def turn(question, **kwargs):
        row = store.command(owner, rid, "start", StartTask(
            operation_id=str(uuid4()), expected_version=service.get(owner, rid)["version"],
            question=question, **kwargs,
        ))
        store.write(row["id"], 1, "started", {}, status="running")
        return {"task_id": row["id"], "generation": 1}

    def view(task):
        return next(item for item in context_summary(service, owner, rid, task)["activities"]
                    if item["id"] == card)

    prefix = turn("Create test activity")
    card = update(service, owner, rid, command(title="Original", question="Shared"),
                  task_context=prefix)["activity"]["id"]
    original = turn("Change the title and question", parent_id=prefix["task_id"])
    rename = command(id=card, title="Old title", question="Old question")
    update(service, owner, rid, rename, task_context=original)
    if legacy_receipt:
        with service.database.session() as session:
            receipt = session.get(ReceiptRecord, (owner, rename.operation_id))
            receipt.result = {key: value for key, value in receipt.result.items() if key != "activity_edit"}
            session.add(ArtifactRow(task_id=original["task_id"], ref="original-rename", payload={
                "tool": "workspace.activity.update", "input": {"operation_id": rename.operation_id},
            }))
            session.commit()
    edited = turn("Keep the original title", edit_of_task_id=original["task_id"])
    assert (view(edited["task_id"])["title"], view(edited["task_id"])["question"]) == ("Original", "Shared")
    request = command(id=card, question="New question")
    result = update(service, owner, rid, request, task_context=edited)
    assert result["activity"]["title"] == "Original"
    assert result == update(service, owner, rid, request, task_context=edited)
    assert view(edited["task_id"])["question"] == "New question"
    assert view(original["task_id"])["question"] == "Old question"
    assert (view(None)["title"], view(None)["question"]) == ("Old title", "New question")

    save(service, owner, rid, SaveActivity(operation_id=str(uuid4()), id=card, title="Curated title"))
    assert view(edited["task_id"])["title"] == view(original["task_id"])["title"] == "Curated title"
    assert view(original["task_id"])["question"] == "Old question"


def test_update_is_atomic_idempotent_and_keeps_scientific_authority(tools):
    from grammosaic.assistant.tasks import reviewers
    from grammosaic.assistant.tasks.store import TaskStore

    ctx = begin(tools)
    task = actual_turn(tools, ctx)
    before = tools.service.get(ctx.owner, ctx.research_id)
    runtime = SimpleNamespace(store=TaskStore(tools.service, tools.config))
    review_before = reviewers.snapshot(runtime, ctx, include_evidence=False)
    body = command(title="样本支持核查", question="当前资料能回答什么")
    result = update(tools.service, ctx.owner, ctx.research_id, body, task_context=task)
    assert update(tools.service, ctx.owner, ctx.research_id, body, task_context=task) == result
    identity = result["activity"]["id"]
    with tools.service.database.session() as session:
        assert session.scalar(select(func.count()).select_from(MemoryRow)) == 0
    renamed = update(
        tools.service,
        ctx.owner,
        ctx.research_id,
        command(id=identity, title="资料支持与限制"),
        task_context=task,
    )
    assert renamed["activity"]["question"] == body.question
    assert tools.service.get(ctx.owner, ctx.research_id) == before
    assert reviewers.snapshot(runtime, ctx, include_evidence=False) == review_before
    summary = context_summary(tools.service, ctx.owner, ctx.research_id, ctx.task_id)
    assert summary["primary_activity_id"] == identity
    assert summary["activities"][0]["source_counts"]["message"] == 1
    with pytest.raises(NotFoundError):
        update(
            tools.service,
            ctx.owner,
            ctx.research_id,
            command(
                title="不存在的资料", sources=[ActivitySourceRef(kind="material", id="missing")]
            ),
            task_context=task,
        )
    with tools.service.database.session() as session:
        assert session.scalar(select(func.count()).select_from(ResearchActivityRow)) == 1
    with pytest.raises(StaleVersionError):
        update(
            tools.service,
            ctx.owner,
            ctx.research_id,
            command(title="晚到更新"),
            task_context={**task, "generation": 999},
        )


def test_relations_use_actual_science_and_nullable_edits_preserve_parent(tools):
    ctx = begin(tools)
    task = actual_turn(tools, ctx)
    first = update(
        tools.service, ctx.owner, ctx.research_id, command(title="样本核查"), task_context=task
    )["activity"]
    reason = compact(
        call(
            tools,
            ctx,
            "research.record.save",
            operation_id=str(uuid4()),
            record_type="reason",
            title="限制推断",
            summary="共同样本仅说明可分析范围",
            content="Coverage does not establish association.",
            basis="inference",
            targets=[{"kind": "task", "id": ctx.task_id}],
        ).model_dump(mode="json"),
    )
    second = update(
        tools.service,
        ctx.owner,
        ctx.research_id,
        command(
            title="修正阶段说明",
            parent={"id": first["id"]},
            current_turn="related",
            relations=[
                {
                    "target_id": first["id"],
                    "kind": "correction",
                    **reason["activity_relation_basis"],
                }
            ],
        ),
        task_context=task,
    )["activity"]
    changed = update(
        tools.service,
        ctx.owner,
        ctx.research_id,
        command(id=second["id"], title="修订说明", current_turn="none"),
        task_context=task,
    )["activity"]
    assert changed["parent_id"] == first["id"]
    assert changed["relations"] == second["relations"]
    detached = update(
        tools.service,
        ctx.owner,
        ctx.research_id,
        command(id=second["id"], parent={"id": None}, relations=[], current_turn="none"),
        task_context=task,
    )["activity"]
    assert detached["parent_id"] is None and detached["relations"] == []
    summary = context_summary(tools.service, ctx.owner, ctx.research_id, ctx.task_id)
    assert summary["primary_activity_id"] == first["id"]
    assert "Coverage does not" not in json.dumps(summary)
    assert any(
        item["id"] == reason["activity_source"]["id"]
        for group in summary["activities"]
        for item in group.get("key_records", [])
    )
    before = history(tools.service, ctx.owner, ctx.research_id).model_dump()
    with pytest.raises(NotFoundError):
        update(
            tools.service,
            ctx.owner,
            ctx.research_id,
            command(
                id=first["id"],
                title="不应保存",
                relations=[
                    {"target_id": second["id"], "kind": "progression", "record_id": "missing"}
                ],
            ),
            task_context=task,
        )
    assert history(tools.service, ctx.owner, ctx.research_id).model_dump() == before


def test_organization_reader_keeps_original_messages_on_demand(tools):
    ctx = begin(tools)
    task = actual_turn(tools, ctx)
    identity = update(
        tools.service, ctx.owner, ctx.research_id, command(title="核查"), task_context=task
    )["activity"]["id"]
    summary = read(
        tools.service,
        ctx.owner,
        ctx.research_id,
        ActivityRead(activity_id=identity),
        task_id=ctx.task_id,
    )
    assert "核查共同样本，不拟合" not in json.dumps(summary, ensure_ascii=False)
    sources = read(
        tools.service, ctx.owner, ctx.research_id, ActivityRead(activity_id=identity, sources=True)
    )
    message = next(item for item in sources["sources"] if item["ref"]["kind"] == "message")
    result = tools.call(ctx, "workspace.activity.source", message["ref"])
    assert result.status == "ok", result
    assert result.data["value"]["source"]["data"]["text"] == "核查共同样本，不拟合"


class Client:
    def __init__(self, *responses):
        self.responses = responses
        self.requests = []

    async def respond(self, **kwargs):
        self.requests.append(kwargs)
        assert len(self.requests) <= len(self.responses), "Unnecessary model request"
        return {"output": [self.responses[len(self.requests) - 1]]}, {}


def finish(**kwargs):
    return {
        "type": "function_call",
        "call_id": str(uuid4()),
        "name": "finish",
        "arguments": json.dumps(
            dict(disposition="answer", text="已核对当前资料，尚未拟合。", **kwargs)
        ),
    }


def test_finish_can_organize_and_deliver_in_one_response_without_scientific_writes(tools):
    ctx = begin(tools)
    actual_turn(tools, ctx)
    before = tools.service.get(ctx.owner, ctx.research_id)
    agent = ResearchAgent(
        tools,
        ctx,
        TaskRequirements(
            allowed_tools=["workspace.activity.update"],
            discoverable_tools=["workspace.activity.update"],
        ),
    )
    client = Client(
        finish(activity_update=ActivityUpdate(title="核对资料").model_dump(mode="json"))
    )
    result = asyncio.run(agent.run(client, {"memory_reader": "research.memory"}))
    assert result["disposition"] == "answer" and len(client.requests) == 1
    assert context_summary(tools.service, ctx.owner, ctx.research_id, ctx.task_id)[
        "primary_activity_id"
    ]
    assert tools.service.get(ctx.owner, ctx.research_id) == before


def test_actual_task_result_is_a_readable_assistant_delivery(tools):
    from grammosaic.app.storage import EventRow
    from grammosaic.assistant.tasks.store import TaskStore

    ctx = begin(tools)
    task = actual_turn(tools, ctx)
    group = update(
        tools.service, ctx.owner, ctx.research_id, command(title="本段交付"), task_context=task
    )
    store = TaskStore(tools.service, tools.config)
    assert store.write(
        ctx.task_id, ctx.task_generation, "result", {"text": "已完成本段核查"}, status="succeeded"
    )
    sources = history(tools.service, ctx.owner, ctx.research_id).sources
    with tools.service.database.session() as session:
        delivery = session.scalar(
            select(EventRow).where(
                EventRow.task_id == ctx.task_id, EventRow.payload["kind"].as_string() == "result"
            )
        )
        original = delivery.payload
        identity = str(delivery.id)
    source = next(
        item for item in sources if item.ref.kind == "message" and item.ref.id == identity
    )
    assert source.title == "助手交付" and source.primary_activity_id == group["activity"]["id"]
    result = tools.call(ctx, "workspace.activity.source", {"kind": "message", "id": identity})
    assert result.status == "ok", result
    returned = result.data["value"]["source"]
    assert returned["event_id"] == int(identity)
    assert returned["kind"] == original["kind"] and returned["at"] == original["at"]
    assert returned["data"]["text"] == original["data"]["text"]


def test_failed_optional_organization_preserves_answer_without_claiming_a_write(tools):
    ctx = begin(tools)
    actual_turn(tools, ctx)
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["workspace.activity.update"]))
    client = Client(
        finish(
            activity_update={"title": "核查", "sources": [{"kind": "material", "id": "missing"}]}
        ),
    )
    result = asyncio.run(agent.run(client, {"memory_reader": "research.memory"}))
    assert result["disposition"] == "answer" and len(client.requests) == 1
    assert history(tools.service, ctx.owner, ctx.research_id).activities == []


def test_stopped_turn_and_worker_cannot_reorganize(tools):
    ctx = begin(tools)
    actual_turn(tools, ctx)
    ctx.worker_scope = {"allowed_tools": ["workspace.activity.update"]}
    outcome = tools.call(ctx, "workspace.activity.update", command(title="子任务改写").model_dump())
    assert outcome.status == "error"
    ctx.worker_scope = None
    with tools.service.database.session() as session:
        session.get(TaskRow, ctx.task_id).status = "stopped"
        session.commit()
    outcome = tools.call(ctx, "workspace.activity.update", command(title="晚到").model_dump())
    assert outcome.status == "error"
    assert history(tools.service, ctx.owner, ctx.research_id).activities == []


def test_background_can_organize_original_work_without_gain_in_execution_authority(tools):
    from grammosaic.assistant.tasks.execution import DurableTools
    from grammosaic.assistant.tasks.store import TaskStore
    from grammosaic.assistant.tools.types import ToolFailure

    ctx = begin(tools)
    actual_turn(tools, ctx)
    with tools.service.database.session() as session:
        task = session.get(TaskRow, ctx.task_id)
        task.payload = {**task.payload, "background_delivery": True}
        session.commit()
    runtime = SimpleNamespace(
        store=TaskStore(tools.service, tools.config), config=tools.config, retrieval=None
    )
    durable = DurableTools(
        runtime,
        runtime.store.get(ctx.owner, ctx.research_id, ctx.task_id),
        ctx.task_generation,
        lambda *args, **kwargs: True,
    )
    try:
        result = durable.call(
            ctx, "workspace.activity.update", command(title="原工作交付").model_dump()
        )
        assert result.status == "ok", result
        assert context_summary(tools.service, ctx.owner, ctx.research_id, ctx.task_id)[
            "primary_activity_id"
        ]
        with pytest.raises(ToolFailure) as error:
            durable.call(ctx, "workspace.bag.remove", {"material_id": "not-authorized"})
        assert error.value.code == "invalid_authorization"
    finally:
        durable.close()


def test_finish_commits_valid_activity_metadata_without_self_relation(tools):
    from grammosaic.assistant.workflows.runner import Decision

    ctx = begin(tools)
    task = actual_turn(tools, ctx)
    activity = update(
        tools.service, ctx.owner, ctx.research_id, command(title="原活动"), task_context=task
    )["activity"]
    agent = ResearchAgent(tools, ctx)
    result = agent.apply(Decision.model_validate({"step": {
        "kind": "finish",
        "disposition": "answer",
        "text": "共同样本提供了对照。",
        "activity_update": {
            "id": activity["id"], "title": "共同样本对照",
            "relations": [{
                "target_id": activity["id"], "kind": "progression", "record_id": "unused",
            }],
        },
    }}))
    assert result["text"] == "共同样本提供了对照。"
    summary = context_summary(tools.service, ctx.owner, ctx.research_id, ctx.task_id)
    assert summary["activities"][0]["title"] == "共同样本对照"
