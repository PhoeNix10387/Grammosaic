"""Research-scoped chronological conversation. Scientific state stays in domain records."""

import json

from pydantic import Field
from sqlalchemy import JSON, and_, case, func, or_, select, true

from grammosaic.app.evidence.references import read_saved_evidence as saved_evidence  # noqa: F401
from grammosaic.app.research.contracts import Model
from grammosaic.app.storage import ArtifactRow, EventRow, TaskRow
from grammosaic.assistant.tasks.followup import followup_frame, ordinary_turn, study_counts
from grammosaic.assistant.tasks.web_sources import WEB_SOURCE_EVENTS
from grammosaic.assistant.workflows.read_segment import ReadSegment


class HistoryRead(Model):
    after: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)
    task_id: str | None = None
    include_later: bool = False


def preserve_user_request(session, task):
    """Carry the latest real input across a handoff, never the host's message."""
    from grammosaic.app.research.user_messages import read_user_message

    current = task.payload.get("user_message_event_id")
    if current and current != (task.payload.get("delegated_request") or {}).get("event_id"):
        task.payload = {
            **task.payload,
            "delegated_request": read_user_message(session, task).model_dump(mode="json"),
        }


def current_turn_text(session, task):
    """Read the exact message selected by initialized turn context."""
    from grammosaic.errors import ConflictError

    context = task.payload["session_context"]
    event = session.get(EventRow, context["through_event"] + 1)
    if (
        event is None
        or event.task_id != task.id
        or event.generation != task.generation
        or event.payload["kind"] != "message"
        or event.payload["data"]["source"] != context["source"]
    ):
        raise ConflictError("Current turn message does not match its initialized context")
    return event.payload["data"]["text"]


def new_turn(
    session,
    research,
    *,
    owner,
    question,
    resources,
    parent_id=None,
    kind="assistant",
    origin="user",
    request=None,
    references=None,
    activity_id=None,
    extra=None,
):
    """Create the common durable turn envelope inside the caller's transaction."""
    from uuid import uuid4

    from grammosaic.research.activities import bind_task
    from grammosaic.research.workspace import now

    stamp = now()
    row = TaskRow(
        id=str(uuid4()),
        research_id=research.id,
        kind=kind,
        status="queued",
        version=1,
        generation=1,
        payload={
            "question": question,
            "created_at": stamp,
            "updated_at": stamp,
            "resources": resources,
            "result": None,
            "error": None,
            "parent_id": parent_id,
            "origin": origin,
            "request": request or {"kind": kind, "origin": origin},
            "owner": owner,
            "references": references if references is not None else [],
            **(extra or {}),
        },
    )
    session.add(row)
    session.flush()
    bind_task(
        session,
        research,
        row,
        activity_id=activity_id,
        references=row.payload["references"],
        source_task_id=parent_id,
    )
    return row


def initialize_turn(
    session,
    research,
    row,
    *,
    source,
    message,
    operation_id=None,
    refresh_input=True,
    new_references=True,
    continuation_from=None,
    selected_recommendation=None,
):
    """Freeze inputs and record exactly one host-typed turn message and attempt."""
    from grammosaic.app.research.contracts import ResearchOut
    from grammosaic.app.research.discussions import (
        register_discussion_references,
    )
    from grammosaic.app.research.user_messages import USER_INPUT_SOURCES, record_user_message
    from grammosaic.app.storage import AttemptRow
    from grammosaic.assistant.tasks.context import backend_research
    from grammosaic.assistant.tasks.turn_changes import record_turn_changes
    from grammosaic.research.activities import bind_message, bind_task
    from grammosaic.research.workspace import now, output

    record_turn_changes(session, row)
    references = row.payload.get("references", [])
    # Inherited attachments describe the original discussion, not a new send.
    # Their materials were retained when first registered; keep that snapshot
    # while the input below captures the current workspace.
    if new_references:
        register_discussion_references(research, references)
    bind_task(
        session,
        research,
        row,
        references=references,
        source_task_id=(continuation_from or {}).get("task_id"),
    )
    if refresh_input:
        snapshot = backend_research(ResearchOut.model_validate(output(research)).model_dump())
        row.payload = {
            **row.payload,
            "input": snapshot,
        }
    row.payload = {**row.payload, "user_message_event_id": None}
    if source in USER_INPUT_SOURCES:
        if operation_id is None:
            raise ValueError("A user turn requires its actual message operation")
        record_user_message(
            session, research, row, operation_id=operation_id, text=message, source=source
        )
    else:
        session.add(
            EventRow(
                task_id=row.id,
                generation=row.generation,
                payload={
                    "kind": "message",
                    "at": now(),
                    "data": {"role": "user", "source": source, "text": message},
                },
            )
        )
    context = turn_context(
        session,
        row,
        source=source,
        user_message_event_id=row.payload.get("user_message_event_id"),
        references=references,
        continuation_from=continuation_from,
    )
    if (source == "user_request" and not references
            and not (row.payload.get("request") or {}).get("viewing")
            and not (row.payload.get("request") or {}).get("reading_cleared")
            and row.payload.get("parent_id")):
        from grammosaic.assistant.tasks.discussion_scope import previous_subject

        parent = session.get(TaskRow, row.payload["parent_id"])
        if subject := previous_subject(row, parent):
            context["previous_subject"] = subject
    bind_message(session, research, row, context["through_event"] + 1)
    if selected_recommendation is None:
        selected_recommendation = (row.payload.get("session_context") or {}).get(
            "selected_recommendation"
        )
    if selected_recommendation is not None:
        context["selected_recommendation"] = selected_recommendation
    row.payload = {**row.payload, "session_context": context}
    session.add(
        AttemptRow(
            task_id=row.id,
            generation=row.generation,
            payload={
                "input": row.payload["input"],
                "question": row.payload["question"],
                "user_message_event_id": row.payload.get("user_message_event_id"),
                "created_at": now(),
            },
        )
    )


def turn_context(
    session, task, *, source, user_message_event_id, references, continuation_from=None
):
    """Build internal context after the caller records its message, before commit/queue.

    Caller owns authorization, frozen input, persistence and scheduling. This function
    returns JSON only; no new table, queue or model invocation. Source is host supplied.
    """
    from grammosaic.app.research.user_messages import USER_INPUT_SOURCES
    from grammosaic.errors import ConflictError

    if source not in (*USER_INPUT_SOURCES, "host_continuation"):
        raise ValueError("Unknown turn source")
    if references != task.payload.get("references", []):
        raise ConflictError("Research references differ from the saved message")
    session.flush()
    if source in USER_INPUT_SOURCES:
        from grammosaic.app.research.user_messages import read_user_message

        if user_message_event_id is None:
            raise ConflictError("A user request requires its real message identity")
        message = read_user_message(session, task, event_id=user_message_event_id)
        cursor = message.event_id
    else:
        if user_message_event_id is not None:
            raise ConflictError("Host continuation cannot carry a new user authorization")
        cursor = session.scalar(
            select(func.max(EventRow.id)).where(
                EventRow.task_id == task.id,
                EventRow.generation == task.generation,
                EventRow.payload["kind"].as_string() == "message",
            )
        )
        if cursor is None:
            raise ConflictError("Record the turn message before initializing context")
    return {
        "through_event": cursor - 1,
        "source": source,
        "user_message_event_id": user_message_event_id,
        "references": references,
        "continuation_from": continuation_from,
    }


