"""Replace actual researcher input and withdraw the work whose origin it superseded."""

from sqlalchemy import delete, select

from grammosaic.app import storage as rows
from grammosaic.assistant.tasks.turn_changes import restore_changes
from grammosaic.research import background_work
from grammosaic.research.workspace import now


def _descendants(session, research, source, generation, sent_at):
    tasks = {
        row.id: row
        for row in session.scalars(
            select(rows.TaskRow).where(rows.TaskRow.research_id == research.id)
        )
    }
    affected = {source.id}
    while True:
        additions = set()
        for row in tasks.values():
            if row.id in affected or row.payload.get("withdrawn"):
                continue
            links = [
                (row.payload.get("session_context") or {}).get("continuation_from") or {},
                row.payload.get("background_from") or {},
                row.payload.get("delegated_request") or {},
            ]
            worker = row.payload.get("worker") or {}
            links.append(
                {
                    "task_id": worker.get("parent_task_id"),
                    "generation": worker.get("parent_generation"),
                }
            )
            if any(
                link.get("task_id") in affected
                and (
                    link["task_id"] != source.id
                    or (link.get("generation") or 0) >= generation
                    or link.get("generation") is None
                    and row.payload.get("origin") == "host_continuation"
                    and row.payload["created_at"] >= sent_at
                )
                for link in links
            ):
                additions.add(row.id)
        if not additions:
            return [tasks[identity] for identity in affected]
        affected.update(additions)


