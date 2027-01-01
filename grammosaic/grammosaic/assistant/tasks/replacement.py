"""Replace actual researcher input and withdraw the work whose origin it superseded."""

from sqlalchemy import delete, select

from grammosaic.assistant.tasks.web_sources import WEB_SOURCE_EVENTS
from grammosaic.platform.time import utc_now_iso
from grammosaic.research import background_work
from grammosaic.research.claims import reply_findings
from grammosaic.research.discussion_contracts import evidence_references
from grammosaic.research.turn_changes import restore_changes
from grammosaic.storage import workspace as rows


def _descendants(session, research, source, generation):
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
                row.payload.get("resumed_from") or {},
                row.payload.get("delegated_request") or {},
            ]
            if any(
                link.get("task_id") in affected
                and (
                    link["task_id"] != source.id
                    or (link.get("generation") or 0) >= generation
                )
                for link in links
            ):
                additions.add(row.id)
        if not additions:
            return [tasks[identity] for identity in affected]
        affected.update(additions)


def _consumed_reply(session, source, generation):
    link = source.payload.get("interrupted_work")
    if not link:
        return None
    parent = session.get(rows.TaskRow, link["task_id"])
    if not parent or parent.research_id != source.research_id:
        return None
    marker = parent.payload.get("resumed_after") or {}
    if (
        marker.get("task_id") == source.id
        and marker["generation"] >= generation
        and marker["parent_generation"] == link["generation"]
    ):
        return {**marker, "parent_id": parent.id}
    return None


def _retire_events(session, task_id, condition, dependent, *, remove_reads):
    event = rows.EventRow
    retired = list(session.scalars(select(event).where(
        event.task_id == task_id, condition, event.payload["kind"].as_string() != "withdrawn",
    )))
    refs = set()
    for item in retired:
        data = item.payload["data"]
        if ref := data.get("result_ref"):
            refs.add(ref)
        if item.payload["kind"] in WEB_SOURCE_EVENTS:
            refs.update(entry["result_ref"] for entry in data.get("saved_web_sources", []))
        if item.payload["kind"] == "result":
            dependent.update(
                f"task:{task_id}:claim:{i}" for i, _ in reply_findings(data)
            )
        kind = item.payload["kind"]
        # Preserve the operation kind for accounting. Readers still see only a withdrawn event.
        call = kind.startswith(("model_", "late_model_")) or kind in {
            "external_call_unknown", "message", "tool_started", "tool_completed",
            "evidence_reused", "code_work", "native_request", "native_feedback",
        }
        item.payload = {
            **item.payload, "kind": "withdrawn", **({"call_kind": kind} if call else {}),
        }
        dependent.add(str(item.id))
    if remove_reads and refs:
        # A later call can return the same immutable receipt an earlier attempt used.
        still_used = select(event.payload["data"]["result_ref"].as_string()).where(
            event.task_id == task_id,
            event.payload["kind"].as_string() != "withdrawn",
            event.payload["data"]["result_ref"].as_string().in_(refs),
        )
        refs.difference_update(session.scalars(still_used))
        if any(ref.startswith("web-result:") for ref in refs):
            # A single provider observation can issue multiple source receipts.
            for entries in session.scalars(select(event.payload["data"]["saved_web_sources"]).where(
                event.task_id == task_id,
                event.payload["kind"].as_string().in_(WEB_SOURCE_EVENTS),
            )):
                refs.difference_update(entry["result_ref"] for entry in entries or [])
        if refs:
            session.execute(delete(rows.ArtifactRow).where(
                rows.ArtifactRow.task_id == task_id, rows.ArtifactRow.ref.in_(refs)
            ))
    return refs


