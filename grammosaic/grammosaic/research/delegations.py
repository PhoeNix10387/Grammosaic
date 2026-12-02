"""An outstanding delivery links an original request to its actual background work.

Stored with the research; existing tasks and numerical queues do the work.
"""

import logging
from typing import Literal
from uuid import uuid4

from pydantic import ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema
from sqlalchemy import select, text

from grammosaic.app.storage import (
    EventRow,
    PreparationRow,
    RelationshipJobRow,
    ResearchRecord,
    TaskRow,
)
from grammosaic.errors import (
    ConflictError,
    InvalidAuthorizationError,
    NotFoundError,
    StaleVersionError,
)
from grammosaic.platform.contracts import Model
from grammosaic.platform.time import utc_now
from grammosaic.research.materials import same_plan_materials
from grammosaic.research.objects import (
    Material,
    Operation,
    ResearchTarget,
    ResultDiscussion,
    WorkspacePlan,
)
from grammosaic.research.shelf_delivery import ShelfDeliveryItem, ShelfRequest, new_item

log = logging.getLogger(__name__)


class BackgroundWork(Model):
    kind: Literal["preparation", "input", "run"]
    id: str
    generation: int = Field(ge=1)


class ResearchDelegation(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    id: str
    request: str
    origin: Literal["user_message", "user_action"]
    message_event_id: int | None = None
    source_task_id: str | None = None
    task_id: str | None = None
    plan: WorkspacePlan | None = None
    targets: list[ResearchTarget] = Field(default_factory=list)
    comparison_plan: WorkspacePlan | None = None
    comparison_alternatives: list[WorkspacePlan] = Field(default_factory=list)
    comparison_results: list[ResultDiscussion] = Field(default_factory=list)
    comparison_delivery: SkipJsonSchema[dict | None] = Field(default=None, exclude=True)
    deliverable: Literal["research", "preparation_overview", "analysis_result", "model_comparison"]
    initial_materials: list[Material] = Field(default_factory=list)
    shelf_delivery: list[ShelfDeliveryItem] = Field(default_factory=list)
    status: Literal[
        "active",
        "waiting",
        "delivering",
        "needs_input",
        "completed",
        "failed",
        "stopped",
        "interrupted",
    ]
    waiting: BackgroundWork | None = None
    preparation_job_id: str | None = None
    feedback: str | None = None
    result: ResultDiscussion | None = None
    created_at: str
    updated_at: str


class StartResearchDelegation(Operation):
    request: str = Field(default="", max_length=20000)
    targets: list[ResearchTarget] = Field(default_factory=list)
    shelf_materials: list[ShelfRequest] = Field(default_factory=list)


def stamp():
    return utc_now().isoformat()


def find(record, identity):
    value = next((v for v in record.payload.get("delegations", []) if v["id"] == identity), None)
    if value is None:
        raise NotFoundError("未找到这项研究委托。")
    return value


def put(record, value):
    value = {**value, "updated_at": stamp()}
    items = list(record.payload.get("delegations", []))
    index = next((i for i, v in enumerate(items) if v["id"] == value["id"]), None)
    if index is None:
        items.append(value)
    else:
        items[index] = value
    record.payload = {**record.payload, "delegations": items}
    record.updated_at = value["updated_at"]
    return value


def task_request(session, task):
    """Read a real input boundary; host-authored questions are not user quotations."""
    from grammosaic.app.research.user_messages import bound_user_message

    try:
        if message := bound_user_message(session, task):
            return message.text, "user_message", message.event_id
    except ConflictError as error:
        raise InvalidAuthorizationError(str(error)) from error
    # A same-task retry may have no new user message. The original creation
    # action is still bound to its first-generation event and frozen request.
    original = task.payload.get("request", {})
    question = original.get("question")
    if (
        task.payload.get("origin") == "initial_question"
        and original.get("origin") == "initial_question"
        and isinstance(question, str)
        and question.strip()
    ):
        event = session.scalar(
            select(EventRow).where(
                EventRow.task_id == task.id,
                EventRow.generation == 1,
                EventRow.payload["kind"].as_string() == "message",
                EventRow.payload["data"]["source"].as_string() == "initial_question",
                EventRow.payload["data"]["role"].as_string() == "user",
                EventRow.payload["data"]["text"].as_string() == question,
            )
        )
        if event is not None:
            return question, "user_action", event.id
    raise InvalidAuthorizationError("没有匹配的真实研究输入，不能将助手归纳登记为用户委托。")


def start_research(service, owner, research_id, command, *, task_context=None):
    """Start ordinary research through the maintained task queue, with no required plan."""
    from grammosaic.app.storage import ReceiptRecord
    from grammosaic.research.choices import validate_targets
    from grammosaic.research.operation_receipts import read_receipt, request_digest
    from grammosaic.research.workspace import output

    payload = command.model_dump(mode="json")
    if not payload["shelf_materials"]:
        payload.pop("shelf_materials")
    digest = request_digest("start_research", research_id, None, payload)
    task_id = None
    with service.database.session() as session:
        service.owned(session, owner, research_id)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
    resources = service.actions.tasks.resources() if task_context is None else None
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        source = service.check_task(session, research_id, task_context)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        validate_targets(record, command.targets)
        if source and source.payload.get("delegation_id"):
            value = find(record, source.payload["delegation_id"])
            if value["task_id"] != source.id or value["status"] not in {
                "active",
                "delivering",
                "waiting",
            }:
                raise StaleVersionError("原委托已暂停、结束或接续到新任务。")
            if command.shelf_materials:
                raise ConflictError("请在原委托中更新材料交付要求。")
            # An explicit tool call within original research must not replace its request.
        else:
            if any(
                d["status"] not in {"completed", "stopped"}
                for d in record.payload.get("delegations", [])
            ):
                raise ConflictError("已有未完成的研究委托，请继续或停止原委托。")
            request, origin, event_id = (
                task_request(session, source)
                if source
                else (command.request.strip() or record.payload["question"], "user_action", None)
            )
            if not request.strip():
                raise ConflictError("请先说明这项研究希望完成什么。")
            value = ResearchDelegation(
                id=str(uuid4()),
                request=request,
                origin=origin,
                message_event_id=event_id,
                source_task_id=source.id if source else None,
                task_id=source.id if source else None,
                targets=command.targets,
                shelf_delivery=[
                    new_item(item, request, event_id)
                    for item in {
                        (item.label, item.material_kind, item.excerpt): item
                        for item in command.shelf_materials
                    }.values()
                ],
                deliverable="research",
                status="active",
                feedback="已开始研究，后续工作沿原委托接续。",
                created_at=stamp(),
                updated_at=stamp(),
            ).model_dump(mode="json")
            put(record, value)
            if source is not None:
                source.payload = {
                    **source.payload,
                    "delegation_id": value["id"],
                    "background_delivery": False,
                }
            else:
                task_id = service.actions._continue(
                    session,
                    record,
                    None,
                    owner,
                    request,
                    resources=resources,
                    delegation=value,
                )
                current = find(record, value["id"])
                put(record, {**current, "source_task_id": task_id})
        result = output(record)
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=result,
            )
        )
        session.commit()
    if task_id:
        service.actions.runtime.submit(
            owner, research_id, service.actions.tasks.get(owner, research_id, task_id)
        )
    return result


