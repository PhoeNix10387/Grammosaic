"""Real task-bound organization and delivery without extra scientific work."""

import asyncio
import json
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from grammosaic.assistant.tasks.session import initialize_turn, new_turn
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.assistant.workflows.tool_feedback import compact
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
from grammosaic.storage.workspace import MemoryRow, ResearchActivityRow, ResearchRecord, TaskRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import clients as clients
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


def test_update_is_atomic_idempotent_and_keeps_scientific_authority(tools):
    ctx = begin(tools)
    task = actual_turn(tools, ctx)
    before = tools.service.get(ctx.owner, ctx.research_id)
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
    from grammosaic.assistant.tasks.store import TaskStore
    from grammosaic.storage.workspace import EventRow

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
    assert source.title == "助手回复" and source.primary_activity_id == group["activity"]["id"]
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


def test_stopped_turn_cannot_reorganize(tools):
    ctx = begin(tools)
    actual_turn(tools, ctx)
    with tools.service.database.session() as session:
        session.get(TaskRow, ctx.task_id).status = "stopped"
        session.commit()
    outcome = tools.call(ctx, "workspace.activity.update", command(title="晚到").model_dump())
    assert outcome.status == "error"
    assert history(tools.service, ctx.owner, ctx.research_id).activities == []


@pytest.mark.parametrize("route", ["research", "read", "unscoped", "notice"])
def test_background_activity_edits_require_the_original_scope_and_an_open_handoff(
    action_lab, route,
):
    from grammosaic.assistant.tools.types import ToolFailure
    from tests.fixtures.assistant.actions import start, task
    from tests.fixtures.assistant.actions import tools as durable_tools

    lab = action_lab
    store = lab.runtime.store
    rid = lab.research["id"]
    source = start(lab, "只读结果。" if route == "read" else "整理共同样本活动，不要另算。")
    assert store.write(source["id"], 1, "progress", {}, status="running")
    if route != "unscoped":
        assert store.write(source["id"], 1, "request_scope", {
            "mode": "read" if route == "read" else "research",
            "target": "共同样本", "products": [], "forbid": ["compute"],
        })
    assert store.write(source["id"], 1, "result", {}, status="succeeded")
    with lab.service.database.session() as session:
        record = lab.service.owned(session, lab.owner, rid)
        parent = session.get(TaskRow, source["id"])
        if route == "notice":
            # A bounded delivery cannot gain edit rights from an earlier research request.
            parent.payload = {**parent.payload, "background_delivery": True}
        identity = lab.actions._continue(
            session, record, parent, lab.owner, "已有结果可读。",
            resources=parent.payload["resources"], continuation_reason="background_work",
        )
        session.commit()
    assert store.write(identity, 1, "progress", {}, status="running")
    durable, ctx = durable_tools(lab, task(lab, identity))
    try:
        durable.refresh_scope(ctx)
        assert durable.call(ctx, "workspace.activity.read", {}).status == "ok"
        args = command(title="原工作交付").model_dump()
        if route == "research":
            result = durable.call(ctx, "workspace.activity.update", args)
            assert result.status == "ok", result
            assert context_summary(lab.service, lab.owner, rid, identity)["primary_activity_id"]
        else:
            with pytest.raises(ToolFailure) as error:
                durable.call(ctx, "workspace.activity.update", args)
            assert error.value.code == "invalid_authorization"
            with pytest.raises(ToolFailure) as error:
                durable.call(ctx, "workspace.bag.remove", {"material_id": "not-authorized"})
            assert error.value.code == "invalid_authorization"
            assert history(lab.service, lab.owner, rid).activities == []
        with pytest.raises(ToolFailure) as error:
            durable.call(ctx, "code.execute", {"code": "pass", "language": "python"})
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
