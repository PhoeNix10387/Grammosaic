"""An outstanding delivery links an original request to its actual background work.

Stored with the research; code runs own their completion notices.
"""

from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AfterValidator, ConfigDict, Field
from sqlalchemy import text

from grammosaic.errors import (
    ConflictError,
    InvalidAuthorizationError,
    InvalidInputError,
    NotFoundError,
    StaleVersionError,
)
from grammosaic.platform.contracts import Model
from grammosaic.platform.request_scope import Product, Restriction
from grammosaic.platform.time import utc_now
from grammosaic.research.delivery import DeliveryArtifact, ReplyReference
from grammosaic.research.objects import (
    Operation,
    ResearchTarget,
)
from grammosaic.research.shelf_delivery import ShelfDeliveryItem, ShelfRequest, new_item
from grammosaic.storage.workspace import (
    EventRow,
    ResearchRecord,
    TaskRow,
)

RequestedOutputs = Annotated[
    list[Product],
    AfterValidator(lambda items: list(dict.fromkeys(items))),
]


class DeliveryChange(Model):
    excerpt: str = Field(
        min_length=1, max_length=20000,
        description="Quote the current researcher's explicit change to the agreed deliverables.",
    )
    forbid: list[Restriction] = Field(
        default_factory=list, exclude_if=lambda items: not items,
        description="Additional actions explicitly forbidden on the original work. "
        "Prohibiting new computations does not withdraw any existing run.",
    )
    stop_run_ids: list[str] = Field(
        default_factory=list, exclude_if=lambda ids: not ids,
        description=(
            "Only the linked background runs the researcher explicitly withdraws, including "
            "undelivered results. Leave unrelated calculations running."
        ),
    )
    requested_outputs: RequestedOutputs = Field(
        description="All saved products still requested after that change. [] means answer only.",
    )


class ChangeSource(Model):
    message_event_id: int = Field(ge=1)
    excerpt: str


