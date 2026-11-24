"""Deliver the preparations registered by one user message in a single turn."""

import logging

from sqlalchemy import text

from grammosaic.app.storage import PreparationRow, TaskRow
from grammosaic.research.delegations import finish_background, put, queue_delivery, same_direction

log = logging.getLogger(__name__)
ACTIVE = {"queued", "running", "waiting_for_input"}


def key(value):
    if (
        value["deliverable"] == "preparation_overview"
        and value.get("source_task_id")
        and value.get("message_event_id") is not None
    ):
        return value["source_task_id"], value["message_event_id"]
    return None


def has_group_delivery(record, task):
    group = task.payload.get("preparation_delivery_group") or {}
    return any(
        value["id"] in group.get("delegation_ids", [])
        and value["task_id"] == task.id
        and value["status"] in {"delivering", "needs_input"}
        for value in record.payload.get("delegations", [])
    )


def _members(record, origin):
    return [value for value in record.payload.get("delegations", []) if key(value) == origin]


def dispatch(service, owner, research_id, *, origin=None, task_id=None):
    """Seal membership when the originating turn ends and use the saved job states."""
    if getattr(service.actions.runtime, "closing", False):
        return
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        origins = {
            group
            for value in record.payload.get("delegations", [])
            if (group := key(value)) is not None
            and value["status"] == "waiting"
            and (origin is None or group == origin)
            and (task_id is None or group[0] == task_id)
        }
    if not origins:
        return
    for group in sorted(origins):
        with service.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            record = service.owned(session, owner, research_id)
            source = session.get(TaskRow, group[0])
            if source is None or source.research_id != research_id or source.status in ACTIVE:
                continue
            task = _queue(service, session, record, source, _members(record, group))
            session.commit()
        if task:
            service.actions.runtime.submit(
                owner, research_id, service.actions.tasks.get(owner, research_id, task)
            )


