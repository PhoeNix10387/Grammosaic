"""A branch inherits only the conversation before the user message it replaced."""

from sqlalchemy import and_, func, or_, select

from grammosaic.app.storage import EventRow, TaskRow
from grammosaic.errors import ConflictError, NotFoundError


def is_branched_research(session, research_id):
    return (
        session.scalar(
            select(TaskRow.id)
            .where(
                TaskRow.research_id == research_id,
                TaskRow.payload["edit_of_task_id"].as_string().is_not(None),
            )
            .limit(1)
        )
        is not None
    )


def first_message_events(session, research_id, task_ids=None):
    query = (
        select(EventRow.task_id, func.min(EventRow.id))
        .join(TaskRow)
        .where(TaskRow.research_id == research_id, EventRow.payload["kind"].as_string() == "message")
        .group_by(EventRow.task_id)
    )
    if task_ids is not None:
        query = query.where(EventRow.task_id.in_(task_ids))
    return dict(session.execute(query).all())


def _timeline(session, research_id, branch_id):
    """Return whole turns and exclusive event cutoffs for inherited turns."""
    rows = session.execute(
        select(
            TaskRow.id,
            TaskRow.payload["branch_id"].as_string(),
            TaskRow.payload["edit_of_task_id"].as_string(),
            TaskRow.payload["edit_of_event_id"].as_integer(),
            TaskRow.payload["created_at"].as_string(),
            TaskRow.payload["first_message_event_id"].as_integer(),
        )
        .where(TaskRow.research_id == research_id)
        .order_by(
            TaskRow.payload["created_at"].as_string(),
            TaskRow.id,
        )
    ).all()
    by_id = {row.id: row for row in rows}
    versions = []
    seen = set()
    while branch_id:
        if branch_id in seen or branch_id not in by_id:
            raise NotFoundError("Conversation branch not found")
        seen.add(branch_id)
        root = by_id[branch_id]
        if root[1] != root.id or root[2] not in by_id:
            raise NotFoundError("Conversation branch not found")
        original = by_id[root[2]]
        versions.append((root.id, original.id, root[3]))
        branch_id = original[1]
    whole = [r.id for r in rows if r[1] is None]
    cutoffs = {}
    if not versions:
        return whole, cutoffs
    starts = {r.id: r[5] for r in rows}
    missing = [identity for identity, start in starts.items() if start is None]
    if missing:
        starts.update(first_message_events(session, research_id, missing))
    for new_branch, original, boundary in reversed(versions):
        # A clarification in a previously started turn can arrive after other
        # turns. Include those turns' earlier events as well.
        whole = [
            identity for identity in whole
            if identity != original
            and starts[identity] is not None and starts[identity] < boundary
        ]
        cutoffs = {
            identity: min(previous, boundary) for identity, previous in cutoffs.items()
            if starts[identity] is not None and starts[identity] <= boundary
        }
        for identity in whole:
            cutoffs[identity] = min(cutoffs.get(identity, boundary), boundary)
        cutoffs[original] = boundary
        whole.extend(r.id for r in rows if r[1] == new_branch)
    return whole, cutoffs


def resource_timeline(session, research_id, task_id):
    task = session.get(TaskRow, task_id)
    if task is None or task.research_id != research_id:
        raise NotFoundError("Conversation turn not found")
    return _timeline(session, research_id, task.payload.get("branch_id"))


def visible_task_ids(session, research_id, task_id):
    whole, _ = resource_timeline(session, research_id, task_id)
    return set(whole)


def branch_question(session, research_id, task_id):
    """Replace the initial research question only when that message was edited."""
    task = session.get(TaskRow, task_id)
    if task is None or task.research_id != research_id:
        raise NotFoundError("Conversation turn not found")
    branch = task.payload.get("branch_id")
    while branch:
        root = session.get(TaskRow, branch)
        origin = session.get(TaskRow, root.payload["edit_of_task_id"])
        event = session.get(EventRow, root.payload["edit_of_event_id"])
        if event.generation == 1:
            # A second edit of the same replacement is also a new initial question.
            initial = origin
            while (
                initial.payload.get("edit_of_task_id")
                and initial.payload.get("edit_of_generation") == 1
            ):
                initial = session.get(TaskRow, initial.payload["edit_of_task_id"])
            if initial.payload.get("origin") == "initial_question":
                return root.payload["request"]["question"]
        branch = origin.payload.get("branch_id")
    return None