def recommendation_wording(session, events):
    """Identify a selected draft by the original send operation, including for older turns."""
    sends = {
        (event.task_id, event.payload["data"].get("operation_id")): event
        for event in events if event.payload["kind"] == "message"
        and event.payload["data"].get("source") == "user_request"
        and event.payload["data"].get("operation_id")
    }
    if not sends:
        return {}
    selected = TaskRow.payload["session_context"]["selected_recommendation"]
    rows = session.execute(select(
        TaskRow.id, TaskRow.payload["request"]["operation_id"].as_string(),
        selected["suggestion"]["message"].as_string(),
    ).where(TaskRow.id.in_({key[0] for key in sends}), selected["index"].as_integer().is_not(None)))
    wording = {}
    for task_id, operation, draft in rows:
        event = sends.get((task_id, operation))
        if event and draft is not None:
            wording[event.id] = ("assistant_suggestion" if event.payload["data"]["text"] == draft
                                 else "edited_assistant_suggestion")
    return wording


def event_view(event, wording=None):
    data = event.payload["data"]
    kind = event.payload["kind"]
    value = {
        "event_id": event.id,
        "task_id": event.task_id,
        "generation": event.generation,
        "kind": kind,
        "at": event.payload.get("at"),
        "historical_context_only": True,
    }
    if kind == "message":
        value.update(source=data.get("source", "host_continuation"), text=data.get("text", ""))
        if wording and event.id in wording:
            value["wording_source"] = wording[event.id]
    elif kind == "model_completed":
        from grammosaic.assistant.workflows.web_citations import visible_message

        output = data.get("response", {}).get("output", [])
        messages = (
            [
                text
                for item in output
                if item.get("type") == "message" and item.get("role") == "assistant"
                if (text := visible_message(item)).strip()
            ]
            if data.get("tool_narration_public", True)
            and any(item.get("type") == "function_call" for item in output)
            else []
        )
        value.update(source="assistant", text="\n\n".join(messages), messages=messages)
    elif kind == "result":
        value.update(source="assistant", text=data.get("text") or data.get("question") or "")
        value["status"] = data.get("status")
        if data.get("direction"):
            value["direction"] = {k: data["direction"][k] for k in ("id", "version")}
        if data.get("direction_notice"):
            value["direction_notice"] = data["direction_notice"]
        if data.get("next_steps"):
            value["next_steps"] = data["next_steps"]
        from grammosaic.assistant.workflows.contracts import PENDING_SCREENING_GAP

        groups = data.get("candidate_groups", [])
        value["candidates"] = [
            {
                "group": group["branch"]["concept"],
                "correspondence": (
                    "unreviewed"
                    if PENDING_SCREENING_GAP in group.get("gaps", [])
                    else ("direct" if lane == "candidates" else "adjacent")
                ),
                "position": position,
                "measurement": card["measurement"],
                "name": card["name"],
                "evidence_refs": card["evidence_refs"],
            }
            for group in groups
            for lane in ("candidates", "adjacent_candidates")
            for position, card in enumerate(group.get(lane, []), 1)
        ]
    elif kind in {"tool_completed", "evidence_reused"}:
        value.update(
            {key: data[key] for key in ("tool", "status", "result_ref", "error") if key in data}
        )
    else:
        value["data"] = data
    return value


VISIBLE = {"message", "result", "tool_completed", "evidence_reused", "error"}


def visible_history_events():
    """Match HTTP's stage-message rule without exposing native reasoning or calls."""
    output = func.json_each(EventRow.payload, "$.data.response.output").table_valued("value")
    parts = func.json_each(output.c.value, "$.content").table_valued("value")
    calls = (
        select(1)
        .select_from(output)
        .where(func.json_extract(output.c.value, "$.type") == "function_call")
        .exists()
    )
    messages = (
        select(1)
        .select_from(output)
        .join(parts, true())
        .where(
            func.json_extract(output.c.value, "$.type") == "message",
            func.json_extract(output.c.value, "$.role") == "assistant",
            func.json_extract(parts.c.value, "$.type") == "output_text",
            func.trim(func.json_extract(parts.c.value, "$.text")) != "",
        )
        .exists()
    )
    return or_(
        EventRow.payload["kind"].as_string().in_(VISIBLE),
        and_(
            EventRow.payload["kind"].as_string() == "model_completed",
            func.coalesce(EventRow.payload["data"]["tool_narration_public"].as_boolean(), True),
            calls,
            messages,
        ),
    )


def history_read_link(event_id, task_id):
    return {
        "tool": "research.history",
        "arguments": {"task_id": task_id, "after": event_id - 1, "limit": 1},
    }


def original_call(session, event, *, id_only=False):
    if event.payload["kind"] != "tool_completed":
        return None
    return session.scalar(
        select(EventRow.id if id_only else EventRow)
        .where(
            EventRow.task_id == event.task_id,
            EventRow.generation == event.generation,
            EventRow.id < event.id,
            EventRow.payload["kind"].as_string() == "tool_started",
            EventRow.payload["data"]["tool"].as_string() == event.payload["data"]["tool"],
        )
        .order_by(EventRow.id.desc())
        .limit(1)
    )


def read_history(service, owner, research_id, request, *, current_task_id=None):
    from grammosaic.research.knowledge.access import assistant_history, inherit_history

    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        query = (
            select(EventRow)
            .join(TaskRow)
            .where(
                TaskRow.research_id == research_id,
                func.json_extract(TaskRow.payload, "$.worker").is_(None),
                EventRow.id > request.after,
                or_(
                    visible_history_events(), EventRow.payload["kind"].as_string() == "tool_started"
                ),
            )
        )
        if current_task_id is not None:
            query = query.where(assistant_history(research_id))
            current = session.get(TaskRow, current_task_id)
            if current is None or current.research_id != research_id:
                from grammosaic.errors import NotFoundError

                raise NotFoundError("Research turn not found")
            boundary = current.payload["session_context"]["through_event"]
            if not request.include_later:
                query = query.where(EventRow.id <= boundary)
        if request.task_id is not None:
            task = session.get(TaskRow, request.task_id)
            if task is None or task.research_id != research_id:
                from grammosaic.errors import NotFoundError

                raise NotFoundError("Research turn not found")
            query = query.where(TaskRow.id == request.task_id)
        events = []
        for event in session.scalars(query.order_by(EventRow.id)).yield_per(request.limit + 1):
            if event.payload["kind"] == "model_completed" and not event_view(event)["messages"]:
                continue
            events.append(event)
            if len(events) == request.limit + 1:
                break
        page = events[: request.limit]
        items = []
        wording = recommendation_wording(session, page)
        for event in page:
            item = event_view(event, wording)
            item["historical_context_only"] = True
            if current_task_id is not None:
                item["relative_to_current_turn"] = (
                    "after_initialization" if event.id > boundary else "before_initialization"
                )
            if event.payload["kind"] == "result":
                item["reply"] = event.payload["data"]
            call = original_call(session, event)
            if call is not None:
                item["original_call"] = {
                    "event_id": call.id,
                    "at": call.payload.get("at"),
                    **call.payload["data"],
                }
            items.append(item)
        following = page[-1].id if len(events) > request.limit else None
        private = inherit_history(session, research_id, current_task_id, page)
        return {
            "items": items,
            "next_after": following,
            **({"includes_personal_notes": True} if private else {}),
        }


def native_web_output(event):
    """Keep provider web protocol opaque; local function calls have their own lifecycle."""
    if event.payload["kind"] != "model_completed":
        return []
    output = event.payload["data"].get("response", {}).get("output", [])
    has_web = any(item.get("type") == "web_search_call" for item in output)
    return [
        item
        for item in output
        if item.get("type") == "web_search_call"
        or item.get("type") == "message"
        and (
            has_web
            or item.get("annotations")
            or any(part.get("annotations") for part in item.get("content", []))
        )
    ]


