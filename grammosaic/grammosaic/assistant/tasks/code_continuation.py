"""Resume an authorized request after its saved background code work finishes.

Completion notifications resume the originating research task. Durable run markers and
original user messages provide identity; no polling or new scientific authority is
introduced by a host-authored completion message.
"""

import logging

from sqlalchemy import func, select, text
from sqlalchemy.orm import aliased

from grammosaic import policy
from grammosaic.errors import ConflictError, NotFoundError, diagnostic
from grammosaic.research.background_work import responsibility_columns, responsible_turn
from grammosaic.research.task_admission import work_ended
from grammosaic.research.user_messages import USER_INPUT_SOURCES, bound_user_message
from grammosaic.storage.workspace import (
    BACKGROUND_RUN,
    CodeRunRow,
    EventRow,
    ResearchRecord,
    TaskRow,
)

log = logging.getLogger(__name__)
_SAVED_OUTCOMES = ("succeeded", "failed", "timed_out")


def install(runtime):
    service = runtime.store.service

    def completed(owner, research_id, run_id, task_context):
        if task_context is not None:
            _enqueue(runtime, owner, research_id, task_context, run_id)

    service.code_completed = completed

    def stopped(owner, research_id):
        # Stopping one calculation can release other members of its wait group.
        for _, _, context in _pending_contexts(runtime, research_id):
            _enqueue(runtime, owner, research_id, context)

    service.code_stopped = stopped
    # A cancelled queued turn never enters the worker. A waiting turn already
    # left it. In both cases a committed stop can unblock a different request.
    runtime.store.on_stopped = lambda owner, rid, task_id, generation: after_turn(
        runtime, owner, rid, task_id, generation,
    )


def _run_read(run_id, status, interrupted):
    return {
        "run_id": run_id,
        "status": status,
        **({"requires_confirmation": True} if interrupted else {}),
        "read": {"tool": "code.read", "arguments": {"run_id": run_id}},
    }


def completed_run_reads(session, research_id, continuation_id):
    """Return the exact runs that caused this continuation, including earlier saved turns."""
    task_id, _ = responsibility_columns()
    runs = session.execute(
        select(
            CodeRunRow.id, CodeRunRow.payload["status"].as_string(),
            CodeRunRow.payload["background_notice"]["service_interrupted"].as_boolean(),
        )
        .where(
            CodeRunRow.research_id == research_id,
            CodeRunRow.payload["continuation_task_id"].as_string() == continuation_id,
            task_id != continuation_id,
        )
        .order_by(CodeRunRow.payload["created_at"].as_string(), CodeRunRow.id)
    )
    return [_run_read(*run) for run in runs]


def recovery_reads(session, task):
    """Keep the original runs reachable across a bare Continue, regardless of transfer timing."""
    payload = task.payload
    link = (payload.get("session_context") or {}).get("continuation_from") or {}
    reads = (
        completed_run_reads(session, task.research_id, task.id)
        if link.get("reason") == "background_work" else []
    )
    # A service loss inside execute can precede both the tool receipt and the
    # wait handover. The run is then owned directly by this task. Bound the
    # lookup to this user input, even across repeated interruptions of Continue.
    request = payload.get("delegated_request") or {}
    floor = (
        task.generation if payload.get("user_message_event_id")
        else request["generation"] if request.get("task_id") == task.id else 1
    )
    run = CodeRunRow.payload
    task_id, generation = responsibility_columns()
    # An exit can commit before the tool receipt or wait acknowledgement.
    # Saved failure details are just as readable as successful outputs.
    status = run["status"].as_string()
    orphaned = (status == "stopped") & run["interrupted_at"].as_string().is_not(None)
    saved = status.in_(_SAVED_OUTCOMES) & run["continuation_task_id"].as_string().is_(None)
    direct = session.execute(select(CodeRunRow.id, status).where(
        CodeRunRow.research_id == task.research_id,
        task_id == task.id,
        generation.between(floor, task.generation),
        orphaned | saved,
    ).order_by(run["created_at"].as_string(), CodeRunRow.id))
    reads.extend(_run_read(identity, state, state == "stopped") for identity, state in direct)
    return reads


