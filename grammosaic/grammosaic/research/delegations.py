"""An outstanding delivery links an original request to its actual background work.

Stored with the research; code runs own their completion notices.
"""

from typing import Literal
from uuid import uuid4

from pydantic import ConfigDict, Field
from sqlalchemy import text

from grammosaic.app.storage import (
    EventRow,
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
from grammosaic.research.objects import (
    Operation,
    ResearchTarget,
)
from grammosaic.research.shelf_delivery import ShelfDeliveryItem, ShelfRequest, new_item


class ResearchDelegation(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    id: str
    request: str
    origin: Literal["user_message", "user_action"]
    message_event_id: int | None = None
    source_task_id: str | None = None
    task_id: str | None = None
    targets: list[ResearchTarget] = Field(default_factory=list)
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
    feedback: str | None = None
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
            source = session.get(EventRow, message.event_id).payload["data"]["source"]
            origin = "user_action" if source == "initial_question" else "user_message"
            return message.text, origin, message.event_id
    except ConflictError as error:
        raise InvalidAuthorizationError(str(error)) from error
    raise InvalidAuthorizationError("没有匹配的真实研究输入，不能将助手归纳登记为用户委托。")


def start_research(service, owner, research_id, command, *, task_context=None):
    """Start ordinary research through the maintained task queue, with explicit research scope."""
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


def queue_delivery(service, session, record, value, *, resources):
    """Resume original work through the existing assistant queue."""
    source_id = value.get("task_id")
    source = session.get(TaskRow, source_id) if source_id else None
    task_id = service.actions._continue(
        session,
        record,
        source,
        record.owner_id,
        value["request"] + "\n" + (value.get("feedback") or "") + " 请继续原研究。",
        resources=resources,
        delegation=value,
    )
    return task_id


def update_from_task(session, service, row, status):
    """Only the task actually delivering this request may finish it."""
    identity = row.payload.get("delegation_id")
    if identity is None:
        return
    record = session.get(ResearchRecord, row.research_id)
    value = find(record, identity)
    if value["task_id"] != row.id or value["status"] in {"completed", "stopped"}:
        return
    result = row.payload.get("result") or {}
    disposition = result.get("disposition")
    if status == "succeeded":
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
        "failed": "failed",
        "stopped": "stopped",
        "interrupted": "interrupted",
        "stale": "needs_input",
        "waiting_for_input": "needs_input",
        "queued": "delivering",
        "running": "delivering",
    }.get(status)
    if next_status is not None:
        put(
            record,
            {
                **value,
                "status": next_status,
                "feedback": (
                    row.payload.get("error")
                    or result.get("text")
                    or result.get("question")
                    or value["feedback"]
                ),
            },
        )


def control(service, owner, research_id, identity, command, *, resume=False):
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
        if resume:
            current_task = session.get(TaskRow, value["task_id"]) if value["task_id"] else None
            if current_task is not None and current_task.status in {"queued", "running"}:
                raise ConflictError("原研究任务仍在进行，请等待或停止。")
            if current_task is not None and current_task.status == "waiting_for_input":
                raise ConflictError("请在原交付对话中回答待补充的问题。")
            if value["status"] not in {"active", "needs_input", "failed", "interrupted", "stopped"}:
                raise ConflictError("当前委托尚未暂停或已完成。")
            value = put(record, {**value, "status": "active"})
            task_id = queue_delivery(service, session, record, value, resources=resources)
        else:
            if value["status"] == "completed":
                raise ConflictError("原交付已经完成。")
            put(
                record,
                {
                    **value,
                    "status": "stopped",
                    "feedback": "已停止原工作及其后续交付。",
                },
            )
            from grammosaic.research.background_work import stop

            stop(session, service, record, identity)
            if value["task_id"]:
                task = session.get(TaskRow, value["task_id"])
                cancel_task = task.id if task else None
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
    return result