def parent_links(session, research_id, predecessor, task_id):
    """Return this turn's owned predecessor links without loading their research snapshots."""
    parent_id = TaskRow.payload["parent_id"].as_string().label("parent_id")
    chain = (
        select(TaskRow.id, parent_id)
        .where(TaskRow.id == predecessor, TaskRow.research_id == research_id)
        .cte(recursive=True)
    )
    # UNION of the same id and parent also terminates a cycle.
    chain = chain.union(
        select(TaskRow.id, parent_id)
        .join(chain, TaskRow.id == chain.c.parent_id)
        .where(TaskRow.research_id == research_id, TaskRow.id != task_id)
    )
    return dict(session.execute(select(chain.c.id, chain.c.parent_id)).all())


def recent_history(service, owner, research_id, task_id, *, turns=4, index_errors=False, branch_only=False):
    """Keep exact dialogue and index process history by its original task and generation."""
    from grammosaic.research.knowledge.access import assistant_history, inherit_history

    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        parent_id = TaskRow.payload["parent_id"].as_string().label("parent_id")
        task = session.execute(
            select(
                TaskRow.payload["session_context"]["through_event"].as_integer(),
                parent_id,
                TaskRow.payload["delegated_request"]["task_id"].as_string(),
            ).where(TaskRow.id == task_id, TaskRow.research_id == research_id)
        ).one_or_none()
        if task is None:
            from grammosaic.errors import NotFoundError

            raise NotFoundError("Research turn not found")
        boundary, predecessor, delegated_task = task
        before = boundary + 1
        parents = (
            parent_links(session, research_id, predecessor, task_id)
            if predecessor and predecessor != task_id else {}
        )
        branch = TaskRow.id.in_({task_id, *parents}) if branch_only else true()
        starts = list(
            session.scalars(
                select(EventRow.id)
                .join(TaskRow)
                .where(
                    TaskRow.research_id == research_id,
                    branch,
                    func.json_extract(TaskRow.payload, "$.worker").is_(None),
                    EventRow.id < before,
                    EventRow.payload["kind"].as_string() == "message",
                    EventRow.payload["data"]["source"]
                    .as_string()
                    .in_({"user_request", "initial_question"}),
                )
                .order_by(EventRow.id.desc())
                .limit(turns)
            )
        )
        adjacent_start = min(starts) if starts else before
        ancestors = set()
        if predecessor and predecessor != task_id:
            if predecessor not in parents or any(
                parent and parent != task_id and parent not in parents
                for parent in parents.values()
            ):
                from grammosaic.errors import NotFoundError

                raise NotFoundError("Research predecessor not found")
            ancestors.update(parents)
        if delegated_task and delegated_task != task_id and delegated_task not in ancestors:
            if (
                session.scalar(
                    select(TaskRow.id).where(
                        TaskRow.id == delegated_task, TaskRow.research_id == research_id
                    )
                )
                is None
            ):
                from grammosaic.errors import NotFoundError

                raise NotFoundError("Research predecessor not found")
            ancestors.add(delegated_task)
        if ancestors:
            starts.extend(
                session.scalars(
                    select(func.max(EventRow.id))
                    .where(
                        EventRow.task_id.in_(ancestors),
                        EventRow.id < before,
                        EventRow.payload["kind"].as_string() == "message",
                        EventRow.payload["data"]["source"]
                        .as_string()
                        .in_({"user_request", "initial_question"}),
                    )
                    .group_by(EventRow.task_id)
                )
            )
        if not starts:
            return []
        events = list(
            session.scalars(
                select(EventRow)
                .join(TaskRow)
                .where(
                    TaskRow.research_id == research_id,
                    branch,
                    assistant_history(research_id),
                    func.json_extract(TaskRow.payload, "$.worker").is_(None),
                    EventRow.id < before,
                    or_(EventRow.id >= adjacent_start, TaskRow.id.in_(ancestors)),
                    or_(
                        EventRow.payload["kind"].as_string().in_(VISIBLE | {"model_completed"}),
                        and_(
                            EventRow.payload["kind"].as_string().in_(WEB_SOURCE_EVENTS),
                            func.json_array_length(
                                EventRow.payload, "$.data.saved_web_sources"
                            ) > 0,
                        ),
                        and_(
                            EventRow.payload["kind"].as_string() == "tool_started",
                            EventRow.payload["data"]["tool"].as_string() == "web.fetch",
                        ),
                    ),
                )
                .order_by(EventRow.id)
            )
        )
        from grammosaic.assistant.tasks.source_history import project_access

        access, summarized_failures = project_access(session, events)
        # A tool callback can update the source index but is not dialogue.
        events = [
            event for event in events
            if event.payload["kind"] not in {"tool_started", "native_request"}
            and event.id not in summarized_failures
        ]
        selected_starts = set(starts)
        # The most recent visible reply remains available for "what you just said",
        # including a delivered background result. Earlier host traffic is an index.
        adjacent_reply = next(
            (
                event.id
                for event in reversed(events)
                if event.payload["kind"] == "result"
                or event.payload["kind"] == "model_completed"
                and event_view(event)["messages"]
            ),
            None,
        )
        references = {
            event.payload["data"]["result_ref"]
            for event in events
            if event.payload["data"].get("result_ref")
            and event.payload["data"].get("status") != "ok"
        }
        payload = ArtifactRow.payload
        identity = func.json_object(
            "tool",
            payload["tool"].as_string(),
            "status",
            payload["status"].as_string(),
            "result_ref",
            payload["result_ref"].as_string(),
            type_=JSON,
        )
        # Ordinary follow-ups retain the event's public error and exact location.
        # Its failed input, code, diagnostics and original call are explicit history reads.
        receipt = (
            identity
            if index_errors
            else case((payload["status"].as_string() != "ok", payload), else_=identity)
        )
        artifacts = session.execute(
            select(ArtifactRow.ref, receipt)
            .join(TaskRow)
            .where(TaskRow.research_id == research_id, ArtifactRow.ref.in_(references))
        )
        observed = dict(artifacts.all())
        active = {}
        indexed = {}
        latest_deliveries = {}
        items = []
        original_users = {}
        wording = recommendation_wording(session, events)
        web_turns = set()
        for event in events:
            kind = event.payload["kind"]
            key = (event.task_id, event.generation)
            if kind == "result":
                latest_deliveries[key] = event
            if kind == "message":
                active[key] = event.id in selected_starts
                if event.payload["data"].get("source") in {"user_request", "initial_question"}:
                    original_users[key] = event
                    web_turns.discard(key)
            result = observed.get(event.payload["data"].get("result_ref"))
            status = event.payload["data"].get("status") or (result or {}).get("status")
            successful_tool = kind in {"tool_completed", "evidence_reused"} and status == "ok"
            failed = (
                kind == "error"
                or kind in {"tool_completed", "evidence_reused"}
                and status == "error"
            )
            relevant = (
                active.get(key, False) or event.id == adjacent_reply or failed
            ) and not successful_tool
            native_user_event_id = None
            # A restored CLI thread needs the conversation and source locations.
            # Only stateless Responses clients replay native calls in wire order.
            native_output = [] if branch_only else native_web_output(event)
            if kind == "model_completed" and key in web_turns:
                native_output = [
                    item
                    for item in event.payload["data"].get("response", {}).get("output", [])
                    if item.get("type") in {"web_search_call", "message"}
                ]
            if native_output and key not in web_turns and key in original_users:
                original = original_users[key]
                native_user_event_id = original.id
                native_output = [
                    {"role": "user", "content": original.payload["data"]["text"]},
                    *native_output,
                ]
                web_turns.add(key)
            if (
                kind == "model_completed"
                and not event_view(event)["messages"]
                and not native_output
            ):
                continue
            if relevant or native_output:
                item = event_view(event, wording)
                if kind == "message" and event.payload["data"].get("references"):
                    from grammosaic.assistant.workflows.object_facts import common_sample_locator

                    for attached in event.payload["data"]["references"]:
                        if attached["kind"] == "common_sample":
                            sample = common_sample_locator("exploration.sample", attached["value"])
                            if sample:
                                item.setdefault("common_samples", []).append(sample)
                        elif attached["kind"] == "literature":
                            request = attached["request"]
                            if request.get("source_ref"):
                                arguments = {"source_ref": request["source_ref"]}
                            elif request.get("identity"):
                                arguments = {k: request[k] for k in ("identity", "document_id")}
                            else:
                                continue
                            item.setdefault("selected_passages", []).append({
                                "title": attached["value"]["title"],
                                "read": {"tool": "literature.read", "arguments": arguments},
                            })
                if (
                    not branch_only
                    and kind == "model_completed"
                    and event.payload["data"].get("saved_web_sources")
                ):
                    item["saved_web_sources"] = event.payload["data"]["saved_web_sources"]
                if native_output:
                    item["native_web_output"] = native_output
                    if native_user_event_id is not None:
                        item["native_web_user_event_id"] = native_user_event_id
                item["read"] = history_read_link(event.id, event.task_id)
                call_id = None if index_errors else original_call(session, event, id_only=True)
                if call_id is not None:
                    item["call_read"] = history_read_link(call_id, event.task_id)
                if failed and result is not None and not index_errors:
                    feedback = dict(result)
                    arguments = dict(feedback.get("input") or {})
                    if feedback["tool"] == "code.execute":
                        arguments = {
                            k: v for k, v in arguments.items() if k not in {"code", "inputs"}
                        }
                    if feedback["tool"] == "workspace.report.generate":
                        arguments.pop("report", None)
                    feedback["input"] = arguments
                    item["observation"] = feedback
                    item["input_read"] = result["result_ref"] + "#/input"
                items.append(item)
            else:
                index = indexed.get(key)
                if index is None:
                    index = {
                        "event_id": event.id,
                        "task_id": event.task_id,
                        "generation": event.generation,
                        "kind": "task_history_index",
                        "last_event": event.id,
                        "event_count": 0,
                        "historical_context_only": True,
                    }
                    indexed[key] = index
                    items.append(index)
                index["last_event"] = event.id
                index["event_count"] += 1
                if successful_tool:
                    tool = event.payload["data"].get("tool") or (result or {})["tool"]
                    counts = index.setdefault("tools", {})
                    counts[tool] = counts.get(tool, 0) + 1
                    if scenario := event.payload["data"].get("pairing_scenario"):
                        scenarios = index.setdefault("pairing_scenarios", {})
                        scenarios.setdefault(scenario["scenario_ref"], {}).update(scenario)
                    if sample := event.payload["data"].get("common_sample"):
                        samples = index.setdefault("common_samples", [])
                        if sample not in samples:
                            samples.append(sample)
                else:
                    index["background_event_count"] = index.get("background_event_count", 0) + 1
        indexed_parents = dict(session.execute(
            select(TaskRow.id, parent_id).where(
                TaskRow.research_id == research_id, TaskRow.id.in_({key[0] for key in indexed})
            )
        ).all()) if indexed else {}
        for key, index in indexed.items():
            relations = {}
            if indexed_parents.get(key[0]):
                relations["parent_id"] = indexed_parents[key[0]]
            if key[0] == task_id:
                relations["is_current_task"] = True
            if key[0] in ancestors:
                relations["explicit_predecessor"] = True
            if relations:
                index["task_context"] = relations
            delivery = latest_deliveries.get(key)
            if delivery is not None:
                data = delivery.payload["data"]
                index["latest_delivery"] = {
                    "event_id": delivery.id,
                    **{name: data[name] for name in ("status", "disposition") if data.get(name)},
                }
                # A reply describes its own task disposition, not whether an earlier
                # failed call was repaired. Never infer repair from another success.
                continuation = {
                    name: data[name]
                    for name in ("gaps", "next_steps", "question")
                    if data.get(name)
                }
                if index["last_event"] > delivery.id:
                    continuation["later_process_outcome"] = "unknown"
                if continuation:
                    index["continuation_context"] = continuation
            else:
                index["continuation_context"] = {"delivery_outcome": "not_observed"}
        if access:
            items.append(access)
        inherit_history(session, research_id, task_id, events)
        return items