def can_resume_delivery(session, task):
    """Recheck the original request and its saved, still outstanding products at startup."""
    from grammosaic.assistant.tasks.session import before_dispatch
    from grammosaic.research.background_work import (
        inherited_background_link,
        latest_background_turn,
        outstanding_code_ids,
    )

    link = inherited_background_link(task)
    if (
        not link or task.generation != 1 or task.status not in {"queued", "running"}
        or task.payload.get("origin") != "host_continuation"
        or task.payload.get("worker") or task.payload.get("withdrawn") or task.payload.get("result")
    ):
        return False
    parent = session.get(TaskRow, link["task_id"])
    if (
        not parent or parent.research_id != task.research_id
        or parent.generation != link["generation"] or parent.status != "succeeded"
        or parent.payload.get("withdrawn") or latest_background_turn(session, parent) is not task
    ):
        return False
    owner = task.payload.get("owner")
    record = session.execute(select(
        ResearchRecord.owner_id, ResearchRecord.payload["delegations"]
    ).where(ResearchRecord.id == task.research_id)).one_or_none()
    if not record or record.owner_id != owner or parent.payload.get("owner") != owner:
        return False
    mandate = task.payload.get("delegation_id")
    if mandate and not any(
        d["id"] == mandate and d["status"] == "delivering" and d["task_id"] == task.id
        for d in record[1] or ()
    ):
        return False
    try:
        message = bound_user_message(session, task)
        if message is None or message != bound_user_message(session, parent):
            return False
    except ConflictError:
        return False
    if not before_dispatch(session, task):
        return False
    # A saved notification may contain both a confirmed result and another run
    # whose outcome is unknown. Only a confirmed result can wake the assistant.
    runs = session.execute(select(CodeRunRow.id, *responsibility_columns()).where(
        CodeRunRow.research_id == task.research_id,
        CodeRunRow.payload["continuation_task_id"].as_string() == task.id,
        BACKGROUND_RUN,
        CodeRunRow.payload["status"].as_string().in_(_SAVED_OUTCOMES),
    ))
    for run_id, task_id, generation in runs:
        source = session.get(TaskRow, task_id)
        if (
            source and source.generation == generation
            and source.research_id == task.research_id and source.status == "succeeded"
            and latest_background_turn(session, source) is task
            and run_id in outstanding_code_ids(session, source, parent)
        ):
            return True
    return False


def _superseded(task_id):
    """Only a research action can transfer an unread notice from a stopped turn."""
    return select(EventRow.id).join(
        TaskRow, (TaskRow.id == EventRow.task_id) & (TaskRow.generation == EventRow.generation)
    ).where(
        TaskRow.id == task_id, TaskRow.status == "stopped",
        EventRow.payload["kind"].as_string() == "stopped",
        EventRow.payload["data"]["reason"].as_string() == "research_action",
    ).exists()


def _undelivered():
    notice = CodeRunRow.payload["continuation_task_id"].as_string()
    return notice.is_(None) | _superseded(notice)


def after_turn(runtime, owner, research_id, task_id, generation):
    """Cover code which finished before its originating turn became successful."""
    if getattr(runtime, "closing", False):
        return
    from grammosaic.research.background_work import deliver

    try:
        deliver(runtime.store.service, owner, research_id, task_id=task_id)
        for _, _, context in _pending_contexts(runtime, research_id):
            _enqueue(runtime, owner, research_id, context)
    except NotFoundError:
        return  # Research was removed while this turn was closing.
    except Exception:
        queue = getattr(runtime.store.service, "completion_retry", None)
        if not queue:
            raise
        queue.defer(
            ("after_turn", task_id, generation),
            _retry_turn, runtime, owner, research_id, task_id, generation,
        )


def _retry_turn(runtime, owner, research_id, task_id, generation):
    if runtime.closing:
        return
    context = {"task_id": task_id, "generation": generation}
    _retry_notice(runtime, owner, research_id, context)
    after_turn(runtime, owner, research_id, task_id, generation)


def _ready():
    payload = CodeRunRow.payload
    return payload["status"].as_string().in_(_SAVED_OUTCOMES) | (
        payload["background_notice"]["service_interrupted"].as_boolean().is_(True)
    )