def _queue(service, session, record, source, values):
    waiting = []
    for value in values:
        if value["status"] != "waiting":
            continue
        wait = value.get("waiting") or {}
        row = session.get(PreparationRow, wait.get("id")) if wait.get("id") else None
        if (
            row is None
            or row.research_id != record.id
            or row.generation != wait.get("generation")
            or row.binding.get("delegation_id") != value["id"]
        ):
            # The old delegation must not wait on or read a replacement generation.
            waiting.append((value, None))
        elif row.status in ACTIVE:
            return None
        else:
            waiting.append((value, row))
    if not waiting:
        return None
    ready, branches = [], []
    for value, row in waiting:
        if row is None:
            if len(values) == 1:
                continue
            reason = "原准备记录或代次已变化，无法读取原准备。"
            wait = value.get("waiting") or {}
            branches.append(
                {
                    "preparation_job_id": value["preparation_job_id"],
                    "generation": wait.get("generation"),
                    "status": "stale",
                    "plan_id": (value.get("plan") or {}).get("id"),
                    "error": reason,
                }
            )
            put(
                record,
                {
                    **value,
                    "status": "needs_input",
                    "waiting": None,
                    "preparation_job_id": None,
                    "feedback": reason,
                },
            )
            continue
        issues = row.payload.get("public_issues") or []
        error = "；".join(issue["message"] for issue in issues) or row.payload.get("error")
        branch = {
            "preparation_job_id": row.id,
            "generation": row.generation,
            "status": row.status,
            "plan_id": (value.get("plan") or {}).get("id"),
            "error": error,
        }
        branches.append(branch)
        if row.status == "ready" and not error and same_direction(record, value):
            ready.append((value, row))
        elif row.status == "ready" and not error:
            branch["status"] = "plan_changed"
            branch["error"] = "原资料已保存，但方案内容已改变。"
            put(
                record,
                {
                    **value,
                    "status": "needs_input",
                    "waiting": None,
                    "feedback": branch["error"],
                },
            )
        else:
            put(
                record,
                {
                    **value,
                    "status": "stopped" if row.status == "stopped" else "failed",
                    "waiting": None,
                    "feedback": error or "后台工作未完成，原请求仍保留。",
                },
            )
    if len(values) == 1:
        if not ready:
            return None
        return finish_background(
            service,
            session,
            record,
            {**ready[0][0], "feedback": "原资料已准备，等待概述。"},
            resources=source.payload["resources"],
        )
    # A branch stopped before the final callback already owns its terminal state.
    for value in values:
        if value["status"] not in {"stopped", "failed", "interrupted"}:
            continue
        if any(branch["preparation_job_id"] == value["preparation_job_id"] for branch in branches):
            continue
        row = session.get(PreparationRow, value["preparation_job_id"])
        if row and row.research_id == record.id and row.binding.get("delegation_id") == value["id"]:
            branches.append(
                {
                    "preparation_job_id": row.id,
                    "generation": row.generation,
                    "status": value["status"],
                    "plan_id": (value.get("plan") or {}).get("id"),
                    "error": value.get("feedback"),
                }
            )
    if not ready:
        if any(branch["status"] != "stopped" for branch in branches):
            try:
                with session.begin_nested():
                    _record_unavailable(service, session, record, source, values, branches)
            except Exception:
                log.exception(
                    "Grouped preparation failure notice could not be saved (%s)", source.id
                )
        return None
    primary = ready[0][0]
    try:
        with session.begin_nested():
            # The primary retains the existing one-preparation delivery shape.
            task = queue_delivery(
                service,
                session,
                record,
                {**primary, "feedback": "同一请求的资料准备已结束，等待一份合并说明。"},
                resources=source.payload["resources"],
            )
            targets = []
            for value, row in ready:
                put(
                    record,
                    {
                        **value,
                        "status": "delivering",
                        "task_id": task,
                        "waiting": None,
                        "feedback": "已提交同一请求的合并资料概述。",
                    },
                )
                row.payload = {**row.payload, "overview_task_id": task, "overview_error": None}
                targets.append(
                    {
                        "preparation_job_id": row.id,
                        "expected_generation": row.generation,
                        "source_preparation_id": row.payload["source_preparation_id"],
                        "preparation_id": row.payload["preparation_id"],
                    }
                )
            child = session.get(TaskRow, task)
            child.payload = {
                **child.payload,
                "preparation_delivery_group": {
                    "targets": targets,
                    "branches": branches,
                    "delegation_ids": [item[0]["id"] for item in ready],
                },
            }
        return task
    except Exception:
        log.exception("Grouped preparation overview could not be queued (%s)", primary["id"])
        for value, _ in ready:
            put(
                record,
                {
                    **value,
                    "status": "failed",
                    "waiting": None,
                    "feedback": "原产物已保存，但后续说明未能提交；可继续原交付。",
                },
            )
        return None


def _record_unavailable(service, session, record, source, values, branches):
    """Make the saved failures visible in the original conversation without inference."""
    from grammosaic.assistant.tasks.session import initialize_turn, new_turn
    from grammosaic.assistant.tasks.store import TaskResult

    labels = {
        (value.get("plan") or {}).get("id"): (value.get("plan") or {}).get("title")
        for value in values
    }
    heading = "这一组资料准备没有可概述的就绪分支。"
    gaps = [
        f"{labels.get(branch['plan_id']) or branch['plan_id'] or branch['preparation_job_id']}："
        + (branch["error"] or ("已停止。" if branch["status"] == "stopped" else "准备未完成。"))
        for branch in branches
    ]
    row = new_turn(
        session,
        record,
        owner=record.owner_id,
        question=heading,
        resources=source.payload["resources"],
        parent_id=source.id,
        origin="host_continuation",
    )
    initialize_turn(
        session,
        record,
        row,
        source="host_continuation",
        message=heading,
        continuation_from={"task_id": source.id, "reason": "background_delivery"},
    )
    result = TaskResult(
        kind="preparation",
        status="answered",
        disposition="blocked",
        text="\n".join([heading, *[f"- {gap}" for gap in gaps]]),
        gaps=gaps,
    ).model_dump(mode="json")
    row.status = "succeeded"
    row.version += 1
    row.payload = {
        **row.payload,
        "result": result,
        "preparation_delivery_group": {"branches": branches},
    }
    service.actions.tasks.event(session, row, "result", result)
