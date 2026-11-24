"""Carry one real start request through the existing preparation and model queues."""

import logging
from copy import deepcopy
from dataclasses import dataclass
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text

from grammosaic.app.preparations.contracts import PrepareCurrentSelection
from grammosaic.app.preparations.review_contracts import BindDesignRequest, OwnedBoundDesign
from grammosaic.app.relationships.contracts import StartRelationshipAnalysis, StopJob
from grammosaic.app.research import action_contracts as c
from grammosaic.app.storage import PreparationRow, ReceiptRecord, RelationshipJobRow, TaskRow
from grammosaic.errors import ConflictError, StaleVersionError
from grammosaic.research.objects import WorkspacePlan
from grammosaic.research.workspace import now

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PreparedStart:
    plan: dict
    generation: int
    inputs: dict
    stopped: bool
    bound: OwnedBoundDesign


def read_prepared_start(actions, owner, research_id, command):
    """Bind an existing ready preparation without holding the research write lock."""
    with actions.database.session() as session:
        research = actions.research.owned(session, owner, research_id)
        # The ordinary action writer validates and returns the original receipt.
        # Successful retries must not need a still-running source task or reads.
        if session.get(ReceiptRecord, (owner, command.operation_id)) is not None:
            return None
        plan = next(
            (p for p in research.payload["plans"] if p["id"] == command.context.workspace_plan_id),
            None,
        )
        if (
            plan is None
            or plan["version"] != command.context.workspace_plan_version
            or plan["analysis_plan_id"]
            or not plan["preparation_job_id"]
        ):
            return None
        actions._origin(
            session,
            owner,
            research_id,
            c.ActionContext(task_id=command.context.task_id, generation=command.context.generation),
        )
        row = actions.relationships.preparations._owned(
            session, owner, research_id, plan["preparation_job_id"]
        )
        if row.status != "ready":
            raise ConflictError("此方案的原资料准备尚未完成，请读取其状态后继续。")
        plan = deepcopy(plan)
        generation, inputs = row.generation, deepcopy(row.payload["input"])
        stopped = bool(row.payload.get("analysis_stopped"))
        workspace_plan = WorkspacePlan.model_validate(plan)
        read = BindDesignRequest(
            source_preparation_id=row.payload["source_preparation_id"],
            preparation_id=row.payload["preparation_id"],
            expected_generation=generation,
            design=actions.research.execution_design(
                workspace_plan, frozen_scope=inputs["execution_input"]["parameters"]["scope"]
            ),
        )
    bound = actions.research.frozen_reviews.bind_design(
        owner, research_id, plan["preparation_job_id"], read
    )
    return PreparedStart(plan, generation, inputs, stopped, bound)


def start_prepared(actions, session, research, task, origin, message, command, original, read):
    """Commit only the exact plan and ready generation that were bound outside."""
    row = actions.relationships.preparations._owned(
        session, research.owner_id, research.id, original.preparation_job_id
    )
    binding = read.bound.preparation
    if (
        original.model_dump(mode="json") != read.plan
        or binding.preparation_job_id != row.id
        or read.bound.generation != read.generation
        or row.status != "ready"
        or row.generation != read.generation
        or row.payload["input"] != read.inputs
        or bool(row.payload.get("analysis_stopped")) != read.stopped
        or row.payload["source_preparation_id"] != binding.source_preparation_id
        or row.payload["preparation_id"] != binding.preparation_id
        or row.payload.get("catalog_context_id") != binding.catalog_context_id
    ):
        raise StaleVersionError("原方案或资料准备在读取期间已改变或停止，请读取当前状态。")
    actions._finish_source(session, task)
    started, _ = actions.relationships.start_in_session(
        session,
        research.owner_id,
        research.id,
        StartRelationshipAnalysis(
            operation_id=actions._domain_operation(command),
            preparation=binding,
            specification=read.bound.specification,
        ),
        authorization_note=f"用户请求开始分析（原消息 {message.event_id}）",
        user_message_event_id=message.event_id,
        workspace_plan=read.plan,
    )
    actions.research.replace_plan(
        research, {**read.plan, "analysis_plan_id": started["plan"]["id"]}
    )
    from grammosaic.research.delegations import begin as begin_delegation

    begin_delegation(
        session,
        research,
        read.plan,
        session.get(RelationshipJobRow, started["job"]["id"]),
        "input",
        source=task,
        message=message,
        deliverable="analysis_result",
    )
    receipt = c.ActionReceipt(
        id=f"requested-analysis-{message.event_id}",
        research_id=research.id,
        action="start",
        origin=origin,
        user_message_event_id=message.event_id,
        plan=started["plan"],
        job=started["job"],
        continuation_task_id=None,
        created_at=now(),
    )
    return actions._record(session, "receipt", receipt), started["job"]


