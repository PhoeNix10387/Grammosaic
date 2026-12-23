"""Bind foreground questions to the precise turn whose remaining work they affect."""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal

from pydantic import Field
from sqlalchemy import func, select, text

from grammosaic.app.research.action_contracts import ActionContext
from grammosaic.app.storage import EventRow, ResearchRecord, TaskRow, TaskThreadRow, TurnChangeRow
from grammosaic.platform.contracts import Model

InterruptionDisposition = Literal["continue", "fulfilled", "superseded", "stopped"]


class QuestionWaiting(Exception):
    """The next decision belongs after a researcher message already in the queue."""


_foreground_action = ContextVar("foreground_action", default=None)


@contextmanager
def foreground_action(task_id, generation):
    """Only an in-flight foreground tool can yield to its own queued question."""
    token = _foreground_action.set((task_id, generation))
    try:
        yield
    finally:
        _foreground_action.reset(token)


def yield_if_queued(session, task, *, during_write=False):
    if during_write and _foreground_action.get() != (task.id, task.generation):
        return
    queued = queued_question(task.research_id, task.id, task.generation)
    if session.scalar(queued.with_only_columns(TaskRow.id)):
        raise QuestionWaiting


def queued_question(research_id, task_id, generation):
    link = TaskRow.payload["interrupted_work"]
    return select(TaskRow).where(
        TaskRow.research_id == research_id,
        TaskRow.status == "queued",
        TaskRow.payload["origin"].as_string() == "user",
        link["task_id"].as_string() == task_id,
        link["generation"].as_integer() == generation,
    ).order_by(
        TaskRow.payload["session_context"]["through_event"].as_integer(), TaskRow.id
    ).limit(1)


class WorkResolution(Model):
    generation: int = Field(ge=1)
    disposition: Literal["fulfilled", "superseded", "stopped"]
    by: ActionContext


def work_ended(row):
    return (row.payload.get("work_resolution") or {}).get("generation") == row.generation


def _waiting_on_results(row):
    from grammosaic.research.background_work import pending_delivery_ids

    return row.status == "succeeded" and (
        (row.payload.get("result") or {}).get("disposition") == "wait_background"
        or bool(pending_delivery_ids(row))
    )


def foreground_target(session, research_id, parent):
    if parent is not None and _waiting_on_results(parent):
        # An explicit reply to a waiting message applies to its current delivery.
        # An unrelated new question has no such authority.
        from grammosaic.research.background_work import latest_background_turn

        parent = latest_background_turn(session, parent)
    elif parent is None:
        # Several questions can arrive before the executor starts the first one.
        # Bind them to the original work, even when previous questions are queued.
        parent = session.scalar(
            select(TaskRow)
            .where(
                TaskRow.research_id == research_id,
                TaskRow.status.in_(("queued", "running")),
                func.json_extract(TaskRow.payload, "$.worker").is_(None),
                func.coalesce(TaskRow.payload["withdrawn"].as_boolean(), False).is_(False),
            )
            .order_by(
                (TaskRow.status == "running").desc(),
                func.json_extract(TaskRow.payload, "$.interrupted_work").is_not(None),
                TaskRow.payload["created_at"].as_string(),
                TaskRow.id,
            )
            .limit(1)
        )
    if (
        parent
        and parent.status in {"queued", "running"}
        and (linked := parent.payload.get("interrupted_work"))
    ):
        original = session.get(TaskRow, linked["task_id"])
        if (
            original
            and original.generation == linked["generation"]
            and (original.status in {"queued", "running"} or _waiting_on_results(original))
        ):
            parent = original
    if (
        parent
        and parent.research_id == research_id
        and (parent.status in {"queued", "running"} or _waiting_on_results(parent))
        and not work_ended(parent)
        and not parent.payload.get("worker")
        and not parent.payload.get("withdrawn")
    ):
        return parent
    return None


def remaining_work(session, research_id, link):
    """A historical link can outlive the attempt that was interrupted."""
    original = session.get(TaskRow, link["task_id"])
    if (
        not original
        or original.research_id != research_id
        or original.generation != link["generation"]
        or original.payload.get("withdrawn")
        or work_ended(original)
    ):
        return None
    if (
        original.status in {"queued", "running", "waiting_for_input", "stopping"}
        or _waiting_on_results(original)
    ):
        return original
    return None