def begin(session, record, plan, job, kind, *, source=None, message=None, deliverable):
    """Called inside the original start transaction, before queue dispatch."""
    automatic = (
        find(record, source.payload["delegation_id"])
        if source is not None and source.payload.get("delegation_id")
        else None
    )
    automatic = automatic if automatic and automatic["deliverable"] == "research" else None
    if automatic is not None:
        if automatic["task_id"] != source.id or automatic["status"] not in {
            "waiting",
            "delivering",
            "active",
        }:
            raise StaleVersionError("原研究委托已暂停或结束。")
        job.binding = {**job.binding, "delegation_id": automatic["id"]}
        if kind == "preparation" and deliverable == "preparation_overview":
            job.binding = {
                **job.binding,
                "preparation_overview_origin": f"{source.id}:{source.generation}",
            }
        return put(
            record,
            {
                **automatic,
                "plan": plan if plan is not None else automatic["plan"],
                "result": None,
                "targets": list(
                    {
                        (target["kind"], target["id"]): target
                        for target in [
                            *automatic.get("targets", []),
                            *([{"kind": "plan", "id": plan["id"]}] if plan is not None else []),
                        ]
                    }.values()
                ),
                "comparison_plan": None,
                "comparison_alternatives": [],
                "comparison_results": [],
                "comparison_delivery": None,
                "status": "waiting",
                "waiting": dict(kind=kind, id=job.id, generation=job.generation),
                "preparation_job_id": job.id
                if kind == "preparation"
                else automatic["preparation_job_id"],
                "feedback": "等待后台研究工作。",
            },
        )
    request = (
        message.text
        if message
        else (
            "准备此方案的资料并概述覆盖与缺失。"
            if deliverable == "preparation_overview"
            else "在共同样本上拟合各方案并比较原结果。"
            if deliverable == "model_comparison"
            else "按此方案完成分析并说明结果。"
        )
    )
    value = ResearchDelegation(
        id=str(uuid4()),
        request=request,
        origin="user_message" if message else "user_action",
        message_event_id=message.event_id if message else None,
        source_task_id=source.id if source else None,
        plan=plan,
        targets=[ResearchTarget(kind="plan", id=plan["id"])] if plan is not None else [],
        deliverable=deliverable,
        status="waiting",
        waiting=BackgroundWork(kind=kind, id=job.id, generation=job.generation),
        preparation_job_id=job.id if kind == "preparation" else None,
        feedback="等待资料准备。" if kind == "preparation" else "等待模型输入与分析结果。",
        created_at=stamp(),
        updated_at=stamp(),
    ).model_dump(mode="json")
    job.binding = {**job.binding, "delegation_id": value["id"]}
    if source is not None:
        source.payload = {**source.payload, "delegation_id": value["id"]}
    return put(record, value)


