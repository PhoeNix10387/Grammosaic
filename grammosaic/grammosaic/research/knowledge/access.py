"""A borrowed reading is not a transferable receipt or a permanent CLI permission."""

from __future__ import annotations

import fcntl
import logging

from sqlalchemy import and_, delete, func, or_, select, text, update
from sqlalchemy.dialects.sqlite import insert

from grammosaic.errors import NotFoundError, StaleVersionError
from grammosaic.storage.workspace import (
    EventRow,
    KnowledgeUseRow,
    KnowledgeWithdrawal,
    ModelRequestRow,
    ModelResponseRow,
    PersonalKnowledgeRow,
    TaskRow,
    TaskThreadRow,
)

log = logging.getLogger(__name__)


def track(session, study, identities, attempt):
    """Finish looking up the data first. Serialize only release of a private edition."""
    if not identities:
        return
    ids = set(identities)
    task_id = (attempt.get("task_id") if isinstance(attempt, dict) else "") or ""
    generation = (attempt.get("generation") if isinstance(attempt, dict) else 0) or 0
    # This helper is called only from read sessions. Keep pagination, hashing
    # and table decoding out of the SQLite writer critical section.
    session.commit()
    session.execute(text("BEGIN IMMEDIATE"))
    if ids != set(
        session.scalars(select(PersonalKnowledgeRow.id).where(PersonalKnowledgeRow.id.in_(ids)))
    ):
        raise NotFoundError("这份个人资料已经撤回。")
    if task_id and not session.scalar(
        select(TaskRow.id).filter_by(
            id=task_id, research_id=study, generation=generation, status="running"
        )
    ):
        raise StaleVersionError("助手运行已结束。")
    record_use(session, study, ids, task_id, generation)
    session.commit()


def record_use(session, study, ids, task_id, generation):
    """Record the approved private editions in the caller's admission transaction."""
    thread = None
    last = 0
    if task_id:
        thread = session.scalar(
            select(TaskThreadRow.thread_id).filter_by(task_id=task_id, generation=generation)
        )
        last = (
            session.scalar(
                select(func.max(EventRow.id)).filter_by(task_id=task_id, generation=generation)
            )
            or 0
        )
    session.execute(
        insert(KnowledgeUseRow).on_conflict_do_nothing(),
        [
            dict(
                research_id=study,
                edition_id=key,
                task_id=task_id,
                generation=generation,
                thread_id=thread,
                after_event=last,
            )
            for key in ids
        ],
    )


def _produced_after(use):
    # Preserve the researcher's own questions, even if this task inherited
    # its context before the first call. A later user quote is their input.
    return and_(
        EventRow.task_id == use.task_id,
        EventRow.generation == use.generation,
        EventRow.id > use.after_event,
        ~and_(
            EventRow.payload["kind"].as_string() == "message",
            func.coalesce(EventRow.payload["data"]["source"].as_string(), "").in_(
                ("user_request", "initial_question")
            ),
        ),
    )


def assistant_history(study):
    """A human can still read a delivered answer. It cannot restore a withdrawn quote."""
    return (
        ~select(1)
        .select_from(KnowledgeUseRow)
        .join(KnowledgeWithdrawal, KnowledgeWithdrawal.id == KnowledgeUseRow.edition_id)
        .where(KnowledgeUseRow.research_id == study, _produced_after(KnowledgeUseRow))
        .exists()
    )


def withdrawn(session, study, task_id, generation):
    """Check the original borrower, even after stop, resume or CLI cleanup."""
    use = KnowledgeUseRow
    return (
        session.scalar(
            select(use.edition_id)
            .join(KnowledgeWithdrawal, KnowledgeWithdrawal.id == use.edition_id)
            .where(use.research_id == study, use.task_id == task_id, use.generation == generation)
            .limit(1)
        )
        is not None
    )


def inherit_history(session, study, task_id, events):
    """A new thread may have obtained a quote by reading an earlier reply."""
    if not task_id or not events:
        return False
    ids = set(
        session.scalars(
            select(KnowledgeUseRow.edition_id)
            .join(EventRow, _produced_after(KnowledgeUseRow))
            .where(KnowledgeUseRow.research_id == study, EventRow.id.in_([e.id for e in events]))
        )
    )
    if not ids:
        return False
    generation = session.scalar(select(TaskRow.generation).filter_by(id=task_id, research_id=study))
    track(session, study, ids, dict(task_id=task_id, generation=generation))
    return True


