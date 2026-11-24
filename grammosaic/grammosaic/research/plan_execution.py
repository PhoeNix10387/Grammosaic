"""Prepare, bind and start adopted research plans through the existing job services."""

from sqlalchemy import select, text

from grammosaic.app.storage import (
    PreparationRow,
    ReceiptRecord,
    RelationshipJobRow,
    RelationshipPlanRow,
)
from grammosaic.errors import ConflictError, StaleVersionError
from grammosaic.research.materials import derive_scope, plan_input_materials, same_materials
from grammosaic.research.operation_basis import record_operation, resolve_basis
from grammosaic.research.operation_receipts import read_receipt, request_digest


def prepare_plan(service, owner, research_id, plan_id, command, *, task_context=None):
    from grammosaic.app.preparations.contracts import PrepareCurrentSelection

    digest = request_digest(
        "prepare_plan", research_id, plan_id, command.model_dump(mode="json")
    )
    with service.database.session() as session:
        service.owned(session, owner, research_id)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
    service.exploration_assets()
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        plan = service.plan_from_record(record, plan_id)
        # Successful retry returns the original task even after later plan edits.
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        source_task = service.check_task(session, research_id, task_context)
        from grammosaic.research.autoresearch import active_for_task

        active_for_task(record, source_task)
        if plan["version"] != command.expected_version:
            raise ConflictError("方案已修改，请使用当前方案准备资料。")
        definition = plan["definition"]
        derive_scope(plan_input_materials(plan))
        if (
            not definition["terms"]
            and definition["parameters"]["spatial"] is not None
            and definition["society_collection_id"] is None
        ):
            raise ConflictError("无 X 的社会空间模型需要明确选择社会集合。")
        selected_y = definition["y_id"]
        if selected_y is None:
            raise ConflictError("请先在方案中选择语言侧 Y，再准备资料。")
        variables = [definition["y_id"], *[t["variable_id"] for t in definition["terms"]]]
        request = PrepareCurrentSelection(
            operation_id=command.operation_id,
            operation_basis=command.operation_basis,
            variables=variables,
            response_variable_id=selected_y,
            society_collection_id=definition["society_collection_id"]
            if definition["terms"] or definition["parameters"]["spatial"] is not None
            else None,
            workspace_plan_id=plan_id,
        )
        job, created = service.preparations.create_in_session(
            session,
            owner,
            research_id,
            request,
            request_digest=digest,
            origin=service.choice_origin(source_task),
        )
        actual_collection = job["input"]["society_collection_id"]
        selected_collection = definition["society_collection_id"]
        if selected_collection and selected_collection != actual_collection:
            raise ConflictError("准备的社会集合与此方案不同，请先修改方案的集合选择。")
        service.replace_plan(
            record,
            {
                **plan,
                "definition": {
                    **definition,
                    "society_collection_id": actual_collection,
                },
                "version": plan["version"] + (actual_collection != selected_collection),
                "preparation_job_id": job["id"],
                "analysis_plan_id": None,
            },
        )
        from grammosaic.app.research.user_messages import read_user_message
        from grammosaic.research.delegations import begin

        message = (
            read_user_message(session, source_task)
            if source_task and source_task.payload.get("user_message_event_id")
            else None
        )
        begin(
            session,
            record,
            service.plan_from_record(record, plan_id),
            session.get(PreparationRow, job["id"]),
            "preparation",
            source=source_task,
            message=message,
            deliverable="preparation_overview",
        )
        session.commit()
    if created:
        service.preparations.dispatch(job)
    else:
        from grammosaic.research.delegations import feedback

        feedback(service, "preparation", job["id"], job["generation"])
    return job


