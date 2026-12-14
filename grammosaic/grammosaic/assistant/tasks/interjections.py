"""Bind foreground questions to the precise turn whose remaining work they affect."""

from typing import Literal

from pydantic import Field
from sqlalchemy import func, select, text

from grammosaic.app.research.action_contracts import ActionContext
from grammosaic.app.storage import EventRow, ResearchRecord, TaskRow, TurnChangeRow
from grammosaic.platform.contracts import Model

InterruptionDisposition = Literal["continue", "fulfilled", "superseded", "stopped"]


class WorkResolution(Model):
    generation: int = Field(ge=1)
    disposition: Literal["fulfilled", "superseded", "stopped"]
    by: ActionContext


def work_ended(row):
    return (row.payload.get("work_resolution") or {}).get("generation") == row.generation


def foreground_target(session, research_id, parent):
    if parent is None:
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
            and original.status in {"queued", "running"}
        ):
            parent = original
    if (
        parent
        and parent.research_id == research_id
        and parent.status in {"queued", "running"}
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
    if original.status in {"queued", "running", "waiting_for_input", "stopping"} or (
        original.status == "succeeded"
        and (original.payload.get("result") or {}).get("disposition") == "wait_background"
    ):
        return original
    return None


def resolve(store, session, question, disposition):
    """Apply a saved follow-up decision once, under the writer lock."""
    from grammosaic.app.research.user_messages import bound_user_message
    from grammosaic.assistant.tasks.session import preserve_user_request
    from grammosaic.research import background_work
    from grammosaic.research.delegations import put
    from grammosaic.research.workspace import now

    link = question.payload.get("interrupted_work")
    if not link or disposition not in {"fulfilled", "superseded", "stopped"}:
        return
    original = remaining_work(session, question.research_id, link)
    if original is None:
        return
    waiting_on_background = original.status == "succeeded"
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
        if fulfilled and delegation["task_id"] != original.id:
            continue
        if fulfilled and delegation["deliverable"] == "research":
            # This turn has an answer. The wider mandate follows its own closure workflow.
            put(research, {**delegation, "status": "active", "waiting": None,
                           "feedback": "本轮已在追问中交付，研究委托仍有效。"})
            continue
        put(
            research,
            {
                **delegation,
                "status": "completed" if fulfilled else "stopped",
                "waiting": None,
                "feedback": "本次交付已在追问中完成。" if fulfilled else "研究者已结束这项工作的后续步骤。",
            },
        )
        if not fulfilled:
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
        result = reply.payload.get("result") or {}
        value = {
            "task_id": reply.id,
            "question": reply.payload["question"],
            "status": reply.status,
            "reply": result.get("text") or result.get("question"),
        }
        session.commit()
        return value