def history_condition(session, task):
    """Scope model history, including earlier generations of an edited turn."""
    if not is_branched_research(session, task.research_id):
        return True
    whole, cutoffs = _timeline(session, task.research_id, task.payload.get("branch_id"))
    by_boundary = {}
    for identity, boundary in cutoffs.items():
        by_boundary.setdefault(boundary, []).append(identity)
    return or_(
        EventRow.task_id.in_(set(whole) - cutoffs.keys()),
        *(
            and_(EventRow.task_id.in_(ids), EventRow.id < boundary)
            for boundary, ids in by_boundary.items()
        ),
    )


def start_location(session, research_id, body, owned):
    """Resolve an edit or continuation inside the caller's serialized transaction."""
    parent_id = body["parent_id"]
    edit_id = body.get("edit_of_task_id")
    branch_id = body.get("branch_id")
    parent = owned(parent_id) if parent_id else None
    if not edit_id:
        if body.get("edit_of_event_id") is not None:
            raise ConflictError("编辑消息需要原任务。")
        if branch_id is not None:
            timeline, cutoffs = _timeline(session, research_id, branch_id)
            if parent and parent.id not in timeline:
                boundary = cutoffs.get(parent.id)
                if not boundary or not session.scalar(select(EventRow.id).where(
                    EventRow.task_id == parent.id, EventRow.id < boundary,
                    EventRow.payload["kind"].as_string() == "message",
                ).limit(1)):
                    raise ConflictError("接续任务不属于当前对话分支。")
            if parent and body["recommendation_index"] is not None and parent.id in cutoffs:
                # Recommendations name the latest delivered result of this
                # generation. A visible question cannot grant a later answer.
                result_event = session.scalar(select(func.max(EventRow.id)).where(
                    EventRow.task_id == parent.id, EventRow.generation == parent.generation,
                    EventRow.payload["kind"].as_string() == "result",
                ))
                if result_event is None or result_event >= cutoffs[parent.id]:
                    raise ConflictError("这条下一步建议不属于当前对话分支。")
        return parent, branch_id or (parent.payload.get("branch_id") if parent else None), None
    if parent or body["recommendation_index"] is not None or body["origin"] != "user":
        raise ConflictError("编辑消息不能同时接续另一个任务或建议。")
    original = owned(edit_id)
    if original.payload.get("worker") or original.payload.get("origin") == "host_continuation":
        raise ConflictError("只能编辑研究者的消息。")
    timeline, cutoffs = _timeline(
        session, research_id, branch_id or original.payload.get("branch_id")
    )
    if original.id not in timeline and original.id not in cutoffs:
        raise ConflictError("原消息不在当前对话分支。")
    messages = select(EventRow).where(
        EventRow.task_id == original.id,
        EventRow.payload["kind"].as_string() == "message",
        EventRow.payload["data"]["source"].as_string().in_(("user_request", "initial_question")),
    )
    event_id = body.get("edit_of_event_id")
    if event_id is not None:
        messages = messages.where(EventRow.id == event_id)
    if original.id in cutoffs:
        messages = messages.where(EventRow.id < cutoffs[original.id])
    candidates = session.scalars(messages.limit(2)).all()
    if len(candidates) != 1:
        raise ConflictError("请指定要编辑的原始用户消息。")
    # An earlier generation of the replaced task can remain visible only as events.
    predecessor_ids = [identity for identity in timeline if identity != original.id]
    if predecessor_ids:
        parent = session.scalar(
            select(TaskRow)
            .where(
                TaskRow.id.in_(predecessor_ids),
                func.json_extract(TaskRow.payload, "$.worker").is_(None),
                select(EventRow.id).where(
                    EventRow.task_id == TaskRow.id, EventRow.id < candidates[0].id,
                    EventRow.payload["kind"].as_string() == "message",
                ).exists(),
            )
            .order_by(TaskRow.payload["created_at"].as_string().desc(), TaskRow.id.desc())
            .limit(1)
        )
    return parent, None, candidates[0]