def begin_comparison(session, record, plans, job, *, source=None, message=None):
    value = begin(
        session,
        record,
        plans[0],
        job,
        "preparation",
        source=source,
        message=message,
        deliverable="model_comparison",
    )
    return put(
        record,
        {
            **value,
            "comparison_plan": plans[1],
            "comparison_alternatives": plans[2:],
            "targets": list(
                {
                    (target["kind"], target["id"]): target
                    for target in [
                        *value["targets"],
                        *[{"kind": "plan", "id": plan["id"]} for plan in plans[1:]],
                    ]
                }.values()
            ),
        },
    )


def advance(session, record, source_job, next_job):
    identity = source_job.binding.get("delegation_id")
    if identity is None:
        return
    value = find(record, identity)
    broad = value["deliverable"] == "research"
    # A failed assistant turn does not revoke already registered background work.
    # Explicit stops and scientific direction changes still prevent chaining.
    statuses = {"waiting", "active", "delivering", "failed"} if broad else {"waiting"}
    original = (next_job.binding.get("plan") or {}).get("workspace_plan") if broad else None
    direction = {**value, "plan": original, "comparison_plan": None} if original else value
    if value["status"] not in statuses or not same_direction(record, direction):
        raise StaleVersionError("原委托已停止或方案方向已改变，不能接续执行。")
    next_job.binding = {**next_job.binding, "delegation_id": identity}
    if value["deliverable"] == "model_comparison":
        return
    put(
        record,
        {
            **value,
            "waiting": dict(kind=next_job.kind, id=next_job.id, generation=next_job.generation),
            "feedback": "资料已准备，等待模型输入。"
            if next_job.kind == "input"
            else "模型输入已保存，等待分析结果。",
        },
    )


def same_direction(record, value):
    if value.get("comparison_plan"):
        return all(
            same_direction(record, {"plan": plan})
            for plan in (
                value["plan"], value["comparison_plan"], *value.get("comparison_alternatives", [])
            )
        )
    original = value.get("plan")
    if original is None:
        return value.get("deliverable") == "research" or (
            value.get("deliverable") == "analysis_result"
            and value.get("origin") == "user_message"
            and value.get("source_task_id") is not None
        )
    current = next((p for p in record.payload["plans"] if p["id"] == original["id"]), None)
    return (
        current is not None
        and all(current[key] == original[key] for key in ("question", "objective", "definition"))
        and same_plan_materials(current, original)
    )