class ResearchDelegation(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    id: str
    request: str
    origin: Literal["user_message", "user_action"]
    message_event_id: int | None = None
    source_task_id: str | None = None
    task_id: str | None = None
    targets: list[ResearchTarget] = Field(default_factory=list)
    requested_outputs: RequestedOutputs = Field(default_factory=list)
    change_source: ChangeSource | None = Field(default=None, exclude_if=lambda x: x is None)
    delivered_reply: ReplyReference | None = Field(default=None, exclude_if=lambda x: x is None)
    delivered_artifacts: list[DeliveryArtifact] = Field(
        default_factory=list, exclude_if=lambda x: not x,
    )
    shelf_delivery: list[ShelfDeliveryItem] = Field(default_factory=list)
    status: Literal[
        "active",
        "waiting",
        "delivering",
        "needs_input",
        "blocked",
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
    requested_outputs: RequestedOutputs = Field(
        default_factory=list,
        description=(
            "Saved products the researcher actually asked for, in addition to your answer. "
            "Use [] for an answer alone. Include report only for a formal workbench document. "
            "Include both table and report when the researcher wants the table first and a "
            "report later. Intermediate analyses remain your choice."
        ),
    )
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
    from grammosaic.research.user_messages import bound_user_message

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
    from grammosaic.research.choices import validate_targets
    from grammosaic.research.operation_receipts import read_receipt, request_digest
    from grammosaic.research.workspace import output
    from grammosaic.storage.workspace import ReceiptRecord

    payload = command.model_dump(mode="json")
    for optional in ("shelf_materials", "requested_outputs"):
        if not payload[optional]:
            payload.pop(optional)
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
            if source and (
                source.payload.get("background_delivery")
                or (source.payload.get("request") or {}).get("requested_output") == "report"
            ):
                raise InvalidAuthorizationError("这次操作只能完成已交办的工作，不能新建持续委托。")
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
                requested_outputs=command.requested_outputs,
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


def validate_run_change(session, study, owner, task, result):
    """Validate the actual message and all targets before retiring any run."""
    from grammosaic.research.background_work import change_runs
    from grammosaic.research.user_messages import read_user_message

    change = DeliveryChange.model_validate(result["delivery_change"])
    message = read_user_message(session, task)
    if (
        task.payload.get("background_delivery")
        or not change.excerpt.strip() or change.excerpt not in message.text
        or owner.research_id != study.id or task.research_id != study.id
        or not (
            change.stop_run_ids or change.forbid or change.requested_outputs
            or owner.payload.get("delegation_id")
            or (owner.payload.get("operation_scope") or {}).get("products")
        )
    ):
        raise InvalidAuthorizationError(
            "Quote the current change exactly and name the restrictions or linked runs."
        )
    ids = set(change.stop_run_ids)
    runs = change_runs(session, owner, ids, message.event_id) if ids else []
    if len(runs) != len(ids):
        raise InvalidAuthorizationError(
            "Withdraw only pending runs of the interrupted request or current delegation."
        )
    return runs


def check_interrupted_products(session, study, owner, task, result):
    """A side answer can close ordinary work only with the still-promised products."""
    from grammosaic.research.delivery import research_deliveries
    from grammosaic.research.mandates import operating_scope

    change = result.get("delivery_change")
    products = (
        change["requested_outputs"] if change
        else operating_scope(session, owner).get("products", [])
    )
    if "report" in products:
        raise InvalidInputError("Continue the original work to deliver its report.")
    if products:
        research_deliveries(session, study, products_only=True).requested_products(
            products, {task.id, owner.id}, result,
        )


def apply_change(session, service, study, owner, task, result):
    """Save the quoted change on its owner in the same transaction as the reply."""
    from grammosaic.research.background_work import retire

    runs = validate_run_change(session, study, owner, task, result)
    change = DeliveryChange.model_validate(result["delivery_change"])
    event_id = task.payload["user_message_event_id"]
    entry = {
        "message_event_id": event_id, "task_id": task.id, "excerpt": change.excerpt,
        "forbid": change.forbid, "stop_run_ids": change.stop_run_ids,
        "requested_outputs": change.requested_outputs,
    }
    history = owner.payload.get("mandate_changes", [])
    if any(v["message_event_id"] == event_id for v in history):
        return
    retire(session, service, runs, event_id=event_id)
    owner.payload = {**owner.payload, "mandate_changes": [*history, entry]}


def revised_request(session, value, row, result):
    """Bind a change to this actual message, keeping the original request intact."""
    from grammosaic.research.user_messages import read_user_message

    if not result.get("delivery_change"):
        return value, False
    change = DeliveryChange.model_validate(result["delivery_change"])
    message = read_user_message(session, row)
    if change.stop_run_ids:
        owner = session.get(TaskRow, value["task_id"])
        study = session.get(ResearchRecord, row.research_id)
        validate_run_change(session, study, owner, row, result)
    previous = (value.get("change_source") or {}).get("message_event_id")
    if (
        message.event_id == previous
        and change.excerpt == value["change_source"]["excerpt"]
        and change.requested_outputs == value["requested_outputs"]
    ):
        return value, False
    if (
        row.payload.get("background_delivery")
        or message.event_id <= (previous or value.get("message_event_id") or 0)
        or not change.excerpt.strip() or change.excerpt not in message.text
    ):
        raise InvalidAuthorizationError(
            "Quote this researcher's changed request exactly or leave delivery_change unset."
        )
    narrowed = set(change.requested_outputs) < set(value.get("requested_outputs", []))
    return {
        **value,
        "requested_outputs": change.requested_outputs,
        "change_source": {"message_event_id": message.event_id, "excerpt": change.excerpt},
    }, narrowed


def check_reply(session, record, value, row, result, *, narrowed=False):
    """A committed reply can settle the mandate only with its actual requested work."""
    from grammosaic.research.autoresearch import check_background_finished
    from grammosaic.research.delivery import requested_products
    from grammosaic.research.shelf_delivery import require_shelf_delivery

    if "report" in value.get("requested_outputs", []):
        raise InvalidInputError(
            "This mandate still requires its saved final report. Publish the reviewed edition "
            "for this mandate or continue the requested work."
        )
    if (
        not (result.get("text") or "").strip()
        or (result.get("delivery") or {}).get("status") != "complete"
    ):
        raise InvalidInputError("The agreed reply is still incomplete.")
    if not narrowed:
        withdrawing = (result.get("delivery_change") or {}).get("stop_run_ids", ())
        check_background_finished(record, value, withdrawing=withdrawing)
    require_shelf_delivery(record, value)
    return requested_products(session, record, value, row, result)


def complete_reply(session, service, record, value, row, *, narrowed=False):
    """Called by the owner or the follow-up resolving that exact owner, under the writer lock."""
    result = row.payload.get("result") or {}
    try:
        products = check_reply(session, record, value, row, result, narrowed=narrowed)
    except (ConflictError, InvalidInputError):
        # A late change can make the preflight obsolete. Leave the actual answer
        # readable without certifying any missing or superseded product.
        return False
    if narrowed:
        from grammosaic.research.background_work import stop

        # Retire remaining work only once the reduced agreement is satisfied.
        stop(session, service, record, value["id"])
    put(record, {
        **value,
        "status": "completed",
        "feedback": "已交付约定的答复和成果。" if products else "已交付约定的答复。",
        "delivered_reply": {"task_id": row.id, "generation": row.generation},
        "delivered_artifacts": products,
    })
    return True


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
        value, narrowed = revised_request(session, value, row, result)
        if result.get("delivery_change"):
            apply_change(session, service, record, row, row, result)
        if disposition == "deliver":
            if complete_reply(session, service, record, value, row, narrowed=narrowed):
                return
            state, feedback = "active", "已保存本次答复，约定的成果还没有交齐。"
        elif disposition == "wait_background":
            state, feedback = "waiting", "本轮答复已结束，等待已授权后台工作。"
        elif disposition in {"blocked", "wait_researcher"}:
            state = "needs_input" if disposition == "wait_researcher" else "blocked"
            feedback = (
                result.get("text")
                or "；".join(result.get("gaps") or [])
                or "当前工作受阻，已有成果仍可查看。"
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
        "stale": "interrupted",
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
    from grammosaic.research.operation_receipts import read_receipt, request_digest
    from grammosaic.research.workspace import output
    from grammosaic.storage.workspace import ReceiptRecord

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
            if current_task and (current_task.payload.get("work_resolution") or {}).get(
                "disposition"
            ) in {"stopped", "superseded"}:
                raise ConflictError("这项工作已在追问中撤回或替换，请从新的请求继续。")
            if current_task is not None and current_task.status in {"queued", "running"}:
                raise ConflictError("原研究任务仍在进行，请等待或停止。")
            if current_task is not None and current_task.status == "waiting_for_input":
                raise ConflictError("请在原交付对话中回答待补充的问题。")
            if value["status"] not in {
                "active", "needs_input", "blocked", "failed", "interrupted", "stopped",
            }:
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
                    from grammosaic.research.user_messages import preserve_user_request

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
    elif not resume and cancel_task:
        service.actions.runtime.cancel(cancel_task)
    return result