def begin(actions, session, research, task, origin, message, command, original):
    """Prepare the exact original or same-generation saved plan validated by the caller."""
    current = next(
        (
            p
            for p in research.payload.get("plans", [])
            if p["id"] == command.context.workspace_plan_id
        ),
        None,
    )
    if (
        original is None
        or original.version != command.context.workspace_plan_version
        or current != original.model_dump(mode="json")
    ):
        raise ConflictError("开始需要原附件方案的完整设计及相同版本。")
    definition = original.definition
    preparations = actions.relationships.preparations
    job, _ = preparations.create_in_session(
        session,
        research.owner_id,
        research.id,
        PrepareCurrentSelection(
            operation_id=actions._domain_operation(command),
            variables=[definition.y_id, *[term.variable_id for term in definition.terms]],
            response_variable_id=definition.y_id,
            society_collection_id=definition.society_collection_id,
            workspace_plan_id=original.id,
        ),
    )
    session.flush()
    row = session.get(PreparationRow, job["id"])
    design = actions.research.execution_design(
        original, frozen_scope=row.payload["input"]["execution_input"]["parameters"]["scope"]
    )
    row.binding = {
        **row.binding,
        "initial_analysis": {
            "design": design.model_dump(mode="json"),
            "definition": original.definition.model_dump(mode="json"),
            "workspace_plan_id": original.id,
            "workspace_plan_version": original.version,
            "task_id": task.id,
            "origin": origin.model_dump(mode="json"),
            "user_message_event_id": message.event_id,
        },
    }
    row.payload = {**row.payload, "analysis_requested": True}
    actions.research.replace_plan(
        research,
        {
            **current,
            "preparation_job_id": row.id,
            "analysis_plan_id": None,
        },
    )
    from grammosaic.research.delegations import begin as begin_delegation

    begin_delegation(
        session,
        research,
        current,
        row,
        "preparation",
        source=task,
        message=message,
        deliverable="analysis_result",
    )
    actions._finish_source(session, task)
    receipt = c.ActionReceipt(
        id=f"requested-analysis-{message.event_id}",
        research_id=research.id,
        action="start",
        origin=origin,
        user_message_event_id=message.event_id,
        preparation=row.payload,
        created_at=now(),
    )
    return actions._record(session, "receipt", receipt), row.payload