def queue_delivery(service, session, record, value, *, resources):
    """Resume original work through the existing assistant queue."""
    research = value["deliverable"] == "research"
    source_id = value["task_id"] if research else value["source_task_id"]
    source = session.get(TaskRow, source_id) if source_id else None
    task_id = service.actions._continue(
        session,
        record,
        source,
        record.owner_id,
        (
            value["request"] + "\n" + (value.get("feedback") or "") + " 请继续原研究。"
            if research
            else value["feedback"] + " 请按原委托完成尚未交付的说明，使用原保存产物。"
        ),
        resources=resources,
        delegation=value,
    )
    if value.get("comparison_delivery"):
        task = session.get(TaskRow, task_id)
        task.payload = {**task.payload, "comparison_delivery": value["comparison_delivery"]}
    return task_id


def _feedback_context(session, kind, identity, generation):
    row = session.get(PreparationRow if kind == "preparation" else RelationshipJobRow, identity)
    if row is None or row.generation != generation or not row.binding.get("delegation_id"):
        return None
    record = session.get(ResearchRecord, row.research_id)
    value = find(record, row.binding["delegation_id"])
    comparison = value["deliverable"] == "model_comparison"
    if (
        value["status"] != "waiting"
        or (
            not comparison
            and value["waiting"] != dict(kind=kind, id=identity, generation=generation)
        )
        or row.status in {"queued", "running"}
    ):
        return None
    return row, record, value, comparison


