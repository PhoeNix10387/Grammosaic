"""Resume an authorized request after its saved background code work finishes.

Completion notifications resume the originating research task. Durable run markers and
original user messages provide identity; no polling or new scientific authority is
introduced by a host-authored completion message.
"""

import logging
import threading
from contextlib import nullcontext

from sqlalchemy import select, text

from grammosaic import assistant
from grammosaic.app.research.user_messages import read_user_message
from grammosaic.app.storage import ArtifactRow, CodeRunRow, EventRow, TaskRow
from grammosaic.errors import ConflictError, NotFoundError

log = logging.getLogger(__name__)


def install(runtime):
    service = runtime.store.service

    def completed(owner, research_id, run_id, task_context):
        if task_context is not None:
            _enqueue(runtime, owner, research_id, task_context, run_id)

    service.code_completed = completed


def completed_run_reads(session, research_id, continuation_id):
    """Return the exact runs that caused this continuation, including earlier saved turns."""
    runs = session.execute(
        select(CodeRunRow.id, CodeRunRow.payload["status"].as_string())
        .where(
            CodeRunRow.research_id == research_id,
            CodeRunRow.payload["continuation_task_id"].as_string() == continuation_id,
            CodeRunRow.payload["task_context"]["task_id"].as_string() != continuation_id,
        )
        .order_by(CodeRunRow.payload["created_at"].as_string(), CodeRunRow.id)
    )
    return [
        {
            "run_id": run_id,
            "status": status,
            "read": {"tool": "code.read", "arguments": {"run_id": run_id}},
        }
        for run_id, status in runs
    ]


def open_completed_code_readers(driver, row, allowed):
    if row.get("completed_code_runs"):
        readers = {"code.read", "code.artifact", "code.list"} & set(allowed)
        if readers:
            driver.open_tools(readers)


def _was_superseded(session, task):
    if task is None or task.status != "stopped":
        return False
    return (
        session.scalar(
            select(EventRow.id)
            .where(
                EventRow.task_id == task.id,
                EventRow.generation == task.generation,
                EventRow.payload["kind"].as_string() == "stopped",
                EventRow.payload["data"]["reason"].as_string() == "research_action",
            )
            .limit(1)
        )
        is not None
    )


def _undelivered(session, row):
    identity = row.payload.get("continuation_task_id")
    return not identity or _was_superseded(session, session.get(TaskRow, identity))


def _answered_code_runs(session, source):
    """Terminal code reads already supplied to the turn that delivered a complete answer."""
    result = source.payload.get("result") or {}
    if result.get("disposition") not in {"answer", "deliver"} or (result.get("delivery") or {}).get("status") != "complete":
        return set()
    data = EventRow.payload["data"]
    value = ArtifactRow.payload["data"]["value"]
    return set(session.execute(
        select(value["id"].as_string(), value["status"].as_string())
        .select_from(EventRow)
        .join(ArtifactRow, (ArtifactRow.task_id == EventRow.task_id)
              & (ArtifactRow.ref == data["result_ref"].as_string()))
        .where(
            EventRow.task_id == source.id,
            EventRow.generation == source.generation,
            EventRow.payload["kind"].as_string() == "tool_completed",
            data["status"].as_string() == "ok",
            data["tool"].as_string().in_(("code.read", "code.execute")),
            value["status"].as_string().in_(("succeeded", "failed", "timed_out")),
        )
    ))