def resume(actions, identity, generation):
    preparations = actions.relationships.preparations
    try:
        with actions.database.session() as session:
            row = session.get(PreparationRow, identity)
            if not eligible(row, generation):
                return
            owner, research_id = row.owner_id, row.research_id
            request = deepcopy(row.binding["initial_analysis"])
            original_inputs = deepcopy(row.payload["input"])
            read = BindDesignRequest(
                source_preparation_id=row.payload["source_preparation_id"],
                preparation_id=row.payload["preparation_id"],
                expected_generation=generation,
                design=request["design"],
            )
        bound = actions.research.frozen_reviews.bind_design(owner, research_id, identity, read)
        with actions.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = preparations._owned(session, owner, research_id, identity)
            if not eligible(row, generation):
                return
            research = actions.research.owned(session, owner, research_id)
            current = next(
                (
                    p
                    for p in research.payload.get("plans", [])
                    if p["id"] == request["workspace_plan_id"]
                ),
                None,
            )
            if (
                current is None
                or row.binding["initial_analysis"] != request
                or current["definition"] != request["definition"]
                or current.get("preparation_job_id") != identity
                or row.payload["input"] != original_inputs
            ):
                raise ConflictError("原方案已变化，原开始请求不再继续。")
            if row.binding.get("delegation_id"):
                from grammosaic.research.delegations import find, same_direction

                delegation = find(research, row.binding["delegation_id"])
                if delegation["status"] != "waiting" or not same_direction(research, delegation):
                    raise ConflictError("原研究方向已改变或停止，原开始请求不再继续。")
            direct = request.get("origin") == "user_action"
            if not direct:
                source = session.get(TaskRow, request["task_id"])
                if source is None or source.research_id != research_id:
                    raise ConflictError("原研究请求已不存在。")
            started, _ = actions.relationships.start_in_session(
                session,
                owner,
                research_id,
                StartRelationshipAnalysis(
                    operation_id=request.get("operation_id")
                    or str(uuid5(NAMESPACE_URL, "initial-analysis:" + identity)),
                    preparation=bound.preparation,
                    specification=bound.specification,
                ),
                authorization_note=(
                    "用户点击方案开始分析"
                    if direct
                    else f"用户请求开始分析（原消息 {request['user_message_event_id']}）"
                ),
                user_message_event_id=request.get("user_message_event_id"),
                workspace_plan=current,
            )
            from grammosaic.research.objects import WorkspacePlan

            linked = (
                WorkspacePlan.model_validate(current)
                .model_copy(
                    update={
                        "preparation_job_id": identity,
                        "analysis_plan_id": started["plan"]["id"],
                    }
                )
                .model_dump(mode="json")
            )
            actions.research.replace_plan(research, linked)
            from grammosaic.research.delegations import advance

            advance(session, research, row, session.get(RelationshipJobRow, started["job"]["id"]))
            if not direct:
                actions._record(
                    session,
                    "receipt",
                    c.ActionReceipt(
                        id="prepared-analysis-" + identity,
                        research_id=research_id,
                        action="start",
                        origin=request["origin"],
                        user_message_event_id=request["user_message_event_id"],
                        plan=started["plan"],
                        job=started["job"],
                        continuation_task_id=None,
                        created_at=now(),
                    ),
                )
            row.payload = {
                **row.payload,
                "analysis_plan_id": started["plan"]["id"],
                "analysis_input_job_id": started["job"]["id"],
                "analysis_error": None,
            }
            session.commit()
        actions.relationships.dispatch(started["job"])
    except Exception as error:
        log.exception("Initial analysis continuation failed for preparation %s", identity)
        with actions.database.session() as session:
            row = session.get(PreparationRow, identity)
            if eligible(row, generation):
                row.payload = {
                    **row.payload,
                    "analysis_error": str(error)
                    if isinstance(error, ConflictError)
                    else "资料已准备；模型接续未完成，请查看当前选择或失败原因。",
                }
                session.commit()


def eligible(row, generation):
    return (
        row is not None
        and row.generation == generation
        and row.status == "ready"
        and row.binding.get("initial_analysis")
        and not row.payload.get("analysis_stopped")
        and not row.payload.get("analysis_input_job_id")
    )


def stop(actions, session, row, operation_id):
    if not row.binding.get("initial_analysis"):
        return
    row.payload = {**row.payload, "analysis_stopped": True}
    identity = row.payload.get("analysis_input_job_id")
    if identity:
        job = actions.relationships._job(session, row.owner_id, row.research_id, identity)
        actions.relationships.stop_in_session(
            session,
            row.owner_id,
            row.research_id,
            identity,
            StopJob(
                operation_id=str(uuid5(NAMESPACE_URL, "initial-stop:" + operation_id)),
                expected_generation=job.generation,
            ),
        )