def compile_plan(service, owner, research_id, plan_id, command):
    from grammosaic.app.preparations.review_contracts import BindDesignRequest
    from grammosaic.app.relationships.contracts import SaveSpecification

    digest = request_digest(
        "compile_plan", research_id, plan_id, command.model_dump(mode="json")
    )
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        plan = service.plan_from_record(record, plan_id)
    if plan["version"] != command.expected_version:
        raise ConflictError("方案已修改，请保存当前条件后再采用。")
    if plan["preparation_job_id"] is None:
        raise ConflictError("此方案需要先准备资料并补齐实际设计。")
    prepared = service.preparations.get(owner, research_id, plan["preparation_job_id"])
    design = service.execution_design(
        plan, frozen_scope=prepared["input"]["execution_input"]["parameters"]["scope"]
    )
    bound = service.frozen_reviews.bind_design(
        owner,
        research_id,
        prepared["id"],
        BindDesignRequest(
            expected_generation=prepared["generation"],
            source_preparation_id=prepared["source_preparation_id"],
            preparation_id=prepared["preparation_id"],
            design=design,
        ),
    )
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        current = service.plan_from_record(record, plan_id)
        if current["version"] != command.expected_version:
            raise ConflictError("资料读取期间方案已修改。")
        if current["preparation_job_id"] != prepared["id"]:
            raise ConflictError("资料读取期间此方案已重新准备，请读取新的准备后再采用。")
        saved = service.relationships.save_in_session(
            session,
            owner,
            research_id,
            SaveSpecification(
                operation_id=command.operation_id,
                preparation=bound.preparation,
                specification=bound.specification,
            ),
            request_digest=digest,
            workspace_plan=current,
        )
        service.replace_plan(
            record,
            {
                **current,
                "analysis_plan_id": saved["id"],
            },
        )
        session.commit()
    return saved