def after_turn(runtime, owner, research_id, task_id, generation):
    """Cover code which finished before its originating turn became successful."""
    if getattr(runtime, "closing", False):
        return
    from grammosaic.research.background_work import deliver
    from grammosaic.research.preparation_delivery import dispatch

    dispatch(runtime.store.service, owner, research_id, task_id=task_id)
    deliver(runtime.store.service, owner, research_id, task_id=task_id)
    with runtime.store.service.database.session() as session:
        notice = CodeRunRow.payload["continuation_task_id"].as_string()
        rows = session.execute(
            select(CodeRunRow.payload["task_context"], notice)
            .outerjoin(TaskRow, TaskRow.id == notice)
            .where(
                CodeRunRow.research_id == research_id,
                CodeRunRow.payload["background"].as_boolean().is_(True),
                CodeRunRow.payload["status"].as_string().in_(["succeeded", "failed", "timed_out"]),
                notice.is_(None) | (TaskRow.status == "stopped"),
            ).distinct()
        )
        contexts = {
            tuple(sorted((context or {}).items()))
            for context, notice_id in rows
            if not notice_id or _was_superseded(session, session.get(TaskRow, notice_id))
        }
    for context in contexts:
        if context:
            _enqueue(runtime, owner, research_id, dict(context))


def _enqueue(runtime, owner, research_id, context, run_id=None):
    if getattr(runtime, "closing", False):
        return
    try:
        future = runtime.pool.submit(_deliver, runtime, owner, research_id, dict(context), run_id)
    except RuntimeError:
        if not getattr(runtime, "closing", False):
            log.exception("Cannot schedule background code delivery for research %s", research_id)
        return

    def finished(value):
        if value.cancelled():
            return
        try:
            value.result()
        except Exception:
            log.exception("Background code continuation failed for research %s", research_id)

    future.add_done_callback(finished)