def feedback(service, kind, identity, generation):
    """Called after the original worker commits. Repeated/late callbacks are inert."""
    task_id = None
    # Broad research uses durable per-work notices, not the last waiting pointer.
    from grammosaic.research.background_work import deliver, mark

    broad = False
    preparation_group = None
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        row = session.get(PreparationRow if kind == "preparation" else RelationshipJobRow, identity)
        if row is not None and row.binding.get("delegation_id"):
            record = session.get(ResearchRecord, row.research_id)
            value = find(record, row.binding["delegation_id"])
            if kind == "preparation":
                from grammosaic.research.preparation_delivery import key

                if row.generation == generation or (
                    value.get("waiting") or {}
                ).get("generation") == generation:
                    preparation_group = key(value)
                if preparation_group:
                    owner, research_id = record.owner_id, record.id
            broad = row.generation == generation and value["deliverable"] == "research"
            if broad:
                if row.status not in {"queued", "running"} and value["status"] not in {
                    "completed",
                    "stopped",
                }:
                    group_parent = (
                        session.get(PreparationRow, value["preparation_job_id"])
                        if value.get("comparison_alternatives")
                        else None
                    )
                    group_inputs = (
                        group_parent.payload.get("comparison_input_job_ids", [])
                        if group_parent else []
                    )
                    grouped = group_parent is not None and (
                        (kind == "preparation" and row.id == group_parent.id)
                        or (kind == "input" and row.id in group_inputs)
                        or (kind == "run" and row.payload.get("input_job_id") in group_inputs)
                    )
                    if grouped:
                        from grammosaic.research.comparison_delivery import common_delivery

                        delivery = common_delivery(session, value)
                        branches = delivery["branches"]
                        if all(b["status"] != "pending" for b in branches) and mark(
                            group_parent, value["id"]
                        ):
                            put(
                                record,
                                {
                                    **value,
                                    "comparison_delivery": delivery,
                                    "comparison_results": [
                                        b["result"] for b in branches if b["status"] == "ready"
                                    ],
                                    "feedback": "共同样本的整组工作已结束，等待合并说明。",
                                },
                            )
                    chained = (kind == "preparation" and row.payload.get("analysis_requested")) or (
                        kind == "input" and row.payload.get("run_job_id")
                    )
                    if not grouped and not chained and mark(row, value["id"]):
                        feedback_text = (
                            f"后台{kind} {identity}（generation={generation}）"
                            f"已完成（{row.status}）。"
                            "请读取原产物并继续研究。"
                        )
                        if not same_direction(record, value):
                            feedback_text += " 当前方法设置已变化；本次反馈仍属于原输入。"
                        changes = {"feedback": feedback_text}
                        if value.get("comparison_plan"):
                            prepared = session.get(PreparationRow, value["preparation_job_id"])
                            inputs = (
                                [
                                    session.get(RelationshipJobRow, item)
                                    for item in prepared.payload.get("comparison_input_job_ids", [])
                                ]
                                if prepared
                                else []
                            )
                            runs = [
                                session.get(RelationshipJobRow, item.payload["run_job_id"])
                                for item in inputs
                                if item and item.payload.get("run_job_id")
                            ]
                            if len(runs) == 2 + len(value.get("comparison_alternatives", [])) and all(
                                item and item.status == "succeeded" for item in runs
                            ):
                                changes["comparison_results"] = [
                                    ResultDiscussion(
                                        kind="result",
                                        result_handle=item.payload["result_handle"],
                                        input_id=item.payload["input_id"],
                                        content_result_id=item.payload["content_result_id"],
                                    ).model_dump(mode="json")
                                    for item in runs
                                ]
                        elif (
                            kind == "run" and row.status == "succeeded"
                            and value.get("plan") is not None
                            and (row.binding.get("plan") or {}).get("workspace_plan")
                            == value.get("plan")
                        ):
                            changes["result"] = ResultDiscussion(
                                kind="result",
                                result_handle=row.payload["result_handle"],
                                input_id=row.payload["input_id"],
                                content_result_id=row.payload["content_result_id"],
                            ).model_dump(mode="json")
                        put(record, {**value, **changes})
                session.commit()
                owner, research_id = record.owner_id, record.id
    if preparation_group:
        from grammosaic.research.preparation_delivery import dispatch

        dispatch(service, owner, research_id, origin=preparation_group)
        return
    if broad:
        deliver(service, owner, research_id)
        return
    with service.database.session() as session:
        if _feedback_context(session, kind, identity, generation) is None:
            return
    resources = service.actions.tasks.resources()
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        context = _feedback_context(session, kind, identity, generation)
        if context is None:
            return
        row, record, value, comparison = context
        error = row.payload.get("analysis_error") or row.payload.get("error")
        if comparison:
            from grammosaic.research.comparison_delivery import common_delivery

            delivery = common_delivery(session, value)
            branches = delivery["branches"] if delivery else []
            if branches and all(branch["status"] != "pending" for branch in branches):
                results = [branch["result"] for branch in branches if branch["status"] == "ready"]
                task_id = finish_background(
                    service,
                    session,
                    record,
                    {
                        **value,
                        "comparison_delivery": delivery,
                        "comparison_results": results,
                        "feedback": "共同样本的整组工作已结束，等待合并说明。",
                    },
                    resources=resources,
                )
        elif row.status in {"failed", "stopped", "interrupted", "stale"} or error:
            issues = row.payload.get("public_issues", [])
            reason = "；".join(issue["message"] for issue in issues) if issues else error
            put(
                record,
                {
                    **value,
                    "status": "stopped" if row.status == "stopped" else "failed",
                    "waiting": None,
                    "feedback": reason or "后台工作未完成，原请求仍保留。",
                },
            )
        elif (
            kind == "preparation"
            and row.status == "ready"
            and value["deliverable"] == "preparation_overview"
        ):
            value = {
                **value,
                "preparation_job_id": identity,
                "feedback": "原资料已准备，等待概述。",
            }
            task_id = finish_background(service, session, record, value, resources=resources)
        elif kind == "run" and row.status == "succeeded":
            value = {
                **value,
                "result": ResultDiscussion(
                    kind="result",
                    result_handle=row.payload["result_handle"],
                    input_id=row.payload["input_id"],
                    content_result_id=row.payload["content_result_id"],
                ).model_dump(mode="json"),
                "feedback": "原分析结果已保存，等待解释。",
            }
            task_id = finish_background(service, session, record, value, resources=resources)
        session.commit()
        owner, research_id = record.owner_id, record.id
    if task_id:
        service.actions.runtime.submit(
            owner, research_id, service.actions.tasks.get(owner, research_id, task_id)
        )