def withdraw(session, store, research, source, generation, sent_at):
    affected = _descendants(session, research, source, generation, sent_at)
    thresholds = {row.id: generation if row.id == source.id else 1 for row in affected}

    def belongs(context):
        context = context or {}
        threshold = thresholds.get(context.get("task_id"))
        if threshold is None:
            return False
        if "generation" in context:
            return context["generation"] is not None and context["generation"] >= threshold
        if event_id := context.get("message_event_id"):
            event = session.get(rows.EventRow, event_id)
            return (
                event is not None
                and event.task_id == context["task_id"]
                and event.generation >= threshold
            )
        return threshold == 1

    def owned(model):
        return session.scalars(select(model).where(model.research_id == research.id))

    withdrawn = set(thresholds)
    dependent = set()
    reports = list(owned(rows.ReportRow))
    visualizations = list(owned(rows.VisualizationRow))
    memory = list(owned(rows.MemoryRow))
    proposals = list(owned(rows.ProposalRecord))
    actions = list(owned(rows.ResearchActionRow))
    operations = list(owned(rows.ActivitySourceRow))
    delegations = {
        item["id"]
        for item in research.payload.get("delegations", [])
        if belongs(
            {
                "task_id": item.get("source_task_id"),
                "message_event_id": item.get("message_event_id"),
            }
        )
    }
    for identity in delegations:
        background_work.stop(session, store.service, research, identity)

    for row in affected:
        threshold = thresholds[row.id]
        for attempt in range(threshold, row.generation + 1):
            background_work.stop_for_task(session, store.service, research, row.id, attempt)
        row.status = "stopped"
        row.generation += 1
        row.version += 1
        row.payload = {
            **row.payload,
            "updated_at": now(),
            "result": None,
            "delegated_request": None,
            "withdrawn_from_generation": threshold,
            "partial_data_overview": None,
            "partial_delivery": None,
            "partial_search_plan": None,
            "partial_candidate_groups": [],
            "partial_sources": [],
            "committed_proposals": [],
        }
        if threshold == 1:
            row.payload = {**row.payload, "withdrawn": True}
            session.execute(delete(rows.ArtifactRow).where(rows.ArtifactRow.task_id == row.id))
        else:
            previous_attempt = session.get(rows.AttemptRow, (row.id, threshold - 1))
            if previous_attempt:
                message_id = previous_attempt.payload.get("user_message_event_id")
                previous_message = session.get(rows.EventRow, message_id) if message_id else None
                previous_result = session.scalar(
                    select(rows.EventRow)
                    .where(
                        rows.EventRow.task_id == row.id,
                        rows.EventRow.generation == threshold - 1,
                        rows.EventRow.payload["kind"].as_string() == "result",
                    )
                    .order_by(rows.EventRow.id.desc())
                    .limit(1)
                )
                row.payload = {
                    **row.payload,
                    "question": previous_attempt.payload["question"],
                    "result": previous_result.payload["data"] if previous_result else None,
                    "references": (
                        previous_message.payload["data"].get("references", [])
                        if previous_message
                        else []
                    ),
                }
        for event in session.scalars(
            select(rows.EventRow).where(
                rows.EventRow.task_id == row.id,
                rows.EventRow.generation >= threshold,
            )
        ):
            data = event.payload.get("data", {})
            if threshold > 1 and data.get("result_ref"):
                session.execute(
                    delete(rows.ArtifactRow).where(
                        rows.ArtifactRow.task_id == row.id,
                        rows.ArtifactRow.ref == data["result_ref"],
                    )
                )
            event.payload = {
                **event.payload,
                "kind": "withdrawn",
                "original_kind": event.payload["kind"],
            }
            dependent.add(str(event.id))

    prior_materials = research.payload.get("materials", [])
    created, retired_artifacts = restore_changes(session, research, thresholds)
    dependent.update(created)
    dependent.update(delegations)
    preparations = [
        row
        for row in owned(rows.PreparationRow)
        if row.binding.get("delegation_id") in delegations or row.id in dependent
    ]
    dependent.update(row.id for row in preparations)
    stored_jobs = list(owned(rows.RelationshipJobRow))
    jobs = []
    while True:
        additions = [
            row
            for row in stored_jobs
            if row not in jobs
            and (
                row.binding.get("delegation_id") in delegations
                or row.id in dependent
                or row.plan_id in created
                or row.payload.get("input_job_id") in dependent
                or row.binding.get("preparation_job_id") in dependent
            )
        ]
        if not additions:
            break
        jobs.extend(additions)
        dependent.update(row.id for row in additions)
    results = list(
        session.scalars(
            select(rows.RelationshipResultRow).where(
                rows.RelationshipResultRow.run_id.in_(row.id for row in jobs)
            )
        )
    )
    dependent.update(row.id for row in results)
    for row in results:
        session.delete(row)
    session.flush()
    for row in [*jobs, *preparations]:
        session.delete(row)
    session.flush()
    plans = [row for row in owned(rows.RelationshipPlanRow) if row.id in created]
    if plans:
        session.execute(
            delete(rows.RelationshipRevisionRow).where(
                rows.RelationshipRevisionRow.plan_id.in_(row.id for row in plans)
            )
        )
        for row in plans:
            session.delete(row)

    executions = list(owned(rows.CodeRunRow))
    removals = [
        *memory,
        *reports,
        *visualizations,
        *proposals,
        *actions,
        *owned(rows.ResearchActivityRow),
        *executions,
        *owned(rows.ReductionRow),
        *owned(rows.TransformRow),
    ]
    for row in removals:
        payload = row.payload
        origin = payload.get("origin") or payload.get("task_context")
        if belongs(origin) or belongs(
            {
                "task_id": payload.get("source_task_id"),
                "generation": payload.get("source_task_generation"),
            }
        ):
            dependent.add(getattr(row, "id", getattr(row, "variable_id", None)))

    for row in operations:
        if row.kind == "visualization" and belongs({"task_id": row.task_id}):
            dependent.add(row.source_id)

    # Manual revisions of withdrawn products have a direct replaces/supersedes link.
    activities = [row for row in removals if isinstance(row, rows.ResearchActivityRow)]
    while True:
        additions = {
            row.id
            for row in [*reports, *visualizations, *memory, *actions]
            if row.id not in dependent
            and any(
                row.payload.get(field) in dependent
                for field in ("replaces", "supersedes", "question_id", "proposal_id")
                if isinstance(row.payload.get(field), str)
            )
        }
        additions.update(
            row.id for row in activities if row.id not in dependent and row.parent_id in dependent
        )
        additions.update(
            row.id
            for row in reports
            if row.id not in dependent
            and (
                (row.payload.get("checked_caption_changes") or {}).get("base_report_id")
                in dependent
                or row.payload.get("plan_id") in dependent
                or dependent.intersection(
                    (row.payload.get("materials") or {}).get("fulfilled_result_ids", [])
                )
            )
        )
        additions.update(
            row.id
            for row in visualizations
            if row.id not in dependent
            and dependent.intersection(row.payload.get("material_ids", []))
        )
        additions.update(
            plan["id"]
            for plan in research.payload.get("plans", [])
            if plan["id"] not in dependent
            and any(variable["id"] in dependent for variable in plan.get("variables", []))
        )
        if not additions:
            break
        dependent.update(additions)

    while True:
        successors = set()
        for run in executions:
            for artifact in run.payload.get("artifacts", []):
                original = (artifact.get("view") or {}).get("replaces") or {}
                if (
                    original.get("run_id") in dependent
                    or (original.get("run_id"), original.get("artifact_name")) in retired_artifacts
                ):
                    successors.add((run.id, artifact["name"]))
        if not successors - retired_artifacts:
            break
        retired_artifacts.update(successors)

    for run in executions:
        if run.id in dependent or not retired_artifacts:
            continue
        payload = run.payload
        names = {name for run_id, name in retired_artifacts if run_id == run.id}
        artifacts = [item for item in payload.get("artifacts", []) if item["name"] not in names]
        chart_operations = {
            key: item
            for key, item in payload.get("chart_operations", {}).items()
            if item["name"] not in names
        }
        artifact_replacements = {
            key: item
            for key, item in payload.get("artifact_replacements", {}).items()
            if key not in names
            and item["run_id"] not in dependent
            and (item["run_id"], item["name"]) not in retired_artifacts
        }
        updates = {
            "artifacts": artifacts,
            "chart_operations": chart_operations,
            "artifact_replacements": artifact_replacements,
        }
        run.payload = {
            **payload,
            **{key: value for key, value in updates.items() if key in payload},
        }

    for row in removals:
        if getattr(row, "id", getattr(row, "variable_id", None)) in dependent:
            session.delete(row)
    fully_withdrawn = {task.id for task in affected if thresholds[task.id] == 1}
    for row in operations:
        if (
            row.source_id in dependent
            or row.activity_id in dependent
            or row.task_id in fully_withdrawn
            or row.kind == "operation"
            and belongs(row.payload.get("origin"))
        ):
            session.delete(row)

    for key, value in research.payload.items():
        if isinstance(value, list):
            retained = [
                item
                for item in value
                if isinstance(item, str)
                and item not in dependent
                or not isinstance(item, (str, dict))
                or isinstance(item, dict)
                and (
                    item.get("id") not in dependent
                    and (key != "delegations" or item.get("task_id") not in withdrawn)
                    and (key != "products" or item["measurement"]["id"] not in dependent)
                )
            ]
            if retained != value:
                research.payload = {**research.payload, key: retained}
    from grammosaic.research.analyses import KINDS

    if analyses := research.payload.get("analyses"):
        research.payload = {
            **research.payload,
            "analyses": [
                {
                    **item,
                    **{
                        key: [identity for identity in item[key] if identity not in dependent]
                        for key in KINDS
                    },
                }
                for item in analyses
            ],
        }
    from grammosaic.research.measurement_interpretations import restore_material_adoptions

    restore_material_adoptions(session, research, prior_materials)
    return withdrawn, dependent, retired_artifacts