def _deliver(runtime, owner, research_id, context, run_id=None):
    service = runtime.store.service
    from grammosaic.research.background_work import deliver, latest_background_turn, mark

    with service.database.session() as session:
        scope = session.execute(
            select(TaskRow.payload["worker"], TaskRow.payload["delegation_id"].as_string())
            .where(TaskRow.id == context["task_id"], TaskRow.research_id == research_id,
                   TaskRow.generation == context["generation"])
        ).one_or_none()
    if scope is None:
        return
    worker, delegation_id = scope
    if worker and not assistant.MULTI_AGENT_ENABLED:
        return
    if delegation_id:
        with service.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            service.owned(session, owner, research_id)
            source = session.get(TaskRow, context["task_id"])
            if (
                source is None or source.research_id != research_id
                or source.generation != context["generation"]
                or source.payload.get("delegation_id") != delegation_id
            ):
                return
            if source.status in {"running", "succeeded", "waiting_for_input"}:
                saved = CodeRunRow.payload["task_context"]
                for row in session.scalars(
                    select(CodeRunRow).where(
                        CodeRunRow.research_id == research_id,
                        saved["task_id"].as_string() == source.id,
                        saved["generation"].as_integer() == source.generation,
                        CodeRunRow.payload["background"].as_boolean().is_(True),
                        CodeRunRow.payload["status"].as_string().in_(("succeeded", "failed", "timed_out")),
                    )
                ):
                    mark(row, delegation_id)
                session.commit()
        deliver(service, owner, research_id)
        return
    with runtime.lock:
        serial = runtime.research_locks.setdefault(research_id, threading.Lock())
    # The numerical completion thread has already returned. This is the same
    # research lock as a user turn, so the original turn finishes before delivery.
    with nullcontext() if worker else serial:
        if getattr(runtime, "closing", False):
            return
        try:
            with service.database.session() as session:
                session.execute(text("BEGIN IMMEDIATE"))
                research = service.owned(session, owner, research_id)
                source = session.get(TaskRow, context["task_id"])
                if (
                    source is None
                    or source.research_id != research_id
                    or source.generation != context["generation"]
                    or source.status != "succeeded"
                    or source.payload.get("owner", owner) != owner
                ):
                    return
                rows = list(
                    session.scalars(
                        select(CodeRunRow).where(
                            CodeRunRow.research_id == research_id,
                            CodeRunRow.payload["background"].as_boolean().is_(True),
                            CodeRunRow.payload["task_context"]["task_id"].as_string() == source.id,
                        )
                    )
                )
                rows = [row for row in rows if row.payload.get("task_context") == context]
                if not rows or run_id is not None and not any(row.id == run_id for row in rows):
                    return
                rows = [
                    row
                    for row in rows
                    if _undelivered(session, row)
                    and row.payload["status"] in {"succeeded", "failed", "timed_out"}
                ]
                if not rows:
                    return
                answered = _answered_code_runs(session, source)
                for row in rows:
                    if (row.id, row.payload["status"]) in answered:
                        row.payload = {**row.payload, "continuation_task_id": source.id}
                rows = [row for row in rows if row.payload.get("continuation_task_id") != source.id]
                if not rows:
                    session.commit()
                    return
                # Keep all completions from a request on the same line of turns.
                # A research action may supersede an unread continuation. An
                # explicit stop still ends the line and suppresses later notices.
                source = latest_background_turn(
                    session, source, skip=lambda row: _was_superseded(session, row)
                )
                if source is None or source.status != "succeeded":
                    return
                worker_scope = source.payload.get("worker")
                delegation = None
                if delegation_id := source.payload.get("delegation_id"):
                    delegation = next(
                        (
                            item
                            for item in research.payload.get("delegations", [])
                            if item["id"] == delegation_id
                        ),
                        None,
                    )
                    if (
                        delegation is None
                        or delegation["status"] not in {"active", "delivering"}
                        or delegation.get("task_id") != source.id
                    ):
                        return
                # A later actual user turn takes priority, including unrelated
                # questions in this research. Host continuations are not user input.
                if worker_scope:
                    # The dispatcher authorized this saved calculation against a
                    # bounded host task, which does not have its own user message.
                    if worker_scope.get("allow_computation") is not True:
                        return
                else:
                    newer = session.scalar(
                        select(EventRow.id)
                        .join(TaskRow, EventRow.task_id == TaskRow.id)
                        .where(
                            TaskRow.research_id == research_id,
                            TaskRow.id != source.id,
                            TaskRow.status.in_(["queued", "running", "waiting_for_input"]),
                            EventRow.payload["data"]["source"].as_string() == "user_request",
                            EventRow.payload["at"].as_string() > source.payload["created_at"],
                        )
                        .limit(1)
                    )
                    if newer is not None:
                        return
                    if not source.payload.get("delegated_request"):
                        try:
                            original = read_user_message(session, source)
                        except ConflictError:
                            return
                        source.payload = {
                            **source.payload,
                            "delegated_request": original.model_dump(mode="json"),
                        }
                summaries = []
                for row in sorted(rows, key=lambda item: item.payload["created_at"]):
                    failed = row.payload.get("error") or row.payload["status"] in {
                        "failed",
                        "timed_out",
                    }
                    summaries.append(
                        f"run_id={row.id}; status={row.payload['status']}; "
                        f"saved_failure={'yes' if failed else 'no'}"
                    )
                message = (
                    "Authorized background code work has finished. Continue the original saved "
                    "request within its existing scope; this host notification grants no new "
                    "scientific execution authority. Read exact saved outputs, stdout/stderr and "
                    "failure details with code.read and code.artifact before interpreting them.\n"
                    + "\n".join(summaries)
                )
                identity = service.actions._continue(
                    session,
                    research,
                    source,
                    owner,
                    message,
                    resources=source.payload["resources"],
                    delegation=delegation,
                    continuation_reason="background_work",
                )
                child = session.get(TaskRow, identity)
                child.payload = {
                    **child.payload,
                    "background_delivery": source.payload.get("background_delivery", False),
                }
                if worker_scope:
                    child.payload = {**child.payload, "worker": worker_scope}
                    source.payload = {**source.payload, "worker_continuation_task_id": identity}
                for row in rows:
                    row.payload = {**row.payload, "continuation_task_id": identity}
                session.commit()
        except NotFoundError:
            # Removed research or a missing real user request cannot authorize
            # a replacement turn. Other failures remain visible in the worker log.
            return
        runtime.submit(owner, research_id, runtime.store.get(owner, research_id, identity))