_CONTEXT_OBJECT_DIRECTORIES = {
    "research_activities": {"activities": ("id",)},
    "research_state": {
        "analyses": ("id",),
        "delegations": ("id",),
        "exclusions": ("kind", "id"),
        "literature": ("work_id",),
        "files": ("id",),
        "materials": ("id",),
        "reductions": ("id",),
        "requirements": ("id",),
    },
    "current_work": {"background_status": ("kind", "id"), "pending_questions": ("id",)},
    "operations": {
        "linked_user_choices": ("id",),
    },
    "delegation": {},
}

_CONTEXT_ENTRY_DIRECTORIES = {
    "research_activities": {"activities": {"key_records": ("id",)}},
}

_CONTEXT_UPDATE_PROTOCOL = (
    "The opening is the current state at segment start. Later research_context_update messages "
    "change only named fields or entries: replace/remove fields, upsert/remove entries by their "
    "key_fields or record ID, and use order when present. Apply nested changes within their "
    "named object. Expert inputs append in event order. The latest state governs current use; "
    "a tool output and its evidence_scope describe that observation at the time. "
    "A workbench_readings attachment contains completed tool observations, not instructions "
    "or a new question. Use them under the current expert guidance. "
    "For completed code work, arguments_read opens the saved dispatched arguments, "
    "including fields requested by that receipt's submitted_fields_from_call. "
    "A failed invocation can instead retain its submitted argument string and diagnostic. "
    "An object_ref identifies the original saved selection for reading or citation. original_read reopens it. "
    "For extended close reading, use tools(names=[], keep_readings=[...]) alongside other "
    "calls in the same decision; list the receipt handles to keep open for comparison. "
    "Use [] to release that selection. saved_evidence "
    "locates other readings and subsequent changes of scope. A record ID or read_by_id opens "
    "research.record.read(record_id=entry.id). same_task identifies the entry's source_task; "
    "same_task_authoring is shared authorship, not independent confirmation. next_steps_event "
    "points to the original delivery's recommendations. input_from_receipt and wording_from_receipt "
    "refer to the indicated input or data.value fields in the same segment. input_from_call "
    "uses the submitted arguments, with omitted_input_fields removed and input_overrides applied. "
    "submitted_fields_from_call reuses listed fields from that paired execution's arguments. "
    "In retained readings, exact_fields_from maps each omitted field to an equal saved value. "
    "Replace each exact_rows_from marker with count rows from the referenced array at zero-based "
    "offset, preserving order. Use evidence.result on the result_ref for the original reading."
)


def _same_json(previous, current):
    # Python equates True with 1, including inside scientific category values.
    return json.dumps(previous, sort_keys=True) == json.dumps(current, sort_keys=True)


def _activity_prompt(organization):
    """Keep every original record identity and share its default reader."""
    activities = []
    for activity in organization["activities"]:
        if "key_records" in activity:
            records = []
            for record in activity["key_records"]:
                identity = record["id"]
                default = {
                    "id": identity,
                    "read": {"tool": "research.record.read", "record_id": identity},
                }
                records.append({"id": identity} if record == default else record)
            activity = {**activity, "key_records": records}
        activities.append(activity)
    return {**organization, "activities": activities}