def _replace_interruption(session, research, source, generation, link):
    """Withdraw only the original disposition that depended on the edited reply."""
    from grammosaic.assistant.tasks.session import initialize_turn, preserve_user_request

    if not link:
        return None
    parent = session.get(rows.TaskRow, link["task_id"])
    if not parent or parent.research_id != research.id:
        return link
    resolution = parent.payload.get("work_resolution") or {}
    if (
        resolution.get("by") != {"task_id": source.id, "generation": generation}
        or resolution.get("generation") != link["generation"]
    ):
        return link
    preserve_user_request(session, parent)
    parent.payload = {**parent.payload, "work_resolution": None, "updated_at": now()}
    parent.version += 1
    # A completed wait already has its pending results bound to this generation.
    if (parent.payload.get("result") or {}).get("disposition") != "wait_background":
        parent.generation += 1
        parent.status = "queued"
        initialize_turn(
            session, research, parent, source="host_continuation",
            message=parent.payload["question"], new_references=False,
            continuation_from={**link, "reason": "replace_user_message"},
        )
    return {"task_id": parent.id, "generation": parent.generation}


def replace_message(store, owner, research_id, command):
    import hashlib
    import json

    from sqlalchemy import text

    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.app.research.user_messages import _user_message, latest_research_user_event
    from grammosaic.assistant.tasks.session import initialize_turn, new_turn
    from grammosaic.assistant.tasks.store import task_output
    from grammosaic.errors import ConflictError

    body = command.model_dump(mode="json")
    digest = hashlib.sha256(
        json.dumps([research_id, "replace_message", body], sort_keys=True).encode()
    ).hexdigest()
    if not command.text.strip():
        raise ConflictError("请填写修改后的消息。")

    def previous(session):
        receipt = session.get(rows.ReceiptRecord, (owner, command.operation_id))
        if receipt and receipt.request_hash != digest:
            raise ConflictError("Operation ID reused")
        return receipt.result if receipt else None

    with store.database.session() as session:
        store.service.require_owner(session, owner, research_id)
        if value := previous(session):
            return value, set()
        store.usage.admit(research_id, session)

        if latest_research_user_event(session, research_id) != command.event_id:
            raise ConflictError("只有研究中最新一条实际用户消息可以修改。")
        event = session.get(rows.EventRow, command.event_id)
        if not event.payload.get("replacement_tracking"):
            raise ConflictError("这条消息早于工作撤回记录，无法安全替换。")
        original = _user_message(event)
    references = []
    for reference in command.references:
        existing = next((item for item in original.references if item.request == reference), None)
        references.append(
            existing.model_dump(mode="json")
            if existing is not None
            else freeze_reference(store.service, owner, research_id, reference)
        )
    with store.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        research = store.service.owned(session, owner, research_id)
        if value := previous(session):
            return value, set()
        store.usage.admit(research_id, session)
        if latest_research_user_event(session, research_id) != command.event_id:
            raise ConflictError("只有研究中最新一条实际用户消息可以修改。")
        event = session.get(rows.EventRow, command.event_id)
        if not event.payload.get("replacement_tracking"):
            raise ConflictError("这条消息早于工作撤回记录，无法安全替换。")
        message = _user_message(event)
        source = store.owned(session, owner, research_id, message.task_id)
        input_source = event.payload["data"]["source"]
        old_payload = source.payload
        previous_choice = session.scalar(
            select(rows.ResearchActionRow)
            .where(
                rows.ResearchActionRow.research_id == research_id,
                rows.ResearchActionRow.kind == "choice",
                rows.ResearchActionRow.payload["continuation_task_id"].as_string() == source.id,
                rows.ResearchActionRow.payload["outcome"].as_string() == "free_text",
                rows.ResearchActionRow.payload["text"].as_string() == message.text,
            )
                .order_by(rows.ResearchActionRow.payload["created_at"].as_string().desc())
            .limit(1)
        )
        answered_question_id = previous_choice.payload["question_id"] if previous_choice else None
        old_question = research.payload.get("question")
        old_title = research.payload.get("title")
        cancelled, dependent, retired_artifacts = withdraw(
            session,
            store,
            research,
            source,
            message.generation,
            event.payload["at"],
        )
        for reference in references:
            request = reference["request"]
            if any(isinstance(value, str) and value in dependent for value in request.values()):
                raise ConflictError("修改后的消息不能引用即将撤回的对象。")
            if request["kind"] == "code":
                run_id = request["run_id"]
                if (run_id, request.get("artifact_name")) in retired_artifacts:
                    raise ConflictError("修改后的消息不能引用即将撤回的对象。")
                reference["value"]["artifacts"] = [
                    item
                    for item in reference["value"]["artifacts"]
                    if (run_id, item["name"]) not in retired_artifacts
                ]
        if input_source == "initial_question" and old_question == message.text:
            changes = {"question": command.text}
            if old_title == message.text[:200]:
                changes["title"] = command.text[:200]
            research.payload = {**research.payload, **changes}
        research.version += 1
        research.updated_at = now()
        store.service.revision(session, research, "replace_user_message")
        previous_attempt = session.get(rows.AttemptRow, (source.id, message.generation - 1))
        parent_id = source.id if previous_attempt else old_payload.get("parent_id")
        request = {
            **old_payload.get("request", {}),
            "question": command.text,
            "operation_id": command.operation_id,
            "references": body["references"],
            "recommendation_index": None,
            "parent_id": parent_id,
        }
        interrupted = _replace_interruption(
            session, research, source, message.generation, old_payload.get("interrupted_work")
        )
        row = new_turn(
            session,
            research,
            owner=owner,
            question=command.text,
            resources=store.resources(),
            parent_id=parent_id,
            origin="initial_question" if input_source == "initial_question" else "user",
            request=request,
            references=references,
            extra={"interrupted_work": interrupted} if interrupted else None,
        )
        initialize_turn(
            session,
            research,
            row,
            source=input_source,
            message=command.text,
            operation_id=command.operation_id,
            continuation_from={
                "task_id": parent_id,
                "reason": "research_action" if answered_question_id else "replace_user_message",
            }
            if parent_id
            else None,
        )
        if answered_question_id:
            question = session.get(rows.ResearchActionRow, answered_question_id)
            if question is not None and question.consumed_by is None:
                from grammosaic.app.research.action_contracts import QuestionOut

                store.service.actions.record_conversation_reply(
                    session,
                    research,
                    row,
                    QuestionOut.model_validate(question.payload),
                    command.text,
                )
        result = task_output(row)
        session.add(
            rows.ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=result,
            )
        )
        session.commit()
        return result, cancelled
