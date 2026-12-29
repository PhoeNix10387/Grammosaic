"""Read exact dated events, public dialogue and task ancestry for a single study."""

from pydantic import Field
from sqlalchemy import and_, func, or_, select, true

from grammosaic.errors import NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.web_citations import visible_message
from grammosaic.storage.workspace import EventRow, TaskRow

PENDING_SCREENING_GAP = "Candidate screening not completed; these are recalled source cards"


class HistoryRead(Model):
    after: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)
    task_id: str | None = None
    include_later: bool = False


def recommendation_wording(session, events):
    """Identify a selected draft by the original send operation, including for older turns."""
    sends = {
        (event.task_id, event.payload["data"].get("operation_id")): event
        for event in events
        if event.payload["kind"] == "message"
        and event.payload["data"].get("source") == "user_request"
        and event.payload["data"].get("operation_id")
    }
    if not sends:
        return {}
    selected = TaskRow.payload["session_context"]["selected_recommendation"]
    rows = session.execute(
        select(
            TaskRow.id,
            TaskRow.payload["request"]["operation_id"].as_string(),
            selected["suggestion"]["message"].as_string(),
        ).where(
            TaskRow.id.in_({key[0] for key in sends}), selected["index"].as_integer().is_not(None)
        )
    )
    wording = {}
    for task_id, operation, draft in rows:
        event = sends.get((task_id, operation))
        if event and draft is not None:
            wording[event.id] = (
                "assistant_suggestion"
                if event.payload["data"]["text"] == draft
                else "edited_assistant_suggestion"
            )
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
                raise NotFoundError("Research turn not found")
            boundary = current.payload["session_context"]["through_event"]
            if not request.include_later:
                query = query.where(EventRow.id <= boundary)
        if request.task_id is not None:
            task = session.get(TaskRow, request.task_id)
            if task is None or task.research_id != research_id:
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