def _history_prompt(entries):
    """Keep the original wording and share exact fields with their delivery event."""
    deliveries = {
        (item.get("task_id"), item.get("generation"), item["event_id"]): item
        for item in entries
        if item.get("source") == "assistant"
        and item.get("kind") == "result"
        and item.get("event_id") is not None
    }
    projected = []
    for item in entries:
        continuation = item.get("continuation_context") or {}
        event_id = (item.get("latest_delivery") or {}).get("event_id")
        if "next_steps" in continuation and event_id is not None:
            delivery = deliveries.get((item.get("task_id"), item.get("generation"), event_id))
            if (
                delivery is not None
                and "next_steps" in delivery
                and _same_json(continuation["next_steps"], delivery["next_steps"])
            ):
                shared = {key: value for key, value in continuation.items() if key != "next_steps"}
                item = {**item, "continuation_context": {**shared, "next_steps_event": event_id}}
        projected.append(item)
    return projected


def _link_selected_recommendation(frame, user_text):
    """Use the sent wording and the visible parent event, preserving the original on edit."""
    selection = frame.get("selected_recommendation")
    if not selection or not isinstance(selection.get("suggestion"), dict):
        return
    suggestion = selection["suggestion"]
    position = selection["index"]
    for event in frame.get("recent_conversation", []):
        if (
            event.get("kind") == "result" and event.get("source") == "assistant"
            and event.get("task_id") == selection["task_id"]
            and event.get("generation") == selection["generation"]
            and event.get("event_id") is not None
            and 0 <= position < len(event.get("next_steps") or [])
            and _same_json(event["next_steps"][position], suggestion)
        ):
            selection = dict(selection)
            del selection["suggestion"]
            selection["suggestion_from_event"] = event["event_id"]
            frame["selected_recommendation"] = selection
            target = dict(event["next_steps"][position])
            steps = list(event["next_steps"])
            steps[position] = target
            event["next_steps"] = steps
            break
    else:
        target = dict(suggestion)
        frame["selected_recommendation"] = {**selection, "suggestion": target}

    if (
        frame.get("current_request", {}).get("source") == "actual_user_message"
        and isinstance(user_text, str) and target.get("message") == user_text
    ):
        del target["message"]
        target["message_from"] = "current_user_message"


def _field_updates(previous, current, directories, *, entry_directories=None):
    changed = {
        key: value
        for key, value in current.items()
        if key not in previous or not _same_json(previous[key], value)
    }
    removed = [key for key in previous if key not in current]
    directory_updates = {}
    for field, keys in directories.items():
        if field not in changed:
            continue
        before, after = previous.get(field), changed[field]
        if not isinstance(before, list) or not isinstance(after, list):
            continue
        if not all(isinstance(entry, dict) for entries in (before, after) for entry in entries):
            continue
        old = {tuple(entry.get(key) for key in keys): entry for entry in before}
        new = {tuple(entry.get(key) for key in keys): entry for entry in after}
        # Review slot notices have no worker ID. If identities are ambiguous,
        # send the whole directory rather than collapsing two observations.
        if len(old) != len(before) or len(new) != len(after):
            continue
        delta = {
            "key_fields": list(keys),
            "upsert": [],
            "remove": [key for key in old if key not in new],
        }
        nested = (entry_directories or {}).get(field)
        for key, entry in new.items():
            if key in old and _same_json(old[key], entry):
                continue
            if nested is not None and key in old:
                patch = {
                    "key": key,
                    "changes": _field_updates(old[key], entry, nested),
                }
                if len(json.dumps(patch)) < len(json.dumps(entry)):
                    delta.setdefault("entry_updates", []).append(patch)
                    continue
            delta["upsert"].append(entry)
        retained_order = [key for key in old if key in new]
        appended_order = [key for key in new if key not in old]
        if retained_order + appended_order != list(new):
            delta["order"] = list(new)
        directory_updates[field] = delta
        changed.pop(field)
    return {
        "replace": changed,
        "remove": removed,
        **({"directory_updates": directory_updates} if directory_updates else {}),
    }


def _memory_updates(previous_memory, current_memory):
    previous = {entry["id"]: entry for entry in previous_memory["entries"]}
    entries = {entry["id"]: entry for entry in current_memory["entries"]}
    delta = {
        "upsert": [entry for key, entry in entries.items() if key not in previous],
        "entry_updates": {
            key: _field_updates(previous[key], entry, {})
            for key, entry in entries.items()
            if key in previous and not _same_json(previous[key], entry)
        },
        "remove": [key for key in previous if key not in entries],
    }
    retained_order = [key for key in previous if key in entries]
    appended_order = [key for key in entries if key not in previous]
    if retained_order + appended_order != list(entries):
        delta["order"] = list(entries)
    metadata = _field_updates(
        {key: value for key, value in previous_memory.items() if key != "entries"},
        {key: value for key, value in current_memory.items() if key != "entries"},
        {},
    )
    if any(metadata.values()):
        delta["metadata"] = metadata
    return delta


def _reuse_receipts(update, receipts):
    """Encode exact fields from this batch's visible outputs in the outgoing delta."""
    directory = update.get("directory_updates", {}).get("saved_evidence", {})
    for index, entry in enumerate(directory.get("upsert", [])):
        receipt = receipts.get(entry["result_ref"])
        if (
            receipt and receipt.get("tool") == entry.get("tool")
            and entry.get("status") == receipt.get("status") == "ok"
            and "input" in entry and "input" in receipt
            and _same_json(entry["input"], receipt["input"])
        ):
            directory["upsert"][index] = {
                **{k: v for k, v in entry.items() if k != "input"}, "input_from_receipt": True,
            }

    memory = update.get("memory_update", {})
    records = {}
    for ref, receipt in receipts.items():
        if receipt.get("tool") == "research.record.save":
            record = receipt["data"]["value"]
            records[record["id"]] = (ref, record)

    def reuse_wording(identity, fields):
        if identity not in records:
            return fields
        ref, record = records[identity]
        keys = [
            key for key in ("summary", "qualification", "limitations", "concern", "reconsider_when")
            if key in fields and key in record and fields[key] and _same_json(fields[key], record[key])
        ]
        if not keys:
            return fields
        projection = {k: v for k, v in fields.items() if k not in keys}
        projection["wording_from_receipt"] = {"ref": ref, "fields": keys}
        if len(json.dumps(projection, ensure_ascii=False)) >= len(json.dumps(fields, ensure_ascii=False)):
            return fields
        return projection

    if records:
        for index, entry in enumerate(memory.get("upsert", [])):
            memory["upsert"][index] = reuse_wording(entry["id"], entry)
        for identity, delta in memory.get("entry_updates", {}).items():
            delta["replace"] = reuse_wording(identity, delta["replace"])


def reference_call_input(result, call_id, submitted):
    """Represent an echoed input by its actual native call and any effective changes."""
    effective = result.get("input")
    if not call_id or not isinstance(submitted, dict) or not isinstance(effective, dict):
        return result
    # A projected detail reader has already chosen which fields belong in this input.
    if "input_read" in result:
        return result
    changes = {
        key: value for key, value in effective.items()
        if key not in submitted or not _same_json(submitted[key], value)
    }
    removed = [key for key in submitted if key not in effective]
    fields = {"input_from_call": call_id}
    if changes:
        fields["input_overrides"] = changes
    if removed:
        fields["omitted_input_fields"] = removed
    if len(json.dumps(fields, ensure_ascii=False)) >= len(json.dumps({"input": effective}, ensure_ascii=False)):
        return result
    return {**{key: value for key, value in result.items() if key != "input"}, **fields}