def inherit_thread(session, study, cursor):
    """Keep the original permission when continuing a CLI conversation across tasks."""
    if not cursor.thread_id:
        return
    use = KnowledgeUseRow
    # A fresh context can read history before it has a CLI thread id.
    # Resolve such reads via the original task binding on the next handoff.
    prior = session.scalars(
        select(use.edition_id)
        .where(
            use.research_id == study,
            or_(
                use.thread_id == cursor.thread_id,
                and_(
                    use.thread_id.is_(None),
                    select(1)
                    .select_from(TaskThreadRow)
                    .where(
                        TaskThreadRow.task_id == use.task_id,
                        TaskThreadRow.generation == use.generation,
                        TaskThreadRow.thread_id == cursor.thread_id,
                    )
                    .exists(),
                ),
            ),
            ~use.edition_id.in_(select(KnowledgeWithdrawal.id)),
        )
        .distinct()
    ).all()
    if prior:
        session.execute(
            insert(use).on_conflict_do_nothing(),
            [
                dict(
                    research_id=study,
                    edition_id=i,
                    task_id=cursor.task_id,
                    generation=cursor.generation,
                    thread_id=cursor.thread_id,
                    after_event=0,
                )
                for i in prior
            ],
        )


def transient(artifact, results):
    """A reread has exactly the authority of the original, including nested selections."""
    seen = set()
    while artifact and artifact.get("tool") == "evidence.result":
        ref = artifact.get("object_ref") or (artifact.get("input") or {}).get("result_ref")
        if not ref or ref in seen:
            return False
        seen.add(ref)
        artifact = results.get(ref.partition("#")[0])
    if not artifact:
        return False
    tool = artifact.get("tool")
    if tool == "research.history":
        return bool(
            ((artifact.get("data") or {}).get("value") or {}).get("includes_personal_notes")
        )
    if tool in {"knowledge.find", "knowledge.recipe", "knowledge.retain"}:
        return True
    if tool not in {"knowledge.rows", "knowledge.read", "knowledge.compare", "knowledge.contrast"}:
        return False
    return ((artifact.get("data") or {}).get("value") or {}).get("collection") != "study"


def late_usage(data):
    """Only the accounting receipt survives withdrawal, never provider diagnostics."""
    from grammosaic.platform.codex_usage import USAGE_FIELDS, is_codex_receipt

    metrics = data.get("metrics") or {}
    if not is_codex_receipt(metrics):
        return None
    kept = {
        key: metrics[key]
        for key in (
            "codex_thread_id",
            "codex_turn_id",
            "codex_resumed",
            "codex_usage_incomplete",
            "codex_not_sent",
        )
        if key in metrics
    }
    # A repeated cumulative reading on interrupt is not a receipt for zero
    # tokens. Keep just the flag, never diagnostics about the partial output.
    if metrics.get("codex_interrupted") is True:
        kept["codex_interrupted"] = True
    if "codex_thread_usage" in metrics:
        usage = metrics["codex_thread_usage"]
        kept["codex_thread_usage"] = {
            key: usage[key]
            for key in USAGE_FIELDS.values()
            if isinstance(usage, dict) and type(usage.get(key)) is int
        }
    return {"call_id": data.get("call_id"), "metrics": kept, "discarded": True}


def _forget_requests(session, task_id, generation, after):
    subset = (EventRow.task_id == task_id, EventRow.generation == generation, EventRow.id > after)
    events = select(EventRow.id).where(*subset)
    for model in (ModelRequestRow, ModelResponseRow):
        session.execute(
            delete(model)
            .where(model.event_id.in_(events))
            .execution_options(synchronize_session=False)
        )
    # A stopped call can win the write lock just before withdrawal. Apply the
    # same rule as late_audit without changing event IDs or delivered answers.
    kind = func.coalesce(
        EventRow.payload["call_kind"].as_string(), EventRow.payload["kind"].as_string()
    )
    for event in session.scalars(
        select(EventRow).where(*subset, kind.in_(("late_model_completed", "late_model_failed")))
    ):
        receipt = late_usage(event.payload["data"])
        if receipt is None:
            event.payload = {"kind": "withdrawn", "at": event.payload["at"], "data": {}}
        else:
            event.payload = {**event.payload, "data": receipt}
    # Leave measured usage and call timing intact. An archived replay can no
    # longer be opened; the original researcher request remains in the study.
    session.execute(
        update(EventRow)
        .where(*subset, EventRow.payload["kind"].as_string().in_(
            ("model_started", "native_request", "native_feedback")
        ))
        .values(
            payload=func.json_set(
                func.json_remove(EventRow.payload, "$.data.request_archive"),
                "$.data.input_withdrawn",
                1,
            )
        )
        .execution_options(synchronize_session=False)
    )


