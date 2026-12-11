"""Deliver committed Worker completions through ordinary durable continuation turns."""

import json

from sqlalchemy import select, text

from grammosaic.app.storage import TaskRow
from grammosaic.assistant.tasks.interjections import work_ended
from grammosaic.assistant.tasks.workers import completion_consumed
from grammosaic.research.background_work import _origin_turns, background_parent, describe


def after_turn(runtime, owner, research_id, task_id, generation):
    """Refresh running parents normally; wake only parents explicitly waiting for work."""
    if getattr(runtime, "closing", False):
        return
    service = runtime.store.service
    children = []
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        research = service.owned(session, owner, research_id)
        rows = list(session.scalars(select(TaskRow).where(TaskRow.research_id == research_id)))
        continued = {background_parent(row) for row in rows}
        live = any(
            not row.payload.get("worker")
            and row.status in {"queued", "running", "waiting_for_input"}
            for row in rows
        )
        # A scientific review can finish after its author's ordinary answer.
        # Mark only the completion actually observed here, never sweep old studies.
        completed = session.get(TaskRow, task_id)
        if (completed and completed.research_id == research_id and completed.generation == generation
                and completed.status == "succeeded" and (completed.payload.get("worker") or {}).get("review")
                and ((completed.payload.get("result") or {}).get("worker_output") or {}).get("review_concerns")
                and (completed.payload.get("result") or {}).get("disposition") != "blocked"
                and completed.payload["worker"]["review"].get("subject") != "report"
                and not completed.payload.get("worker_completion_task_id") and not completed.payload.get("review_resolution")):
            completed.payload = {**completed.payload, "review_delivery_pending": True}
        if live:
            session.commit()
            return
        for parent in rows:
            if (
                parent.payload.get("worker")
                or parent.status != "succeeded"
                or work_ended(parent)
                or (parent.payload.get("result") or {}).get("disposition") != "wait_background"
            ):
                continue
            delegation_id = parent.payload.get("delegation_id")
            if not delegation_id and (parent.id, parent.generation) in continued:
                continue
            delegation = None
            if delegation_id:
                delegation = next(
                    (
                        d
                        for d in research.payload.get("delegations", [])
                        if d["id"] == delegation_id
                    ),
                    None,
                )
                if (
                    not delegation
                    or delegation["status"] != "waiting"
                    or delegation.get("task_id") != parent.id
                ):
                    continue
            report_wait = (parent.payload.get("result") or {}).get("report_review_wait")
            if report_wait:
                if (parent.id, parent.generation) in continued:
                    continue
                workers = {row.id: row for row in rows if row.payload.get("worker")}
                observed = [workers.get(identity) for identity in report_wait["worker_ids"]]
                if any(
                    row is not None and row.status not in
                    {"succeeded", "failed", "stale", "stopped", "interrupted"}
                    for row in observed
                ):
                    continue
                child_id = service.actions._continue(
                    session,
                    research,
                    parent,
                    owner,
                    "Continue delivery of the original saved report after independent review.",
                    resources=parent.payload["resources"],
                    delegation=delegation,
                    continuation_reason="background_work",
                )
                child = session.get(TaskRow, child_id)
                child.payload = {**child.payload, "report_review_resume": report_wait}
                for worker in observed:
                    if (
                        worker is not None
                        and "report:" + report_wait["report_id"]
                        in (worker.payload["worker"].get("review") or {}).get("nodes", {})
                        and not worker.payload.get("worker_completion_task_id")
                    ):
                        worker.payload = {**worker.payload, "worker_completion_task_id": child_id}
                children.append(child_id)
                continue
            origins = (
                ()
                if delegation_id
                else _origin_turns(session, research_id, parent.id, parent.generation)
            )
            notices = []
            for worker in rows:
                context = worker.payload.get("worker") or {}
                if (
                    not context
                    or worker.payload.get("worker_completion_task_id")
                    or worker.payload.get("worker_continuation_task_id")
                    or worker.status
                    not in {"succeeded", "failed", "stale", "stopped", "interrupted"}
                    or (worker.payload.get("result") or {}).get("disposition") == "wait_background"
                ):
                    continue
                origin = (context.get("parent_task_id"), context.get("parent_generation"))
                source = session.get(TaskRow, origin[0]) if origin[0] else None
                if (not source or source.generation != origin[1] or source.status != "succeeded"
                        or work_ended(source)):
                    continue
                if delegation_id:
                    if context.get("delegation_id") != delegation_id:
                        continue
                elif origin not in origins:
                    continue
                if completion_consumed(session, worker, delegation_id, origins):
                    continue
                notices.append(worker)
            if not notices:
                continue
            message = (
                "The delegated Worker tasks reached the saved states below. Continue the "
                "original request within its existing authority. Read research.worker.read "
                "for exact findings, partial work and failures; verify decisive evidence "
                "with its original readers before adopting it.\n"
                + "\n".join(
                    json.dumps(describe("worker", row), ensure_ascii=False) for row in notices
                )
            )
            child_id = service.actions._continue(
                session,
                research,
                parent,
                owner,
                message,
                resources=parent.payload["resources"],
                delegation=delegation,
                continuation_reason="background_work",
            )
            for worker in notices:
                worker.payload = {**worker.payload, "worker_completion_task_id": child_id}
            children.append(child_id)
        if not children:
            for worker in rows:
                if (not worker.payload.get("review_delivery_pending") or worker.payload.get("review_resolution")
                        or worker.payload.get("worker_completion_task_id") or worker.status != "succeeded"):
                    continue
                scope = worker.payload["worker"]
                parent = session.get(TaskRow, scope["parent_task_id"])
                if (not parent or parent.research_id != research_id or parent.generation != scope["parent_generation"]
                        or work_ended(parent)
                        or parent.status != "succeeded" or (parent.payload.get("result") or {}).get("disposition") not in {"answer", "deliver"}):
                    continue
                mandate = next((d for d in research.payload.get("delegations", [])
                                if d["id"] == parent.payload.get("delegation_id")), None)
                if mandate and mandate["status"] != "completed":
                    continue
                message = (
                    "Reassess the delivered interpretation using this completed independent review. "
                    "Read its objections, check the decisive evidence, correct affected findings or document "
                    "why the original reading holds, and resolve the review. Deliver the current scientific "
                    "answer to the researcher, including what changed and why. "
                    + json.dumps(describe("worker", worker), ensure_ascii=False)
                )
                child_id = service.actions._continue(
                    session, research, parent, owner, message, resources=parent.payload["resources"],
                    continuation_reason="interpretation_review",
                )
                child = session.get(TaskRow, child_id)
                child.payload = {**child.payload, "interpretation_review_id": worker.id}
                worker.payload = {**worker.payload, "worker_completion_task_id": child_id, "review_delivery_pending": False}
                children.append(child_id)
                break
        session.commit()
    for child in children:
        runtime.submit(owner, research_id, runtime.store.get(owner, research_id, child))