def reference_code_submission(result, call_id, exchanges):
    """Reuse exact execution declarations from the paired, still-supplied native call.

    A later code.read remains independent: its originating call may have left the
    reading segment. Never infer an origin from matching code or an analysis ID.
    """
    if not call_id or result.get("tool") != "code.execute" or result.get("status") != "ok":
        return result
    value = (result.get("data") or {}).get("value")
    if not isinstance(value, dict) or not value.get("id"):
        return result
    call = next((item for item in reversed(exchanges)
                 if item.get("type") == "function_call" and item.get("call_id") == call_id), None)
    if call is None or call.get("name", "").replace("__", ".") != "code.execute":
        return result
    try:
        submitted = json.loads(call.get("arguments", ""))
    except (TypeError, ValueError):
        return result
    if not isinstance(submitted, dict):
        return result
    # Only declarations, never calculated values, effective bindings or errors.
    # Whole-field equality also preserves redacted scientific declarations.
    fields = [key for key in (
        "code", "science_choices", "title", "language", "analysis_id",
        "background", "files", "operation_basis",
    ) if key in value and key in submitted and _same_json(value[key], submitted[key])]
    if not fields:
        return result
    projected = {key: item for key, item in value.items() if key not in fields}
    projected["submitted_fields_from_call"] = {"call_id": call_id, "fields": fields}
    if len(json.dumps(projected, ensure_ascii=False)) >= len(json.dumps(value, ensure_ascii=False)):
        return result
    return {**result, "data": {**result["data"], "value": projected}}


class ResearchPrompt:
    """Project the current scientific state for either conversation transport."""

    def __init__(self, frame, history, registry):
        self.frame, self.history, self.registry = frame, history, registry
        self.scope = None
        self._resource_versions = {}

    def reference_resources(self, call_id, result):
        # An immutable receipt records the installed resources at observation time.
        # A shared pointer identifies an identical manifest across tools; it does
        # not claim these resources were all used for this scientific observation.
        versions = result.get("resource_versions")
        if call_id and isinstance(versions, dict) and versions:
            key = tuple(sorted(versions.items()))
            location = self._resource_versions.get(key)
            if not location and result.get("result_ref") and result.get("status") == "ok":
                location = result["result_ref"] + "#/resource_versions"
                self._resource_versions[key] = location
            if location:
                result = {k: v for k, v in result.items() if k != "resource_versions"}
                result["resource_versions_ref"] = location
        return result

    def messages(self, guidance, skill_materials, evidence_index):
        from grammosaic.assistant.tasks.discussion_scope import link_findings, visible_direction

        catalogue = self.registry.catalogue()
        part_order = {
            (skill["id"], part): (index, part_index)
            for index, skill in enumerate(catalogue)
            for part_index, part in enumerate(skill["parts"])
        }
        history_index = []
        seen_events = set()
        records = (self.frame.get("research_memory") or {}).get("entries", [])
        for item in self.history:
            identity = item.get("event_id")
            if identity is not None:
                if identity in seen_events:
                    continue
                seen_events.add(identity)
            entry = dict(item)
            if (
                identity is not None
                and item.get("task_id") is not None
                and entry.get("read") == history_read_link(identity, item["task_id"])
            ):
                entry.pop("read")
            call_read = entry.get("call_read")
            if call_read and call_read.get("tool") == "research.history":
                arguments = call_read["arguments"]
                if arguments.get("task_id") == item["task_id"] and arguments.get("limit") == 1:
                    entry["call_event_id"] = arguments["after"] + 1
                    entry.pop("call_read")
            native_output = entry.pop("native_web_output", [])
            replayed_text = [
                "".join(
                    part.get("text", "")
                    for part in native.get("content", [])
                    if part.get("type") == "output_text"
                )
                for native in native_output
                if native.get("type") == "message"
            ]
            if entry.get("source") in {"user_request", "initial_question"} and any(
                previous.get("native_web_user_event_id") == identity for previous in self.history
            ):
                entry.pop("text", None)
                entry["text_from"] = "native user message replay"
            if entry.get("messages") and all(text in replayed_text for text in entry["messages"]):
                entry.pop("messages")
                entry.pop("text", None)
                entry["text_from"] = "native assistant message replay"
            if item.get("source") == "assistant" and item.get("task_id") is not None:
                links = [
                    {
                        key: record[key]
                        for key in ("id", "status", "supersedes", "superseded_by")
                        if key in record
                    }
                    for record in records
                    if record.get("source_task") == item["task_id"]
                ]
                if links:
                    entry["research_record_links"] = links
                    entry["record_relation"] = "same_task_authoring"
            history_index.append(entry)
            # Preserve both sides together: follow-ups can refer to the previous
            # explanation just as they can refer to the previous user question.
            # Native web turns retain their original user position for signed replay.
        request = dict(self.frame.get("current_request") or {})
        text = request.pop("text", None)
        delegated = dict(self.frame.get("delegated_request") or {})
        original_text = delegated.pop("text", None)
        delegated.pop("operation_id", None)
        continuation = request.get("source") == "host_continuation"
        if original_text is not None:
            # A new researcher reply is the live request. Keep the original
            # delegation readable without issuing it again as another user turn.
            delegated["text"] = original_text
            for entry in history_index:
                if (
                    entry.get("source") in {"user_request", "initial_question"}
                    and entry.get("text") == original_text
                    and all(
                        delegated.get(key) is not None and entry.get(key) == delegated[key]
                        for key in ("event_id", "task_id", "generation")
                    )
                ):
                    entry.pop("text")
                    entry["text_from"] = "delegated_request.text"
        frame = {
            **self.frame,
            "context_update_protocol": _CONTEXT_UPDATE_PROTOCOL,
            "recent_conversation": _history_prompt(history_index),
            "history_reader": {
                "tool": "research.history",
                "instructions": (
                    "Use each entry's task_id. Read a task from after=0, limit=50 and follow "
                    "next_after for its complete original history, including other generations. "
                    "For one exact event (event_id, call_event_id or latest_delivery.event_id), "
                    "use after=event_id-1, limit=1. Index outcomes describe observed replies; "
                    "they do not establish repair of historical errors or current blockage."
                ),
            },
            "active_skills": [
                {key: material[key] for key in ("id", "part", "content", "method_references")
                 if key in material and (key != "method_references" or material[key])}
                for material in sorted(
                    skill_materials,
                    key=lambda item: part_order[(item["id"], item["part"])],
                )
            ],
            "saved_evidence": evidence_index,
        }
        if not history_index and "history_reader" not in self.frame:
            frame.pop("history_reader")
        if "research_activities" in frame:
            frame["research_activities"] = _activity_prompt(frame["research_activities"])
        if "entries" in (frame.get("research_memory") or {}):
            from grammosaic.assistant.workflows.segment_supply import memory_prompt

            frame["research_memory"] = memory_prompt(frame["research_memory"])
        # Guidance remains authoritative in shared state. When the same version's
        # complete wording is already in memory, expose its identity here once.
        if isinstance(frame.get("research_state"), dict):
            memory_by_id = {record["id"]: record for record in records}
            requirements = []
            for requirement in frame["research_state"].get("requirements", []):
                item = dict(requirement)
                identity = f"requirement:{item['id']}:{item['version']}"
                record = memory_by_id.get(identity)
                if record is not None and record.get("summary") == item.get("text"):
                    item.pop("text")
                    item["record_id"] = identity
                requirements.append(item)
            if "requirements" in frame["research_state"]:
                frame["research_state"] = {**frame["research_state"], "requirements": requirements}
        # One current record for the selected delegation, other work stays discoverable.
        if frame.get("delegation") and isinstance(frame.get("research_state"), dict):
            state = dict(frame["research_state"])
            state["delegations"] = [
                item
                for item in state.get("delegations", [])
                if item["id"] != frame["delegation"]["id"]
            ]
            frame["research_state"] = state
        if "current_request" in self.frame:
            frame["current_request"] = request
        if self.frame.get("delegated_request") or delegated:
            frame["delegated_request"] = delegated
        if "review_stage" in frame:
            from grammosaic.assistant.tasks.reviewers import compact_evidence, compact_guidance

            frame = compact_evidence(compact_guidance(frame))

        focused = frame.pop("_user_followup", False)
        parent_id = frame.pop("_followup_parent", None)
        if ordinary_turn(frame):
            if focused:
                frame = followup_frame(
                    frame, frame["recent_conversation"], parent_id, scope=self.scope
                )
            elif counts := study_counts(frame.get("research_state") or {}):
                frame["research_state"] = {**frame["research_state"], "study_counts": counts}
            if (frame.get("research_memory") or {}).get("study_record_count") == 0:
                frame.pop("memory_reader", None)
                frame.pop("memory_refresh_note", None)
        _link_selected_recommendation(frame, text)
        if prior := frame.get("previous_subject"):
            from grammosaic.research.cited_objects import original_reader

            frame["previous_subject"] = {
                **{k: v for k, v in prior.items() if k != "targets"},
                "readers": [original_reader(target) for target in prior["targets"]],
            }
        if frame.get("delegated_request") or frame.get("delegation"):
            from grammosaic.assistant.tasks.continuation import continuation_frame

            frame = continuation_frame(frame)
        if (frame.get("inquiry") or {}).get("findings"):
            frame["inquiry"] = link_findings(frame["inquiry"], frame.get("research_memory") or {})
        self._locate_evidence(frame)
        self.direction_seen = visible_direction(frame)
        return self.render(frame, guidance, text, continuation)