def _ready_runs(research_id, source):
    task_id, generation = responsibility_columns()
    return select(CodeRunRow).where(
        CodeRunRow.research_id == research_id, BACKGROUND_RUN,
        task_id == source.id, generation == source.generation, _ready(),
    )


def _pending_contexts(runtime, research_id=None):
    """Look up undelivered runs for the exact attempt responsible for delivery."""
    with runtime.store.service.database.session() as session:
        origin = aliased(TaskRow)
        task_id, generation = responsibility_columns()
        rows = session.execute(
            select(origin.payload["owner"].as_string(), CodeRunRow.research_id,
                   task_id, generation)
            .join(origin, (origin.id == task_id)
                  & (origin.generation == generation)
                  & (origin.research_id == CodeRunRow.research_id))
            .where(
                CodeRunRow.research_id == research_id if research_id else True,
                BACKGROUND_RUN, _ready(), _undelivered(),
                origin.status == "succeeded",
                policy.MULTI_AGENT_ENABLED or origin.payload["worker"].as_string().is_(None),
                func.coalesce(origin.payload["work_resolution"]["generation"].as_integer(), 0)
                != origin.generation,
            ).distinct()
        )
        return [
            (owner, rid, {"task_id": task_id, "generation": generation})
            for owner, rid, task_id, generation in rows
        ]


def recover_deliveries(runtime):
    """Resolve existing turns before checking which saved results they unblock."""
    ready = runtime.store.recover()
    created = recover_notices(runtime)
    if created:
        # Apply the same dispatch checks only to new notices. Already recovered
        # attempts must not be treated as if the service restarted a second time.
        ready.extend(runtime.store.recover(task_ids=created))
    return ready


def recover_notices(runtime):
    """Reconcile the commit/notify gap before the startup dispatch decision.

    Creating the receipt and acknowledging its runs are one transaction. This path
    never starts a worker or repeats a calculation, even after another restart.
    """
    created = []
    for owner, research_id, context in _pending_contexts(runtime):
        try:
            created.extend(_deliver(runtime, owner, research_id, context, recovering=True) or ())
        except (ConflictError, NotFoundError) as error:
            log.warning(
                "Could not restore delivery for research %s (%s)", research_id, diagnostic(error)
            )
    return created


def _retry_notice(runtime, owner, research_id, context):
    if runtime.closing:
        return
    # The notice may have committed just before the submission failed. Reuse
    # that child only if it still owns this delivery and has not started work.
    with runtime.store.database.session() as session:
        queued = [
            task.id for task in session.scalars(select(TaskRow).where(
                TaskRow.research_id == research_id, TaskRow.status == "queued",
                TaskRow.payload["origin"].as_string() == "host_continuation",
            ))
            if can_resume_delivery(session, task)
        ]
    for identity in queued:
        runtime.submit(owner, research_id, runtime.store.get(owner, research_id, identity))
    _enqueue(runtime, owner, research_id, context)


def _enqueue(runtime, owner, research_id, context, run_id=None):
    if getattr(runtime, "closing", False):
        return

    def retry():
        if queue := getattr(runtime.store.service, "completion_retry", None):
            queue.defer(
                ("notice", research_id, context["task_id"], context["generation"]),
                _retry_notice, runtime, owner, research_id, dict(context),
            )
    try:
        future = runtime.turns.submit(
            research_id, _deliver, runtime, owner, research_id, dict(context), run_id
        )
    except RuntimeError as error:
        if not getattr(runtime, "closing", False):
            log.error(
                "Cannot schedule background delivery for %s (%s)", research_id, diagnostic(error)
            )
            retry()
        return

    def finished(value):
        if value.cancelled():
            return
        try:
            value.result()
        except Exception as error:
            log.error("Background code delivery failed for %s (%s)", research_id, diagnostic(error))
            retry()

    future.add_done_callback(finished)