def finish_background(service, session, record, value, *, resources):
    if not same_direction(record, value):
        if value["deliverable"] == "research":
            # A changed model draft does not cancel the broader research request.
            # Resume with the original result and current workspace, not a new fit.
            value = {
                **value,
                "feedback": (value.get("feedback") or "")
                + " 当前方法设置已变化；本次反馈仍属于原输入。"
                "请结合当前研究内容判断下一步，不将原结果解释为新设置的结果。",
            }
        else:
            put(
                record,
                {
                    **value,
                    "status": "needs_input",
                    "waiting": None,
                    "feedback": "原工作已完成，但方案内容已改变。"
                    "原产物保留，可继续原交付或另行讨论。",
                },
            )
            return None
    try:
        with session.begin_nested():
            return queue_delivery(service, session, record, value, resources=resources)
    except Exception:
        log.exception("Saved work delivery could not be queued (%s)", value["id"])
        put(
            record,
            {
                **value,
                "status": "failed",
                "waiting": None,
                "feedback": "原产物已保存，但后续说明未能提交；可继续原交付。",
            },
        )
        return None


def default_fit_delivery(value):
    return bool(
        value
        and value["deliverable"] == "analysis_result"
        and value["origin"] == "user_action"
        and not value.get("source_task_id")
    )


def pending_fit_delivery(session, record):
    """A single, unchanged workbench fit with a readable result and no custom mandate."""
    pending = []
    for value in record.payload.get("delegations", []):
        if not default_fit_delivery(value) or value["status"] not in {"waiting", "delivering"}:
            continue
        if not same_direction(record, value):
            continue
        result = value.get("result")
        waiting = value.get("waiting") or {}
        if value["status"] == "waiting" and waiting.get("kind") == "run":
            run = session.get(RelationshipJobRow, waiting["id"])
            if (
                run
                and run.research_id == record.id
                and run.generation == waiting["generation"]
                and run.binding.get("delegation_id") == value["id"]
                and run.status in {"running", "succeeded"}
                and run.payload.get("result_handle")
            ):
                result = {
                    key: run.payload[key]
                    for key in ("result_handle", "input_id", "content_result_id")
                }
        if result:
            pending.append(
                {
                    "delegation_id": value["id"],
                    **{
                        key: result[key]
                        for key in ("result_handle", "input_id", "content_result_id")
                    },
                }
            )
    return pending[0] if len(pending) == 1 else None


def complete_fit_in_discussion(session, service, row, expected):
    record = session.get(ResearchRecord, row.research_id)
    if pending_fit_delivery(session, record) != expected:
        return
    value = find(record, expected["delegation_id"])
    if value.get("task_id"):
        source = session.get(TaskRow, value["task_id"])
        if not source or source.status not in {"running", "queued"}:
            return
        service.actions._finish_source(session, source)
    result = {key: expected[key] for key in ("result_handle", "input_id", "content_result_id")}
    put(
        record,
        {
            **value,
            "result": {"kind": "result", **result},
            "task_id": row.id,
            "status": "completed",
            "waiting": None,
            "feedback": "拟合结果已在本次讨论中解释。",
        },
    )



def completed_comparison_delivery(session, research_id, delegation):
    """Read the verified delivery state of a model comparison left open by older tasks."""
    if (
        delegation["deliverable"] != "model_comparison"
        or delegation["status"] != "needs_input"
        or not delegation.get("task_id")
    ):
        return False
    query = select(
        TaskRow.generation,
        TaskRow.payload["comparison_delivery"],
        TaskRow.payload["result"],
    ).where(
        TaskRow.id == delegation["task_id"],
        TaskRow.research_id == research_id,
        TaskRow.status == "succeeded",
        TaskRow.payload["delegation_id"].as_string() == delegation["id"],
    )
    current = session.execute(query).one_or_none()
    if current is None:
        return False
    generation, group, result = current
    if not group or not result or result.get("disposition") != "deliver":
        return False

    from grammosaic.assistant.tasks.store import project_comparison_result

    outcome = project_comparison_result(session, delegation["task_id"], generation, group, result)
    return (outcome.get("delivery") or {}).get("status") == "complete"

