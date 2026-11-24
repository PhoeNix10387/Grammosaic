"""Bounded scientific child tasks on the ordinary durable task queue."""

import hashlib
import json

from sqlalchemy import select, text

from grammosaic import assistant
from grammosaic.app.storage import ReceiptRecord, TaskRow
from grammosaic.assistant.tasks.store import ACTIVE, task_output
from grammosaic.errors import ConflictError, StaleVersionError
from grammosaic.research.workspace import now


def _parent(runtime, session, ctx):
    row = runtime.store.owned(session, ctx.owner, ctx.research_id, ctx.task_id)
    if row.generation != ctx.task_generation or row.status not in {"queued", "running"}:
        raise StaleVersionError("Originating task is no longer live")
    if row.payload.get("worker"):
        raise ConflictError("Workers cannot create or manage other workers")
    return row


def _receipt(session, owner, operation_id, digest):
    saved = session.get(ReceiptRecord, (owner, operation_id))
    if saved and saved.request_hash != digest:
        raise ConflictError("Operation ID reused")
    return saved.result if saved else None


def _digest(ctx, action, args):
    return hashlib.sha256(
        json.dumps(
            [
                ctx.research_id,
                ctx.task_id,
                ctx.task_generation,
                action,
                args.model_dump(mode="json"),
            ],
            sort_keys=True,
        ).encode()
    ).hexdigest()


def projection(task):
    scope = task["worker"]
    return {
        "id": task["id"],
        "generation": task["generation"],
        "status": task["status"],
        "disposition": (task.get("result") or {}).get("disposition"),
        "title": scope["title"],
        "question": scope["question"],
        "purpose": scope.get("purpose", "research"),
        "references": [ref["request"] for ref in task.get("references", [])],
        "worker_output": (task.get("result") or {}).get("worker_output"),
        "review": scope.get("review", {}).get("nodes"),
        "review_resolution": task.get("review_resolution"),
        "reviewer_initial": task.get("reviewer_initial"),
        "partial_delivery": task.get("partial_delivery"),
        "error": task.get("error"),
        "read": {"tool": "research.worker.read", "arguments": {"worker_id": task["id"]}},
    }


def start(runtime, ctx, args, *, review=None):
    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.assistant.tasks.session import initialize_turn, new_turn
    from grammosaic.assistant.tools.worker_scope import allowed_worker_tools

    if not assistant.MULTI_AGENT_ENABLED:
        raise ConflictError("Independent assistant tasks are disabled.")
    digest = _digest(ctx, "worker.start", args)
    with runtime.store.database.session() as session:
        runtime.store.service.owned(session, ctx.owner, ctx.research_id)
        prior = _receipt(session, ctx.owner, args.operation_id, digest)
        if prior:
            return prior
    references = [
        freeze_reference(runtime.store.service, ctx.owner, ctx.research_id, ref)
        for ref in args.references
    ]
    with runtime.store.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        parent = _parent(runtime, session, ctx)
        prior = _receipt(session, ctx.owner, args.operation_id, digest)
        if prior:
            return prior
        research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
        if review is not None and review.get("report_basis"):
            existing = session.scalar(
                select(TaskRow).where(
                    TaskRow.research_id == ctx.research_id,
                    TaskRow.payload["worker"]["review"]["report_basis"].as_string()
                    == review["report_basis"],
                ).limit(1)
            )
            if existing is not None:
                return projection(task_output(existing))
        runtime.store.usage.admit(research.id, session)
        active = list(
            session.scalars(
                select(TaskRow).where(
                    TaskRow.research_id == ctx.research_id, TaskRow.status.in_(ACTIVE)
                )
            )
        )
        if sum(bool(task.payload.get("worker")) for task in active) >= 2:
            raise ConflictError("At most two scientific workers may run in one research")
        tools = getattr(ctx, "worker_tools", None)
        if tools is None:
            from grammosaic.assistant.tools.dispatcher import ResearchTools

            tools = ResearchTools(runtime.store.service, runtime.config, runtime.retrieval).tools
        from grammosaic.app.research.user_messages import latest_research_user_event

        scope = {
            "user_input_cursor": latest_research_user_event(session, ctx.research_id),
            "parent_task_id": parent.id,
            "parent_generation": parent.generation,
            "delegation_id": parent.payload.get("delegation_id"),
            **{
                key: getattr(args, key)
                for key in (
                    "purpose",
                    "title",
                    "question",
                    "rationale",
                    "expected_output",
                    "allow_computation",
                )
            },
            "allowed_tools": sorted(allowed_worker_tools(tools, args.allow_computation)),
        }
        if review is not None:
            scope["review"] = review
        row = new_turn(
            session,
            research,
            owner=ctx.owner,
            question=args.question,
            resources=parent.payload.get("resources", {}),
            parent_id=parent.id,
            origin="host_continuation",
            references=references,
            extra={"worker": scope},
        )
        initialize_turn(session, research, row, source="host_continuation", message=args.question)
        runtime.store.event(
            session, parent, "worker_created", {"worker_id": row.id, "title": args.title}
        )
        task = task_output(row)
        result = projection(task)
        session.add(
            ReceiptRecord(
                owner_id=ctx.owner,
                operation_id=args.operation_id,
                request_hash=digest,
                result=result,
            )
        )
        session.commit()
    runtime.submit(ctx.owner, ctx.research_id, task)
    return result