def _ready_siblings(session, source, known, deferred):
    """One wait may join earlier and newly submitted work on the same branch."""
    from grammosaic.research.background_work import (
        inherited_background_link,
        origin_turns,
        outstanding_code_ids,
        pending_delivery_ids,
    )

    ids = pending_delivery_ids(source) - known - deferred
    if not ids or not inherited_background_link(source):
        return
    origins = origin_turns(session, source.research_id, source.id, source.generation)
    outstanding = {}
    for row in session.scalars(select(CodeRunRow).where(
        CodeRunRow.research_id == source.research_id, CodeRunRow.id.in_(ids),
        BACKGROUND_RUN, _ready(), _undelivered(),
    )):
        context = responsible_turn(row.payload) or {}
        origin = context.get("task_id"), context.get("generation")
        if origin not in origins:
            continue
        if origin not in outstanding:
            parent = session.get(TaskRow, origin[0])
            outstanding[origin] = outstanding_code_ids(session, parent, source)
        if row.id in outstanding[origin]:
            yield row


def _deliver(runtime, owner, research_id, context, run_id=None, *, recovering=False):
    service = runtime.store.service
    from grammosaic.research.background_work import (
        deferred_notices,
        deliver,
        latest_background_turn,
        mark,
        outstanding_code_ids,
    )

    with service.database.session() as session:
        scope = session.execute(
            select(TaskRow.payload["worker"], TaskRow.payload["delegation_id"].as_string())
            .where(TaskRow.id == context["task_id"], TaskRow.research_id == research_id,
                   TaskRow.generation == context["generation"])
        ).one_or_none()
    if scope is None:
        return
    worker, delegation_id = scope
    if worker and not policy.MULTI_AGENT_ENABLED:
        return
    if delegation_id:
        with service.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            service.owned(session, owner, research_id)
            source = session.get(TaskRow, context["task_id"])
            if (
                source is None or source.research_id != research_id
                or source.generation != context["generation"]
                or work_ended(source)
                or source.payload.get("delegation_id") != delegation_id
            ):
                return
            if source.status in {"running", "succeeded", "waiting_for_input"}:
                for row in session.scalars(_ready_runs(research_id, source).where(_undelivered())):
                    mark(row, delegation_id)
                session.commit()
        return deliver(
            service, owner, research_id, recovery_id=delegation_id if recovering else None
        )
    if not getattr(runtime, "closing", False):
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
                # Duplicate callbacks must not reload scripts and output tables
                # already handed to an earlier turn under the writer lock.
                ready = _ready_runs(research_id, source)
                rows = list(session.scalars(ready.where(_undelivered())))
                if not rows:
                    return
                # A repeat can still release a sibling whose callback was lost.
                if (
                    run_id is not None and not any(row.id == run_id for row in rows)
                    and not session.scalar(
                        ready.with_only_columns(CodeRunRow.id).where(CodeRunRow.id == run_id)
                    )
                ):
                    return
                origin = source
                # Keep all completions from a request on the same line of turns.
                # A research action may supersede an unread continuation. An
                # explicit stop still ends the line and suppresses later notices.
                source = latest_background_turn(
                    session, source, skip=lambda row: (
                        row.status == "stopped" and session.scalar(select(_superseded(row.id)))
                    )
                )
                if source is None or source.status != "succeeded":
                    return
                pending = outstanding_code_ids(session, origin, source)
                for row in rows:
                    if row.id not in pending:
                        row.payload = {**row.payload, "continuation_task_id": origin.id}
                deferred = deferred_notices(session, source)
                rows = [row for row in rows if row.id in pending and row.id not in deferred]
                if not rows:
                    session.commit()
                    return
                rows.extend(_ready_siblings(session, source, {row.id for row in rows}, deferred))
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
                            EventRow.payload["data"]["source"].as_string().in_(USER_INPUT_SOURCES),
                            EventRow.payload["at"].as_string() > source.payload["created_at"],
                        )
                        .limit(1)
                    )
                    if newer is not None:
                        return
                    try:
                        if bound_user_message(session, source) is None:
                            return
                    except ConflictError:
                        return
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
                if worker_scope:
                    child = session.get(TaskRow, identity)
                    child.payload = {**child.payload, "worker": worker_scope}
                    source.payload = {**source.payload, "worker_continuation_task_id": identity}
                for row in rows:
                    row.payload = {**row.payload, "continuation_task_id": identity}
                session.commit()
            if recovering:
                return [identity]
            queued = runtime.store.get(owner, research_id, identity)
        except NotFoundError:
            # Replacement or research removal can withdraw the queued turn at commit.
            return
        runtime.submit(owner, research_id, queued)