def update_from_task(session, service, row, status):
    """Only the task actually delivering this request may finish it."""
    group = row.payload.get("preparation_delivery_group") or {}
    identities = group.get("delegation_ids", [row.payload.get("delegation_id")])
    for identity in identities:
        _update_from_task(session, service, row, status, identity)


def _update_from_task(session, service, row, status, identity):
    if identity is None:
        return
    record = session.get(ResearchRecord, row.research_id)
    value = find(record, identity)
    if value["task_id"] != row.id or value["status"] in {"completed", "stopped"}:
        return
    result = row.payload.get("result") or {}
    disposition = result.get("disposition")
    if value["deliverable"] == "research" and status == "succeeded":
        if disposition == "wait_background":
            state, feedback = "waiting", "本轮答复已结束，等待已授权后台工作。"
        elif disposition in {"blocked", "wait_researcher"}:
            state = "needs_input"
            feedback = (
                result.get("text")
                or "；".join(result.get("gaps") or [])
                or "原研究遇到明确障碍，需要研究者反馈。"
            )
        elif disposition is None and value["status"] == "waiting":
            return
        else:
            state, feedback = "active", "本轮答复与产物已保存，原研究委托尚未结束。"
        put(record, {**value, "status": state, "feedback": feedback})
        return
    next_status = {
        "succeeded": "completed",
        "failed": "failed",
        "stopped": "stopped",
        "interrupted": "interrupted",
        "stale": "needs_input",
        "waiting_for_input": "needs_input",
        "queued": "delivering",
        "running": "delivering",
    }.get(status)
    if status == "succeeded" and (
        (result.get("delivery") or {}).get("status") in {"partial", "blocked"}
        or disposition in {"blocked", "wait_researcher", "wait_background"}
    ):
        next_status = "waiting" if disposition == "wait_background" else "needs_input"
    if next_status is not None:
        put(
            record,
            {
                **value,
                "status": next_status,
                "feedback": (
                    "原委托的说明已交付。"
                    if next_status == "completed"
                    else row.payload.get("error")
                    or result.get("text")
                    or result.get("question")
                    or value["feedback"]
                ),
            },
        )


def stop_for_job(session, service, row, *, status="stopped"):
    identity = row.binding.get("delegation_id")
    if identity:
        record = session.get(ResearchRecord, row.research_id)
        value = find(record, identity)
        if value["deliverable"] == "research" and value["status"] not in {"completed", "stopped"}:
            from grammosaic.research.background_work import mark

            mark(row, identity)
            put(
                record,
                {
                    **value,
                    "waiting": None
                    if (value.get("waiting") or {}).get("id") == row.id
                    else value.get("waiting"),
                },
            )
            return
        if value["status"] not in {"completed", "stopped"}:
            put(
                record,
                {
                    **value,
                    "status": status,
                    "waiting": None,
                    "feedback": "已停止原工作及其后续交付。"
                    if status == "stopped"
                    else "后台工作中断；已保存内容保留，不自动重算。",
                },
            )
            if value["task_id"]:
                from grammosaic.research.preparation_delivery import has_group_delivery

                task = session.get(TaskRow, value["task_id"])
                if task.status in {"queued", "running", "waiting_for_input"} and not (
                    has_group_delivery(record, task)
                ):
                    from grammosaic.assistant.tasks.session import preserve_user_request

                    preserve_user_request(session, task)
                    task.status, task.generation, task.version = (
                        status,
                        task.generation + 1,
                        task.version + 1,
                    )
                    task.payload = {**task.payload, "updated_at": stamp()}
                    service.actions.runtime.cancel(task.id)