def start_plan(service, owner, research_id, plan_id, command, *, task_context=None):
    """Persist one user start through the existing preparation and autorun queues."""
    from uuid import NAMESPACE_URL, uuid5

    from grammosaic.app.preparations.contracts import PrepareCurrentSelection
    from grammosaic.app.research.initial_analysis import resume
    from grammosaic.research.delegations import begin
    from grammosaic.research.objects import WorkspacePlan

    digest = request_digest("start_plan", research_id, plan_id, command.model_dump(mode="json"))
    with service.database.session() as session:
        service.owned(session, owner, research_id)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
    # Read an already prepared input before taking the SQLite writer. Its
    # current binding is checked again below; a new start does not rebuild it.
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        original_plan = service.plan_from_record(record, plan_id)
        linked = (
            session.get(RelationshipPlanRow, original_plan["analysis_plan_id"])
            if original_plan["analysis_plan_id"]
            else None
        )
        saved_workspace = linked.payload.get("workspace_plan") if linked else None
        matching = saved_workspace is not None and (
            saved_workspace["id"] == plan_id
            and saved_workspace["definition"] == original_plan["definition"]
            and same_materials(plan_input_materials(saved_workspace), plan_input_materials(original_plan))
            and linked.payload["preparation"]["preparation_job_id"]
            == original_plan["preparation_job_id"]
        )
        ready_input = (
            session.scalar(
                select(RelationshipJobRow)
                .where(
                    RelationshipJobRow.research_id == research_id,
                    RelationshipJobRow.plan_id == linked.id,
                    RelationshipJobRow.kind == "input",
                    RelationshipJobRow.status == "ready",
                    RelationshipJobRow.payload["revision"].as_integer() == linked.revision,
                )
                .order_by(RelationshipJobRow.payload["created_at"].as_string().desc())
            )
            if matching
            else None
        )
        input_identity = (
            (ready_input.id, ready_input.payload["input_id"]) if ready_input else None
        )
    prepared_input = (
        service.actions.relationships.read_run_input(owner, research_id, *input_identity)
        if input_identity
        else None
    )
    reused = prepared_input is not None
    created = False
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        plan = service.plan_from_record(record, plan_id)
        source_task = service.check_task(session, research_id, task_context)
        from grammosaic.research.autoresearch import active_for_task

        active_for_task(record, source_task)
        if plan["version"] != command.expected_version:
            raise ConflictError("方案已修改，请先保存当前方案后开始。")
        basis = resolve_basis(session, record, command.operation_basis)
        definition = WorkspacePlan.model_validate(plan).definition
        if definition.y_id is None:
            raise ConflictError("请先在方案中选择语言侧 Y，再开始分析。")
        if (
            not definition.terms
            and definition.parameters.spatial is not None
            and definition.society_collection_id is None
        ):
            raise ConflictError("无 X 的社会空间模型需要明确选择社会集合。")
        # A second click, including another operation ID, cannot restart current work.
        active = next(
            (
                d
                for d in record.payload.get("delegations", [])
                if d["plan"] is not None
                and d["plan"]["id"] == plan_id
                and d["deliverable"] == "analysis_result"
                and d["status"] in {"waiting", "delivering"}
            ),
            None,
        )
        if active:
            raise ConflictError("此方案已有进行中的分析或交付，请查看当前进度。")
        if plan["analysis_plan_id"] and session.scalar(
            select(RelationshipJobRow).where(
                RelationshipJobRow.plan_id == plan["analysis_plan_id"],
                RelationshipJobRow.status.in_(["queued", "running"]),
            )
        ):
            raise ConflictError("此方案已有运行中的分析，请查看当前进度。")
        if reused:
            from grammosaic.app.relationships.contracts import AuthorizeRun

            if plan != original_plan:
                raise StaleVersionError("方案在读取输入期间已改变，请读取当前方案。")
            row = service.preparations._owned(
                session, owner, research_id, plan["preparation_job_id"]
            )
            input_row = service.actions.relationships._job(
                session, owner, research_id, prepared_input.job_id, "input"
            )
            if (
                input_row.status != "ready"
                or input_row.generation != prepared_input.generation
                or input_row.payload["input_id"] != prepared_input.input_id
                or input_row.binding["directory"] != prepared_input.directory
            ):
                raise StaleVersionError("原模型输入在读取期间已改变或停止，请读取当前状态。")
            # Reopening a completed analysis reads the same result, never refits it.
            existing = session.scalar(
                select(RelationshipJobRow)
                .where(
                    RelationshipJobRow.research_id == research_id,
                    RelationshipJobRow.plan_id == plan["analysis_plan_id"],
                    RelationshipJobRow.kind == "run",
                    RelationshipJobRow.payload["input_id"].as_string()
                    == prepared_input.input_id,
                    RelationshipJobRow.payload["result_handle"].as_string().is_not(None),
                )
                .order_by(RelationshipJobRow.payload["created_at"].as_string().desc())
            )
            if existing is not None:
                if existing.status != "succeeded":
                    raise ConflictError(
                        "原拟合结果已经保存；请读取原结果或重试未完成的检查，不需重新拟合。"
                    )
                job, created = existing.payload, False
            else:
                job, created = service.actions.relationships.enqueue_in_session(
                    session,
                    owner,
                    research_id,
                    plan["analysis_plan_id"],
                    AuthorizeRun(
                        operation_id=str(
                            uuid5(NAMESPACE_URL, "plan-resume-run:" + command.operation_id)
                        ),
                        expected_revision=prepared_input.plan["revision"],
                        input_job_id=prepared_input.job_id,
                        input_id=prepared_input.input_id,
                        authorized=True,
                        authorization_note="用户请求继续原分析，复用已保存的模型输入",
                    ),
                    kind="run",
                    prepared_input=prepared_input,
                )
            session.flush()
            run = session.get(RelationshipJobRow, job["id"])
            begin(
                session,
                record,
                plan,
                run,
                "run",
                source=source_task,
                deliverable="analysis_result",
            )
            input_row.payload = {
                **input_row.payload,
                "run_requested": True,
                "run_job_id": run.id,
                "error": None,
            }
            row.payload = {
                **row.payload,
                "analysis_requested": True,
                "analysis_stopped": False,
                "analysis_error": None,
                "analysis_input_job_id": input_row.id,
                "analysis_plan_id": plan["analysis_plan_id"],
            }
            result = {"preparation": row.payload, "plan": prepared_input.plan, "job": job}
        else:
            row = (
                service.preparations._owned(
                    session, owner, research_id, plan["preparation_job_id"]
                )
                if plan["preparation_job_id"]
                else None
            )
            variables = [definition.y_id, *[t.variable_id for t in definition.terms]]
            requires_social = bool(definition.terms or definition.parameters.spatial)
            if row is not None:
                inputs = row.payload["input"]
                if (
                    set(inputs["variables"]) != set(variables)
                    or (
                        definition.society_collection_id is not None
                        and inputs["society_collection_id"] != definition.society_collection_id
                    )
                    or inputs["response_variable_id"] != definition.y_id
                ) or row.status in {"stopped", "failed", "interrupted", "stale"}:
                    row = None
                elif row.status != "ready":
                    raise ConflictError("此方案的资料准备尚未完成或已停止，请查看当前状态。")
            if row is None:
                job, created = service.preparations.create_in_session(
                    session,
                    owner,
                    research_id,
                    PrepareCurrentSelection(
                        operation_id=str(
                            uuid5(
                                NAMESPACE_URL, "plan-start-preparation:" + command.operation_id
                            )
                        ),
                        variables=variables,
                        response_variable_id=definition.y_id,
                        society_collection_id=definition.society_collection_id
                        if requires_social
                        else None,
                        workspace_plan_id=plan_id,
                    ),
                )
                session.flush()
                row = session.get(PreparationRow, job["id"])
            actual_collection = row.payload["input"]["society_collection_id"]
            if (
                definition.society_collection_id is not None
                and definition.society_collection_id != actual_collection
            ):
                raise ConflictError("准备的社会集合与此方案不同，请先修改方案的集合选择。")
            if definition.society_collection_id != actual_collection:
                plan = {
                    **plan,
                    "version": plan["version"] + 1,
                    "definition": {
                        **plan["definition"],
                        "society_collection_id": actual_collection,
                    },
                }
            design = service.execution_design(
                plan,
                frozen_scope=row.payload["input"]["execution_input"]["parameters"]["scope"],
            )
            row.binding = {
                **row.binding,
                "initial_analysis": {
                    "origin": "user_action",
                    "operation_id": str(
                        uuid5(NAMESPACE_URL, "plan-start-analysis:" + command.operation_id)
                    ),
                    "design": design.model_dump(mode="json"),
                    "definition": plan["definition"],
                    "workspace_plan_id": plan_id,
                    "workspace_plan_version": plan["version"],
                },
            }
            row.payload = {
                **row.payload,
                "analysis_requested": True,
                "analysis_stopped": False,
                "analysis_error": None,
                "analysis_input_job_id": None,
                "analysis_plan_id": None,
            }
            service.replace_plan(
                record, {**plan, "preparation_job_id": row.id, "analysis_plan_id": None}
            )
            begin(
                session,
                record,
                service.plan_from_record(record, plan_id),
                row,
                "preparation",
                source=source_task,
                deliverable="analysis_result",
            )
            result = {"preparation": row.payload, "plan": None, "job": None}
        record_operation(
            session,
            record,
            operation_id=command.operation_id,
            operation="analysis_requested",
            basis=basis,
            inputs=plan_input_materials(plan),
            outputs=[
                {
                    "preparation_id": row.id,
                    "job_id": result["job"]["id"] if result["job"] else None,
                }
            ],
            targets=[
                {"kind": "plan", "id": plan_id},
                {"kind": "job", "id": result["job"]["id"]}
                if result["job"]
                else {"kind": "preparation", "id": row.id},
            ],
            before={"plan_id": plan_id, "version": plan["version"]},
            origin=service.choice_origin(source_task),
            outcome="submitted",
        )
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=result,
            )
        )
        identity, generation = row.id, row.generation
        session.commit()
    if reused:
        if created:
            service.actions.relationships.dispatch(result["job"])
        else:
            from grammosaic.research.delegations import feedback

            feedback(service, "run", result["job"]["id"], result["job"]["generation"])
    elif created:
        service.preparations.dispatch(result["preparation"])
    else:
        resume(service.actions, identity, generation)
        from grammosaic.research.delegations import feedback

        feedback(service, "preparation", identity, generation)
        with service.database.session() as session:
            row = service.preparations._owned(session, owner, research_id, identity)
            result = {**result, "preparation": row.payload}
            if row.payload.get("analysis_input_job_id"):
                result["plan"] = session.get(
                    RelationshipPlanRow, row.payload["analysis_plan_id"]
                ).payload
                result["job"] = session.get(
                    RelationshipJobRow, row.payload["analysis_input_job_id"]
                ).payload
            session.get(ReceiptRecord, (owner, command.operation_id)).result = result
            session.commit()
    return result
