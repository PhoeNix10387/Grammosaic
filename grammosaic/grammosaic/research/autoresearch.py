"""A persistent research scope carried by the existing assistant/task queues."""

from sqlalchemy.orm import object_session

from grammosaic.app.storage import PreparationRow, RelationshipJobRow
from grammosaic.errors import ConflictError, StaleVersionError


def active_for_task(record, task):
    if task is None or not task.payload.get("delegation_id"):
        return None
    from grammosaic.research.delegations import find

    value = find(record, task.payload["delegation_id"])
    if value["deliverable"] != "research":
        return None
    if value["task_id"] != task.id or value["status"] not in {"active", "delivering", "waiting"}:
        raise StaleVersionError("研究委托已暂停或结束，不能继续修改。")
    return value


def plan_saved(record, task, plan):
    from grammosaic.research.delegations import put

    value = next(
        (
            d
            for d in record.payload.get("delegations", [])
            if d["id"] == task.payload.get("delegation_id")
        ),
        None,
    )
    if not value:
        return
    if value["deliverable"] != "research":
        return
    targets = list(value["targets"])
    target = {"kind": "plan", "id": plan["id"]}
    if target not in targets:
        targets.append(target)
    put(record, {
        **value, "plan": plan, "targets": targets,
        "result": value.get("result") if value.get("plan") == plan else None,
    })


def check_background_finished(record, value):
    """The worker rows, rather than a delayed callback, own completion state."""
    session = object_session(record)
    waiting = value["waiting"]
    if waiting is not None:
        row = session.get(
            PreparationRow if waiting["kind"] == "preparation" else RelationshipJobRow,
            waiting["id"],
        )
        if (
            row is None
            or row.research_id != record.id
            or row.generation != waiting["generation"]
            or row.binding.get("delegation_id") != value["id"]
            or (waiting["kind"] != "preparation" and row.kind != waiting["kind"])
            or row.status not in {"ready", "succeeded", "failed", "stopped", "interrupted", "stale"}
        ):
            raise ConflictError("后台分析尚未结束，请先读取完成后的结果。")
    from grammosaic.research.background_work import pending

    work = pending(session, record, value["id"])
    if work:
        message = (
            "后台代码尚未结束，请等待原计算结束后再完成研究报告。"
            if any(item["kind"] == "code" for item in work)
            else "后台分析尚未结束，请先读取完成后的结果。"
        )
        raise ConflictError(message)


def finalize(record, task):
    from grammosaic.research.delegations import put
    from grammosaic.research.shelf_delivery import require_shelf_delivery

    value = active_for_task(record, task)
    if value is None:
        raise ConflictError("没有进行中的研究委托。")
    check_background_finished(record, value)
    require_shelf_delivery(record, value)
    put(
        record,
        {
            **value,
            "status": "completed",
            "waiting": None,
            "feedback": "研究报告已保存。",
        },
    )