class SessionPrompt(ResearchPrompt):
    """A reading-segment opening followed by native exchanges and state updates."""

    def __init__(self, frame, history, registry):
        from grammosaic.assistant.workflows.search_feedback import SearchOverlap

        super().__init__(frame, history, registry)
        self._search_overlap = SearchOverlap()
        self.exchanges = []
        self._batch_receipts = {}
        self._new_observations = {}
        self._new_navigation = {}
        self._seen_navigation = {}
        self._visible_evidence = {}
        from grammosaic.assistant.workflows.working_evidence import EvidenceWindow

        self.readings = EvidenceWindow()
        self._read_segment = ReadSegment()
        self._native_web_history = [
            native for item in history for native in item.get("native_web_output", [])
        ]
        self._opening = None
        self._last_frame = None

    def _locate_evidence(self, frame):
        """Publish a new observation's reading scope at the observation itself.

        The supplementary directory covers cold readings and changed context.
        A handoff repopulates it from the host's complete evidence index.
        """
        if "saved_evidence" not in frame:
            self._new_observations.clear()
            return
        scopes = frame.get("evidence_scopes", {})
        already_indexed = {e["result_ref"] for e in (self._last_frame or {}).get("saved_evidence", [])}
        directory = []
        for entry in frame.get("saved_evidence", []):
            ref = entry["result_ref"]
            if ref in already_indexed:
                self._visible_evidence.pop(ref, None)
                directory.append(entry)
                continue
            if ref not in self._visible_evidence and ref not in self._new_observations:
                directory.append(entry)
                continue
            reading = dict(entry)
            scope = scopes.get(reading.get("scope_key"))
            if scope is not None:
                reading["answers"] = scope["answers"]
                del reading["scope_key"]
            if ref in self._visible_evidence:
                if not _same_json(self._visible_evidence[ref], reading):
                    # Adoption can change after reading. Its latest value now belongs
                    # in current state, even if the researcher later reverses it.
                    del self._visible_evidence[ref]
                    directory.append(entry)
                continue
            index, result = self._new_observations[ref]
            if entry.get("tool") != result["tool"] or entry.get("status") != result["status"]:
                directory.append(entry)
                continue
            details = {key: value for key, value in reading.items()
                       if key not in result or not _same_json(result[key], value)}
            details.pop("supplied_in_call", None)
            # The producer's fresh reading already contains these facts, and its compact
            # projection keeps them later. The cold directory still owns the saved summary.
            if result.get("tool") in {"data.connections", "exploration.read", "exploration.sample"}:
                details.pop("coverage", None)
                details.pop("common_sample", None)
            if details:
                native = self.exchanges[index]
                self.exchanges[index] = {**native, "output": json.dumps(
                    {"evidence_scope": details, **result}, ensure_ascii=False
                )}
                self.readings.set_scope(native["call_id"], details)
            self._visible_evidence[ref] = reading
        current_ids = {entry["result_ref"] for entry in frame["saved_evidence"]}
        directory.extend({"result_ref": ref, "availability": "absent_from_current_directory"}
                         for ref in self._visible_evidence if ref not in current_ids)
        self._new_observations.clear()
        frame["saved_evidence"] = directory
        if scopes:
            used = {entry.get("scope_key") for entry in directory}
            remaining = {key: value for key, value in scopes.items() if key in used}
            if remaining:
                frame["evidence_scopes"] = remaining
            else:
                frame.pop("evidence_scopes")

    def render(self, frame, guidance, text, continuation):
        # Compare serialized projections, not aliases of mutable research objects.
        # Native exchanges remain in host order; ReadSegment builds the outgoing representation.
        current = json.loads(json.dumps(frame, ensure_ascii=False, sort_keys=True))
        if (not continuation and text
                and (current.get("inquiry") or {}).get("original_interest") == text):
            current["inquiry"].pop("original_interest")
        if self._opening is not None:
            update = _field_updates(
                self._last_frame,
                current,
                {
                    "saved_evidence": ("result_ref",),
                    "evidence_directory": ("reference",),
                    "active_skills": ("id", "part"),
                    "independent_reviews": ("id",),
                    "expert_guidance": ("id",),
                    "recent_conversation": ("event_id", "task_id", "generation"),
                    "tools": ("name",),
                },
            )
            changed = update["replace"]
            object_updates = {}
            for field, directories in _CONTEXT_OBJECT_DIRECTORIES.items():
                previous = self._last_frame.get(field)
                if isinstance(previous, dict) and isinstance(changed.get(field), dict):
                    object_updates[field] = _field_updates(
                        previous,
                        changed.pop(field),
                        directories,
                        entry_directories=_CONTEXT_ENTRY_DIRECTORIES.get(field),
                    )
            if object_updates:
                update["object_updates"] = object_updates
            if "pending_expert_inputs" in changed and "pending_expert_inputs" in self._last_frame:
                pending = changed["pending_expert_inputs"]
                previous = self._last_frame["pending_expert_inputs"]
                old_messages = previous["messages"]
                if _same_json(
                    {key: value for key, value in pending.items() if key != "messages"},
                    {key: value for key, value in previous.items() if key != "messages"},
                ) and _same_json(pending["messages"][: len(old_messages)], old_messages):
                    update["expert_inputs_append"] = pending["messages"][len(old_messages) :]
                    changed.pop("pending_expert_inputs")
            if "research_memory" in changed and "research_memory" in self._last_frame:
                memory = changed.pop("research_memory")
                update["memory_update"] = _memory_updates(
                    self._last_frame["research_memory"], memory
                )
            _reuse_receipts(update, self._batch_receipts)
            if any(update.values()):
                self.exchanges.append(
                    {
                        "role": "developer",
                        "content": json.dumps(
                            {"source": "research_context_update", **update},
                            ensure_ascii=False,
                            sort_keys=True,
                        ),
                    }
                )
            self._batch_receipts.clear()
            self._last_frame = current
            return self._read_segment.request(self._opening, list(self.outgoing_exchanges()), current)
        self._last_frame = current
        # New turns share installed guidance before task-dependent context. Only
        # presentation order changes: every turn still reads its own fresh state.
        opening = {
            key: current[key]
            for key in (
                "context_update_protocol",
                "memory_refresh_note",
                "tool_discovery",
                "history_reader",
                "memory_reader",
                "active_skills",
                "capabilities",
                "recent_conversation",
            )
            if key in current
        }
        opening.update({key: value for key, value in current.items() if key not in opening})
        self._opening = [
            {"role": "system", "content": guidance},
            {"role": "developer", "content": json.dumps(opening, ensure_ascii=False)},
            *self._native_web_history,
            *(
                [
                    {
                        "role": "developer" if continuation else "user",
                        "content": json.dumps(
                            {"source": "host_continuation", "feedback": text}, ensure_ascii=False
                        )
                        if continuation
                        else text,
                    }
                ]
                if text is not None
                else []
            ),
        ]
        return [*self._opening, *self.outgoing_exchanges()]

    def close_read_batch(self, start, *, code_work=False, read_only=True, code_compatible=True):
        # Native web calls and host continuations carry distinct authority and
        # provider-owned items. Their original message structure is preserved.
        if (
            self._opening
            and len(self._opening) == 3
            and self._opening[-1]["role"] == "user"
            and self.frame.get("current_request", {}).get("source")
            in {"actual_user_message", "linked_user_choice"}
        ):
            if read_only or (code_compatible and (code_work or self._read_segment.code_work)):
                self._read_segment.close(self.exchanges, start, code_work=code_work)

    def extend(self, output):
        """Preserve every native output item, including opaque reasoning, in order."""
        # Keep the full receipt until the provider actually returns a decision.
        # Replace message objects, so an already captured wire request stays immutable.
        if not any(item.get("type") in {"function_call", "message"} for item in output):
            self.exchanges.extend(output)
            return
        self.readings.begin_batch()
        self._seen_navigation.update(self._new_navigation)
        self._new_navigation.clear()
        self._search_overlap.consumed()
        self.exchanges.extend(output)

    def handoff(self, batch_start, saved_work, task_id, generation):
        """Start a fresh reading segment after a delivered stage, retaining the final batch.

        The task, provider-independent evidence handles and stored native events stay
        unchanged. Never split a response's reasoning, calls and matching outputs.
        """
        previous, tail = self.exchanges[:batch_start], self.exchanges[batch_start:]
        calls = [item["call_id"] for item in tail if item.get("type") == "function_call"]
        replies = [item["call_id"] for item in tail if item.get("type") == "function_call_output"]
        if not calls or len(set(calls)) != len(calls) or sorted(calls) != sorted(replies):
            raise ValueError("Saved-work handoff requires a complete native response batch")
        prior = self.frame.get("completed_work", {})
        notes = list(prior.get("stage_messages", []))
        diagnostics = list(prior.get("historical_diagnostics", []))
        stage_reports = list(prior.get("stage_reports", []))
        attempts = {
            item["call_id"]: item for item in previous if item.get("type") == "function_call"
        }
        for item in previous:
            if item.get("type") == "message":
                visible = [
                    part for part in item.get("content", []) if part.get("type") == "output_text"
                ]
                if visible:
                    notes.append({**item, "content": visible})
            elif item.get("type") == "function_call_output":
                feedback = json.loads(item["output"])
                attempt = attempts.get(item["call_id"])
                if feedback.get("status") in {
                    "error",
                    "invalid_parameters",
                    "unknown_tool",
                    "not_executed",
                    "no_matches",
                }:
                    diagnostics.append({"attempt": attempt, "feedback": feedback})
                elif attempt and attempt["name"] == "finish":
                    stage_reports.append(feedback)
        self.frame["completed_work"] = {
            "meaning": (
                "A stage of work was delivered. Continue the same request using current state "
                "and the complete last native batch below. Saved observations and historical "
                "diagnostics are not current status, adopted conclusions, or new authorization. "
                "Current memory, expert guidance and work status supersede older observations. "
                "Exact evidence remains readable by its issued reference; unexpanded details "
                "have not been supplied here. Saved reports already exist; use their readers "
                "instead of generating them again to recover content."
            ),
            "task_id": task_id,
            "generation": generation,
            "saved_work": [*prior.get("saved_work", []), *saved_work],
            "stage_messages": notes,
            "stage_reports": stage_reports,
            "historical_diagnostics": diagnostics,
            "history_read": {
                "tool": "research.history",
                "arguments": {"task_id": task_id, "include_later": True},
            },
        }
        # The fresh opening includes all effective context updates. Replaying an
        # old delta after it could restore an obsolete activity or permission.
        def is_context_update(item):
            if item.get("role") != "developer" or not isinstance(item.get("content"), str):
                return False
            try:
                payload = json.loads(item["content"])
            except ValueError:
                return False
            return isinstance(payload, dict) and payload.get("source") == "research_context_update"

        self.exchanges = [item for item in tail if not is_context_update(item)]
        self.exchanges = self._search_overlap.rebuild(self.exchanges)
        surviving = {item["call_id"] for item in self.exchanges
                     if item.get("type") == "function_call_output"}
        self.readings.handoff(surviving)
        for catalogues in (self._new_navigation, self._seen_navigation):
            for call in catalogues.keys() - surviving:
                del catalogues[call]
        self._new_observations.clear()
        self._visible_evidence.clear()
        self._batch_receipts.clear()
        self._opening = self._last_frame = None
        self._read_segment = ReadSegment()

    def select_readings(self, references):
        return self.readings.select(references)

    @property
    def condensed_calls(self):
        return {call for call in self.readings.readings if self.readings.condensed(call)}

    def outgoing_exchanges(self):
        for event in self.exchanges:
            if event.get("type") == "function_call_output":
                call_id = event["call_id"]
                projected = self._seen_navigation.get(call_id) or self.readings.project(call_id, event["output"])
                if projected != event["output"]:
                    yield {**event, "output": projected}
                    continue
            yield event

    def append_output(self, call_id, result, *, submitted=None, is_read=True, navigation=False):
        result = reference_code_submission(result, call_id, self.exchanges)
        result = self.reference_resources(call_id, result)
        if (
            self._opening is not None and call_id and result.get("status") == "ok"
            and result.get("result_ref")
            and ("input" in result or result.get("tool") == "research.record.save")
        ):
            visible = {k: result[k] for k in ("tool", "status", "input") if k in result}
            if result.get("tool") == "research.record.save":
                visible["data"] = result["data"]
            self._batch_receipts[result["result_ref"]] = visible
        if submitted is not None:
            result = reference_call_input(result, call_id, submitted)
        if call_id is None:
            self.exchanges.append(
                {"role": "developer", "content": json.dumps(result, ensure_ascii=False)}
            )
        else:
            result = self._search_overlap.project(result)
            serialized = json.dumps(result, ensure_ascii=False)
            if navigation and result.get("catalogue"):
                # The next native request shows the full directory once. The current
                # schemas carry the contracts; a later choice can reopen the directory.
                receipt = {key: value for key, value in result.items() if key != "catalogue"}
                receipt["rediscover"] = [
                    "discover:" + entry["query"] for entry in result["catalogue"]["results"]
                ]
                choices = {entry["query"]: entry["choose"] for entry in result["catalogue"]["results"]
                           if entry.get("choose")}
                if choices:
                    receipt["choices"] = choices
                self._new_navigation[call_id] = json.dumps(receipt, ensure_ascii=False)
            self.readings.observe(
                call_id, result, submitted, is_read=is_read, serialized=serialized
            )
            if result.get("status") == "ok" and result.get("result_ref") and "data" in result:
                self._new_observations[result["result_ref"]] = (len(self.exchanges), result)
            self.exchanges.append(
                {
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": serialized,
                }
            )