def resolve(store, session, question, disposition):
    """Apply a saved follow-up decision once, under the writer lock."""
    from grammosaic.app.research.user_messages import bound_user_message
    from grammosaic.assistant.tasks.session import preserve_user_request
    from grammosaic.research import background_work
    from grammosaic.research.delegations import complete_reply, find, put, revised_request
    from grammosaic.research.workspace import now

    link = question.payload.get("interrupted_work")
    if not link:
        return
    original = remaining_work(session, question.research_id, link)
    if original is None:
        return
    waiting_on_background = original.status == "succeeded"
    result = question.payload.get("result") or {}
    if (
        disposition == "continue"
        and result.get("delivery_change")
        and original.payload.get("delegation_id")
    ):
        research = session.get(ResearchRecord, question.research_id)
        value = find(research, original.payload["delegation_id"])
        if value["task_id"] != original.id or value["status"] in {"completed", "stopped"}:
            return
        updated, _ = revised_request(session, value, question, result)
        if updated is not value:
            put(research, {**updated, "feedback": "已按最新要求调整交付内容，原工作继续。"})
    if disposition in {None, "continue"}:
        if waiting_on_background:
            _remember_reply(session, original, question)
            # Only an accepted follow-up advances the waiting lineage's cursor.
            cursor = session.get(TaskThreadRow, question.id)
            source = session.get(TaskThreadRow, original.id)
            if (
                cursor and source and cursor.borrowed_from == link
                and cursor.generation == question.generation and cursor.thread_id
                and source.generation == original.generation and not source.consumed
            ):
                source.thread_id = cursor.thread_id
                source.prompt_state = cursor.prompt_state
                source.tool_catalog = cursor.tool_catalog
        return
    if disposition not in {"fulfilled", "superseded", "stopped"}:
        return
    fulfilled = disposition == "fulfilled"
    research = session.get(ResearchRecord, question.research_id)
    message = bound_user_message(session, original)
    for delegation in list(research.payload.get("delegations", [])):
        if delegation["status"] in {"completed", "stopped"}:
            continue
        if not (
            delegation["id"] == original.payload.get("delegation_id")
            or (
                message
                and delegation.get("source_task_id") == original.id
                and delegation.get("message_event_id") == message.event_id
            )
        ):
            continue
        if delegation["task_id"] != original.id:
            continue
        if fulfilled:
            updated, narrowed = revised_request(session, delegation, question, result)
            if not complete_reply(
                session, store.service, research, updated, question, narrowed=narrowed,
            ):
                # No valid settlement. Keep the predecessor eligible to finish the rest.
                if updated is not delegation:
                    put(research, updated)
                return
            continue
        put(
            research,
            {
                **delegation,
                "status": "stopped",
                "feedback": "研究者已结束这项工作的后续步骤。",
            },
        )
        background_work.stop(session, store.service, research, delegation["id"])
    if not fulfilled:
        background_work.stop_for_task(
            session, store.service, research, original.id, original.generation
        )
    event_kind = "remaining_work_ended"
    original.payload = {
        **original.payload,
        "updated_at": now(),
        "work_resolution": WorkResolution(
            generation=link["generation"], disposition=disposition,
            by=ActionContext(task_id=question.id, generation=question.generation),
        ).model_dump(),
    }
    original.version += 1
    if not waiting_on_background:
        if fulfilled:
            original.status = "succeeded"
            event_kind = "work_fulfilled"
        else:
            preserve_user_request(session, original)
            original.generation += 1
            original.status = "stopped"
            event_kind = "stopped"
    store.event(
        session,
        original,
        event_kind,
        {
            "reason": "interrupted_work_" + disposition,
            "question_id": question.id,
            "question_generation": question.generation,
        },
    )


def _remember_reply(session, parent, reply):
    # A later edit keeps the original's earlier operations, including its own question.
    parent.payload = {
        **parent.payload,
        "resumed_after": {
            "task_id": reply.id,
            "generation": reply.generation,
            "parent_generation": parent.generation,
            "through_event": session.scalar(select(func.max(EventRow.id))),
            "through_change": session.scalar(select(func.max(TurnChangeRow.id))) or 0,
        },
    }


def take_reply(store, research_id, link, question):
    """Mark exactly when a returning task first consumes an intervening answer."""
    with store.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        parent = remaining_work(session, research_id, link)
        reply = session.get(TaskRow, question["id"])
        if (
            not parent or parent.status != "running" or not reply
            or reply.research_id != research_id or reply.payload.get("withdrawn")
            or reply.generation != question["generation"]
            or reply.payload.get("interrupted_work") != link
        ):
            return None
        _remember_reply(session, parent, reply)
        result = reply.payload.get("result") or {}
        value = {
            "task_id": reply.id,
            "question": reply.payload["question"],
            "status": reply.status,
            "reply": result.get("text") or result.get("question"),
        }
        cursor = session.get(TaskThreadRow, reply.id)
        if (cursor and cursor.generation == reply.generation
                and cursor.borrowed_from == link and cursor.thread_id
                and value["reply"] and reply.payload.get("user_message_event_id")):
            from grammosaic.assistant.tasks.session import history_read_link

            event = session.scalar(select(func.max(EventRow.id)).where(
                EventRow.task_id == reply.id,
                EventRow.generation == reply.generation,
                EventRow.payload["kind"].as_string() == "result",
            ))
            if event:
                value["question_read"] = history_read_link(
                    reply.payload["user_message_event_id"], reply.id
                )
                value["reply_read"] = history_read_link(event, reply.id)
        session.commit()
        return value