def revoke(session, identity, at):
    """Discard resumable handles before returning from the transaction, including borrowers."""
    rows = session.scalars(select(KnowledgeUseRow).filter_by(edition_id=identity)).all()
    if not rows:
        return
    affected = {r.research_id for r in rows}
    # A side question can read the note before its first CLI response binds
    # the shared thread. A later attempt of the same task is a different cursor.
    bindings = {
        (study, task, generation): thread
        for study, task, generation, thread in session.execute(
            select(
                TaskRow.research_id,
                TaskThreadRow.task_id,
                TaskThreadRow.generation,
                TaskThreadRow.thread_id,
            )
            .join(TaskRow)
            .where(TaskRow.research_id.in_(affected), TaskThreadRow.thread_id.is_not(None))
        )
    }
    attempts = {}
    threads = {}
    for row in rows:
        row.pending = True
        if not row.task_id:
            continue
        attempt = row.research_id, row.task_id, row.generation
        attempts[attempt] = row.after_event
        if thread := row.thread_id or bindings.get(attempt):
            key = row.research_id, thread
            threads[key] = min(threads.get(key, row.after_event), row.after_event)
    for (study, task, generation), thread in bindings.items():
        if (study, task, generation) in attempts or (study, thread) not in threads:
            continue
        # Keep the borrower's boundary after the cursor itself is retired.
        after = threads[study, thread]
        session.add(
            KnowledgeUseRow(
                research_id=study,
                task_id=task,
                generation=generation,
                edition_id=identity,
                after_event=after,
                pending=True,
            )
        )
        attempts[study, task, generation] = after
    for (study, task_id, generation), after in attempts.items():
        task = session.get(TaskRow, task_id)
        if task is None or task.research_id != study:
            continue
        _forget_requests(session, task_id, generation, after)
        if task.generation == generation and task.status in {"running", "queued", "stopping"}:
            task.status = "stopped"
            task.generation += 1
            task.version += 1
            session.add(
                EventRow(
                    task_id=task.id,
                    generation=task.generation,
                    payload={
                        "kind": "stopped",
                        "at": at,
                        "data": {"reason": "所用的个人笔记已撤回，请按现有依据重新提问。"},
                    },
                )
            )
    session.execute(
        delete(TaskThreadRow)
        .where(
            TaskThreadRow.task_id.in_(select(TaskRow.id).where(TaskRow.research_id.in_(affected)))
        )
        .execution_options(synchronize_session=False)
    )


def pending(session, study=None):
    query = select(KnowledgeUseRow.research_id).filter_by(pending=True)
    return session.scalar((query if study is None else query.filter_by(research_id=study)).limit(1))


def cleanup(database, root, study=None, *, service=None):
    """Retry after a process exits. Never traverse any upload, script or account home."""
    from grammosaic.research.private_files import _hold

    # Only one cleaner may act on a list of pending sessions. Recheck the list
    # inside that lock, before newly admitted writers may create another home.
    try:
        with _hold(root, fcntl.LOCK_EX):
            _cleanup(database, root, study, service)
    except (BlockingIOError, FileNotFoundError):
        return


def _cleanup(database, root, study, service):
    from grammosaic.errors import diagnostic
    from grammosaic.research.private_files import CLI_SCOPES, remove_tree, study_path

    query = select(
        KnowledgeUseRow.research_id,
        KnowledgeUseRow.edition_id,
        KnowledgeUseRow.task_id,
        KnowledgeUseRow.generation,
    ).filter_by(pending=True)
    if study is not None:
        query = query.filter_by(research_id=study)
    with database.session() as session:
        rows = session.execute(query).all()
    for rid in {r.research_id for r in rows}:
        tasks = [r for r in rows if r.research_id == rid]
        try:
            if service is not None:
                if cancel := getattr(service, "cancel_private_attempt", None):
                    for r in tasks:
                        if r.task_id:
                            cancel(r.task_id, generation=r.generation)
                if retire := getattr(service, "retire_cli", None):
                    retire(rid)
            for area in ("codex-surrogate", *(f"cli-state/{s}/researches" for s in CLI_SCOPES)):
                remove_tree(study_path(root, area, rid))
        except (OSError, RuntimeError) as error:
            log.warning("Private assistant cleanup pending (%s)", diagnostic(error))
            continue
        with database.session() as session:
            # Keep only the opaque event boundary until the borrowing study
            # is deleted. It is used by both history reads after a restart.
            session.execute(
                update(KnowledgeUseRow)
                .where(
                    KnowledgeUseRow.research_id == rid,
                    KnowledgeUseRow.pending,
                    KnowledgeUseRow.edition_id.in_({r.edition_id for r in tasks}),
                )
                .values(pending=False, thread_id=None)
            )
            session.commit()