def withdraw(session, store, research, source, generation):
    resumed = _consumed_reply(session, source, generation)
    affected = _descendants(session, research, source, generation)
    thresholds = {row.id: generation if row.id == source.id else 1 for row in affected}

    def belongs(context):
        context = context or {}
        threshold = thresholds.get(context.get("task_id"))
        if threshold is None:
            return False
        if "generation" in context:
            return context["generation"] is not None and context["generation"] >= threshold
        # A child can cite the original message of another task. Retiring the
        # entire child still retires all work it authored.
        if threshold == 1:
            return True
        if event_id := context.get("message_event_id"):
            event = session.get(rows.EventRow, event_id)
            return (
                event is not None
                and event.task_id == context["task_id"]
                and event.generation >= threshold
            )
        return False

    def owned(model):
        return session.scalars(select(model).where(model.research_id == research.id))

    withdrawn = set(thresholds)
    dependent = set()
    retired_reads = set()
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

    executions = list(owned(rows.CodeRunRow))
    # Rewriting an answer undoes what that answer authorized. A result passed
    # to it from an earlier question still belongs to that earlier request.
    carried = [
        run for run in executions
        if belongs(run.payload.get("delivery_context"))
        and not belongs(run.payload.get("task_context"))
        and run.payload.get("status") != "stopped"
        and run.payload.get("continuation_task_id") in withdrawn | {None}
    ]
    keep = {run.id for run in carried}
    for row in affected:
        threshold = thresholds[row.id]
        for attempt in range(threshold, row.generation + 1):
            background_work.stop_for_task(
                session, store.service, research, row.id, attempt, keep=keep,
            )
        row.status = "stopped"
        row.generation += 1
        row.version += 1
        row.payload = {
            **row.payload,
            "updated_at": utc_now_iso(),
            "result": None,
            "citation_locations": {},
            "citation_quantities": {},
            "user_message_event_id": None,
            "delegated_request": None,
            "withdrawn_from_generation": threshold,
            "partial_search_plan": None,
            "partial_candidate_groups": [],
            "partial_sources": [],
        }
        if threshold == 1:
            row.payload = {**row.payload, "withdrawn": True}
            session.execute(delete(rows.ArtifactRow).where(rows.ArtifactRow.task_id == row.id))
        else:
            previous_attempt = session.scalar(
                select(rows.AttemptRow).where(
                    rows.AttemptRow.task_id == row.id, rows.AttemptRow.generation < threshold
                ).order_by(rows.AttemptRow.generation.desc()).limit(1)
            )
            if previous_attempt:
                message_id = session.scalar(
                    select(rows.AttemptRow.payload["user_message_event_id"].as_integer()).where(
                        rows.AttemptRow.task_id == row.id, rows.AttemptRow.generation < threshold,
                        rows.AttemptRow.payload["user_message_event_id"].as_integer().is_not(None),
                    ).order_by(rows.AttemptRow.generation.desc()).limit(1)
                )
                previous_message = session.get(rows.EventRow, message_id) if message_id else None
                previous_result = session.scalar(
                    select(rows.EventRow)
                    .where(
                        rows.EventRow.task_id == row.id,
                        rows.EventRow.generation == previous_attempt.generation,
                        rows.EventRow.payload["kind"].as_string() == "result",
                    )
                    .order_by(rows.EventRow.id.desc())
                    .limit(1)
                )
                row.payload = {
                    **row.payload,
                    "question": previous_attempt.payload["question"],
                    "input": previous_attempt.payload["input"],
                    "user_message_event_id": message_id,
                    "result": previous_result.payload["data"] if previous_result else None,
                    "references": (
                        previous_message.payload["data"].get("references", [])
                        if previous_message
                        else []
                    ),
                }
        retired_reads.update(_retire_events(
            session, row.id, rows.EventRow.generation >= threshold,
            dependent, remove_reads=threshold > 1,
        ))

    if resumed:
        retired_reads.update(_retire_events(
            session, resumed["parent_id"],
            (rows.EventRow.generation >= resumed["parent_generation"])
            & (rows.EventRow.id > resumed["through_event"])
            & rows.EventRow.payload["kind"].as_string().not_in(("interrupted", "stopped")),
            dependent, remove_reads=True,
        ))
    created, retired_artifacts = restore_changes(session, research, thresholds, resumed)
    if retired_reads:
        # A later task can independently have acquired the same immutable observation.
        retired_reads.difference_update(session.scalars(
            select(rows.ArtifactRow.ref).join(rows.TaskRow).where(
                rows.TaskRow.research_id == research.id, rows.ArtifactRow.ref.in_(retired_reads)
            )
        ))
        dependent.update(retired_reads)
        if retired_reads and research.payload.get("literature"):
            from grammosaic.research.bibliography import withdraw_readings

            research.payload = {
                **research.payload,
                "literature": withdraw_readings(research.payload["literature"], retired_reads),
            }
    dependent.update(created)
    dependent.update(delegations)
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
                for field in ("replaces", "supersedes", "question_id", "proposal_id", "revision_of")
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
                or any(
                    artifact.get("run_id") in dependent
                    or (artifact.get("run_id"), artifact.get("name")) in retired_artifacts
                    for artifact in (row.payload.get("materials") or {}).get("code_artifacts", [])
                )
            )
        )
        additions.update(
            row.id
            for row in visualizations
            if row.id not in dependent
            and dependent.intersection(row.payload.get("material_ids", []))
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

    from grammosaic.research.inquiry_withdrawal import restore_links

    fully_withdrawn = {tid for tid, n in thresholds.items() if n == 1}
    dependent.update(fully_withdrawn)
    restore_links(session, research.id, dependent, retired_artifacts)
    # Restoring question links can itself retire a citation. Follow every
    # descendant of these editions, including title-only and complete rewrites.
    while True:
        lost = {
            row.id for row in reports
            if row.id not in dependent and (
                row.payload.get("revision_of") in dependent
                or any(
                    c.get(key) in dependent
                    for c in (row.payload.get("materials") or {}).get("judgment_citations", [])
                    for key in ("decision_id", "record_id", "question_id")
                )
            )
        }
        if not lost:
            break
        dependent.update(lost)
    retired_editions = {row.id for row in reports if row.id in dependent}
    if retired_editions:
        # A later human edit can also descend from a withdrawn turn.
        published = {
            (row.payload.get("edition") or {}).get("work_id") for row in reports
            if row.id not in dependent and row.payload.get("publication") == "published"
        }
        for row in actions:
            if row.kind == "report_choice" and row.payload.get("work_id") not in published:
                dependent.add(row.id)
        session.execute(delete(rows.ReceiptRecord).where(
            rows.ReceiptRecord.result["research_id"].as_string() == research.id,
            rows.ReceiptRecord.result["report_id"].as_string().in_(retired_editions),
        ).execution_options(synchronize_session=False))
    for row in removals:
        if getattr(row, "id", getattr(row, "variable_id", None)) in dependent:
            session.delete(row)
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
                    and (key != "delegations" or item.get("task_id") not in fully_withdrawn)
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
    retained = [run for run in carried if run.id not in dependent]
    return withdrawn, dependent, retired_artifacts, retained


def _replace_interruption(session, research, source, generation, link, cancelled):
    """Withdraw only the original disposition that depended on the edited reply."""
    from grammosaic.assistant.tasks.session import initialize_turn
    from grammosaic.research.user_messages import preserve_user_request

    if not link:
        return None
    parent = session.get(rows.TaskRow, link["task_id"])
    if not parent or parent.research_id != research.id:
        return link
    resolution = parent.payload.get("work_resolution") or {}
    resolved = (
        resolution.get("by") == {"task_id": source.id, "generation": generation}
        and resolution.get("generation") == link["generation"]
        and parent.generation == link["generation"] + int(parent.status == "stopped")
    )
    resumed = _consumed_reply(session, source, generation)
    cursor = session.get(rows.TaskThreadRow, source.id)
    borrowed = cursor and cursor.generation == generation and cursor.borrowed_from == link
    if not resolved and not (resumed or borrowed):
        return link
    # Only the explicit receipt of this answer survives a parent restart. A loan
    # alone applies to its original execution, never to a later attempt.
    if not resolved and not resumed and parent.generation != link["generation"]:
        return link
    if not resolved and parent.status not in {
        "queued",
        "running",
        "succeeded",
        "waiting_for_input",
    }:
        if resumed:
            parent.payload = {**parent.payload, "resumed_after": None}
            session.execute(
                delete(rows.TaskThreadRow).where(rows.TaskThreadRow.task_id == parent.id)
            )
        return link
    predecessor = {"task_id": parent.id, "generation": parent.generation}
    carried = background_work.pending_handoff(session, parent)
    preserve_user_request(session, parent)
    session.execute(delete(rows.TaskThreadRow).where(rows.TaskThreadRow.task_id == parent.id))
    parent.payload = {
        **parent.payload,
        "work_resolution": None,
        "updated_at": utc_now_iso(),
        "resumed_after": None,
    }
    if resumed:
        parent.payload = {
            **parent.payload,
            "result": None,
            "citation_locations": {},
            "citation_quantities": {},
            "error": None,
        }
    parent.version += 1
    # A completed wait already has its pending results bound to this generation.
    if (parent.payload.get("result") or {}).get("disposition") != "wait_background":
        if parent.status == "running":
            cancelled.add(parent.id)
        parent.generation += 1
        parent.status = "queued"
        background_work.handoff(carried, parent)
        initialize_turn(
            session, research, parent, source="host_continuation",
            message=parent.payload["question"], new_references=False,
            continuation_from={**predecessor, "reason": "replace_user_message"},
        )
    return {"task_id": parent.id, "generation": parent.generation}


def replace_message(store, owner, research_id, command):
    import hashlib
    import json

    from sqlalchemy import text

    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.assistant.tasks.session import initialize_turn, new_turn
    from grammosaic.assistant.tasks.store import (
        take_over_delegation,
        task_output,
        transferable_delegation,
    )
    from grammosaic.errors import ConflictError
    from grammosaic.research.user_messages import (
        latest_research_user_event,
        user_message_from_event,
    )
    from grammosaic.research.variable_references import save_definitions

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
        if receipt is None:
            return None
        task = session.get(rows.TaskRow, receipt.result["id"])
        if not task or task.research_id != research_id or task.payload.get("withdrawn"):
            raise ConflictError("这条消息已再次修改，请查看最新讨论。")
        return receipt.result

    with store.database.session() as session:
        store.service.require_owner(session, owner, research_id)
        if value := previous(session):
            return value, set()

        if latest_research_user_event(session, research_id) != command.event_id:
            raise ConflictError("只有研究中最新一条实际用户消息可以修改。")
        event = session.get(rows.EventRow, command.event_id)
        if not event.payload.get("replacement_tracking"):
            raise ConflictError("这条消息早于工作撤回记录，无法安全替换。")
        original = user_message_from_event(event)
    references = []
    definitions = {}
    for reference in command.references:
        existing = next((item for item in original.references if item.request == reference), None)
        references.append(
            existing.model_dump(mode="json")
            if existing is not None and reference.kind != "variable"
            else freeze_reference(
                store.service, owner, research_id, reference, definitions=definitions
            )
        )
    with store.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        research = store.service.owned(session, owner, research_id)
        if value := previous(session):
            return value, set()
        save_definitions(session, definitions)
        if latest_research_user_event(session, research_id) != command.event_id:
            raise ConflictError("只有研究中最新一条实际用户消息可以修改。")
        event = session.get(rows.EventRow, command.event_id)
        if not event.payload.get("replacement_tracking"):
            raise ConflictError("这条消息早于工作撤回记录，无法安全替换。")
        message = user_message_from_event(event)
        source = store.owned(session, owner, research_id, message.task_id)
        input_source = event.payload["data"]["source"]
        old_payload = source.payload
        answered_question_id = event.payload.get("answered_question_id")
        old_question = research.payload.get("question")
        title_origin = research.payload.get("title_origin") or {}
        manual_title = research.payload["title"] if title_origin.get("actor") == "user" else None
        cancelled, dependent, retired_artifacts, carried = withdraw(
            session,
            store,
            research,
            source,
            message.generation,
        )
        for reference in references:
            request = reference["request"]
            if request["kind"] == "variable" and request["measurement"]["id"] in dependent:
                raise ConflictError("修改后的消息不能引用即将撤回的加工变量。")
            if request["kind"] == "literature" and request.get("source_ref"):
                root = request["source_ref"].partition("#")[0]
                if root in dependent:
                    raise ConflictError("这处文献阅读将随原消息撤回，请改用仍保留的来源。")
                # A freshly attached position can survive while this turn's
                # correction of its author is itself withdrawn.
                from grammosaic.research.bibliography import selected_work

                works = research.payload.get("literature", [])
                if match := selected_work(works, request["source_ref"]):
                    reference["value"] = match[0]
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
        # A manual rename is independent even when it happens to equal a withdrawn draft.
        if manual_title is not None:
            research.payload = {
                **research.payload, "title": manual_title, "title_origin": title_origin,
            }
        if input_source == "initial_question" and old_question == message.text:
            from grammosaic.research.naming import display_title

            research.payload = {
                **research.payload,
                "title": display_title(research.payload),
                "question": command.text,
            }
        research.version += 1
        research.updated_at = utc_now_iso()
        store.service.revision(session, research, "replace_user_message")
        parent_id = source.id if message.generation > 1 else old_payload.get("parent_id")
        request = {
            **old_payload.get("request", {}),
            "question": command.text,
            "operation_id": command.operation_id,
            "references": body["references"],
            "recommendation_index": None,
            "parent_id": parent_id,
        }
        turn = old_payload.get("parent_turn") if message.generation == 1 else None
        if not turn:
            request.pop("parent_message_event_id", None)
        # A removed attachment must not reveal an older passive canvas
        # selection when this message is replaced.
        prior_reading = request.pop("viewing", None)
        if evidence_references(references):
            request.pop("reading_cleared", None)
        elif evidence_references(old_payload.get("references", [])) or prior_reading:
            request["reading_cleared"] = True
        interrupted = _replace_interruption(
            session,
            research,
            source,
            message.generation,
            old_payload.get("interrupted_work"),
            cancelled,
        )
        session.execute(delete(rows.TaskThreadRow).where(rows.TaskThreadRow.task_id.in_(cancelled)))
        predecessor = session.get(rows.TaskRow, parent_id) if parent_id else None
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
            extra={
                **({"interrupted_work": interrupted} if interrupted else {}),
                **({"mandate_changes": [
                    item for item in old_payload["mandate_changes"]
                    if item["message_event_id"] < message.event_id
                ]} if message.generation > 1 and old_payload.get("mandate_changes") else {}),
                **({"parent_turn": turn} if turn else {}),
                **(
                    {"inquiry_id": old_payload["inquiry_id"]}
                    if old_payload.get("inquiry_id")
                    else {}
                ),
            },
        )
        # Undoing a reply returns its mandate to the earlier holder, which can
        # already be stopped by the original handoff. Only rebind that same work.
        if (
            predecessor and old_payload.get("delegation_id")
            and old_payload["delegation_id"] == predecessor.payload.get("delegation_id")
            and (delegation := transferable_delegation(research, predecessor))
        ):
            take_over_delegation(
                research, predecessor, row, delegation, before_event=message.event_id,
            )
        initialize_turn(
            session,
            research,
            row,
            source=input_source,
            message=command.text,
            operation_id=command.operation_id,
            continuation_from={
                "task_id": predecessor.id,
                "generation": predecessor.generation,
                "reason": "research_action" if answered_question_id else "replace_user_message",
            }
            if predecessor
            else None,
        )
        background_work.handoff(carried, row)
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
        removed=session.info.get("knowledge_withdrawn")
    if removed:
        from grammosaic.research.knowledge.personal import finish_withdrawal
        finish_withdrawal(store.service)
    return result, cancelled