def control(service, owner, research_id, identity, command, *, resume=False):
    from grammosaic.app.preparations.contracts import StopPreparation
    from grammosaic.app.relationships.contracts import StopJob
    from grammosaic.app.storage import ReceiptRecord
    from grammosaic.research.operation_receipts import read_receipt, request_digest
    from grammosaic.research.workspace import output

    digest = request_digest(
        "resume_delegation" if resume else "stop_delegation",
        research_id,
        identity,
        command.model_dump(),
    )
    task_id = None
    resources = None
    cancel_task = None
    if resume:
        with service.database.session() as session:
            service.owned(session, owner, research_id)
            previous = read_receipt(session, owner, command.operation_id, digest)
            if previous is not None:
                return previous
        resources = service.actions.tasks.resources()
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        value = find(record, identity)
        if completed_comparison_delivery(session, record.id, value):
            raise ConflictError("原交付已经完成。")
        if resume:
            research = value["deliverable"] == "research"
            current_task = session.get(TaskRow, value["task_id"]) if value["task_id"] else None
            if (
                research
                and current_task is not None
                and current_task.status in {"queued", "running"}
            ):
                raise ConflictError("原研究任务仍在进行，请等待或停止。")
            if (
                value["task_id"]
                and session.get(TaskRow, value["task_id"]).status == "waiting_for_input"
            ):
                raise ConflictError("请在原交付对话中回答待补充的问题。")
            resumable = (
                {"active", "needs_input", "failed", "interrupted", "stopped"}
                if research
                else {"needs_input", "failed", "interrupted"}
            )
            if value["status"] not in resumable or not (
                research
                or value["result"]
                or value.get("comparison_results")
                or value["preparation_job_id"]
            ):
                raise ConflictError("没有可接续交付的保存产物，请查看原工作状态。")
            if (
                not research
                and value["preparation_job_id"]
                and not value["result"]
                and not value.get("comparison_results")
                and not value.get("comparison_delivery")
            ):
                prepared = session.get(PreparationRow, value["preparation_job_id"])
                if value["deliverable"] != "preparation_overview" or prepared.status != "ready":
                    raise ConflictError("原计算尚未完成，不能作为已保存结果交付。")
            if research:
                value = put(record, {**value, "status": "active", "waiting": None})
            task_id = queue_delivery(service, session, record, value, resources=resources)
        else:
            if value["status"] == "completed":
                raise ConflictError("原交付已经完成。")
            put(
                record,
                {
                    **value,
                    "status": "stopped",
                    "waiting": None,
                    "feedback": "已停止原工作及其后续交付。",
                },
            )
            if value["deliverable"] == "research":
                from grammosaic.research.background_work import stop

                stop(session, service, record, identity)
            wait = value["waiting"]
            if wait and value["deliverable"] != "research":
                if wait["kind"] == "preparation":
                    service.preparations.stop_in_session(
                        session,
                        owner,
                        research_id,
                        wait["id"],
                        StopPreparation(
                            operation_id=command.operation_id,
                            expected_generation=wait["generation"],
                        ),
                    )
                else:
                    service.relationships.stop_in_session(
                        session,
                        owner,
                        research_id,
                        wait["id"],
                        StopJob(
                            operation_id="job-" + identity, expected_generation=wait["generation"]
                        ),
                    )
            if value["task_id"]:
                task = session.get(TaskRow, value["task_id"])
                from grammosaic.research.preparation_delivery import has_group_delivery

                if not has_group_delivery(record, task):
                    cancel_task = task.id
                if cancel_task and task.status in {"queued", "running", "waiting_for_input"}:
                    from grammosaic.assistant.tasks.session import preserve_user_request

                    preserve_user_request(session, task)
                    task.status, task.generation, task.version = (
                        "stopped",
                        task.generation + 1,
                        task.version + 1,
                    )
                    task.payload = {**task.payload, "updated_at": stamp()}
        result = output(record)
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=result,
            )
        )
        session.commit()
    if task_id:
        service.actions.runtime.submit(
            owner, research_id, service.actions.tasks.get(owner, research_id, task_id)
        )
    elif not resume:
        if cancel_task:
            service.actions.runtime.cancel(cancel_task)
        from grammosaic.research.preparation_delivery import dispatch, key

        if origin := key(value):
            dispatch(service, owner, research_id, origin=origin)
    return result