def completion_consumed(session, worker, delegation_id, origins):
    """A terminal read counts after its exact coordinator turn succeeds."""
    consumed = worker.payload.get("worker_consumed_by")
    if not consumed:
        return False
    reader = session.get(TaskRow, consumed["task_id"])
    if (
        reader is None
        or reader.research_id != worker.research_id
        or reader.generation != consumed["generation"]
        or reader.status != "succeeded"
        or reader.payload.get("worker")
    ):
        return False
    if delegation_id:
        return reader.payload.get("delegation_id") == delegation_id
    return (reader.id, reader.generation) in origins


def _record_completion_read(runtime, ctx, result):
    from grammosaic.research.background_work import _origin_turns

    with runtime.store.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        reader = _parent(runtime, session, ctx)
        worker = runtime.store.owned(session, ctx.owner, ctx.research_id, result["id"])
        if worker.generation != result["generation"] or worker.status != result["status"]:
            return
        scope = worker.payload["worker"]
        delegation_id = reader.payload.get("delegation_id")
        if scope.get("delegation_id") != delegation_id:
            return
        origins = ()
        if not delegation_id:
            origins = _origin_turns(session, ctx.research_id, reader.id, reader.generation)
            if (scope.get("parent_task_id"), scope.get("parent_generation")) not in origins:
                return
        if not completion_consumed(session, worker, delegation_id, origins):
            worker.payload = {
                **worker.payload,
                "worker_consumed_by": {"task_id": reader.id, "generation": reader.generation},
            }
            session.commit()


def read(runtime, ctx, args):
    with runtime.store.database.session() as session:
        row = runtime.store.owned(session, ctx.owner, ctx.research_id, args.worker_id)
        if not row.payload.get("worker"):
            raise ConflictError("Task is not a scientific worker")
        result = projection(task_output(row))
        review = row.payload["worker"].get("review") or {}
        if row.payload.get("worker_continuation_task_id"):
            result["continuation_read"] = {
                "tool": "research.worker.read",
                "arguments": {"worker_id": row.payload["worker_continuation_task_id"]},
            }
    artifacts = runtime.store.artifacts(ctx.owner, ctx.research_id, args.worker_id)
    # These are actual child reads, retaining their original identities. The
    # coordinator may inspect the exact bodies through the existing evidence reader.
    ctx.results.update(artifacts)
    result["evidence"] = [
        {
            "result_ref": ref,
            "tool": value["tool"],
            "status": value["status"],
            **({"error": value["error"]} if value.get("error") else {}),
        }
        for ref, value in artifacts.items()
    ]
    completion = _report_review_completion(result, review, artifacts)
    if completion:
        result["report_review_completion"] = completion
    if result["status"] not in ACTIVE and result["disposition"] != "wait_background":
        _record_completion_read(runtime, ctx, result)
    return result


def _report_review_completion(result, review, artifacts):
    """Expose completed document reading, without certifying scientific truth."""
    output = result.get("worker_output") or {}
    if (
        review.get("subject") != "report"
        or result["status"] != "succeeded"
        or result.get("disposition") in {"blocked", "wait_background"}
        or not output
        or output.get("review_concerns") != []
    ):
        return None
    reports = []
    for fact in review.get("facts", {}).get("nodes", {}).values():
        report_id = fact.get("report_id")
        if not report_id:
            continue
        reads = [
            ref for ref, artifact in artifacts.items()
            if artifact.get("tool") == "workspace.report.read"
            and artifact.get("status") == "ok"
            and artifact.get("input", {}).get("report_id") == report_id
            and artifact.get("input", {}).get("reading") in {None, "body", "details", "html"}
        ]
        if not reads:
            return None
        reports.append({
            "report_id": report_id,
            "body_read_refs": reads,
        })
    if not reports:
        return None
    return {
        "reports": reports,
        "continuation": (
            "Read this review's findings, actual_read_scope and limitations. If the report "
            "and relevant scope are unchanged and no substantive question remains, deliver "
            "the same report; no new reason or repeated check of all original evidence is "
            "required solely to close review. Check original evidence as needed for a "
            "substantive concern, new finding, changed or stale scope. No remaining concerns "
            "means none within this review's scope, not scientific certainty."
        ),
    }


def stop(runtime, ctx, args):
    digest = _digest(ctx, "worker.stop", args)
    with runtime.store.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        _parent(runtime, session, ctx)
        prior = _receipt(session, ctx.owner, args.operation_id, digest)
        if prior:
            return prior
        row = runtime.store.owned(session, ctx.owner, ctx.research_id, args.worker_id)
        if not row.payload.get("worker"):
            raise ConflictError("Task is not a scientific worker")
        while row.payload.get("worker_continuation_task_id"):
            row = runtime.store.owned(
                session, ctx.owner, ctx.research_id, row.payload["worker_continuation_task_id"]
            )
        from grammosaic.research.background_work import _status

        if _status("worker", row) in ACTIVE:
            from grammosaic.research.background_work import stop_for_task

            research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
            stop_for_task(session, runtime.store.service, research, row.id, row.generation)
            row.status = "stopped"
            row.generation += 1
            row.version += 1
            row.payload = {**row.payload, "updated_at": now()}
            runtime.store.event(session, row, "stopped", {"reason": "worker_stop"})
        result = projection(task_output(row))
        session.add(
            ReceiptRecord(
                owner_id=ctx.owner,
                operation_id=args.operation_id,
                request_hash=digest,
                result=result,
            )
        )
        session.commit()
    runtime.cancel(result["id"])
    return result


def after_turn(runtime, owner, research_id, task_id, generation):
    from grammosaic.assistant.tasks.worker_continuation import after_turn as deliver

    if assistant.MULTI_AGENT_ENABLED:
        deliver(runtime, owner, research_id, task_id, generation)
