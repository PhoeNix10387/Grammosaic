"""A persistent research scope carried by the existing assistant/task queues."""

from sqlalchemy.orm import object_session

from grammosaic.errors import ConflictError, StaleVersionError


def active_for_task(record, task):
    if task is None or not task.payload.get("delegation_id"):
        return None
    from grammosaic.research.delegations import find

    value = find(record, task.payload["delegation_id"])
    if value["task_id"] != task.id or value["status"] not in {"active", "delivering", "waiting"}:
        raise StaleVersionError("研究委托已暂停或结束，不能继续修改。")
    return value


def check_background_finished(record, value, *, withdrawing=()):
    """The execution records own completion state."""
    session = object_session(record)
    from grammosaic.research.background_work import pending

    work = [item for item in pending(session, record, value["id"]) if item["id"] not in withdrawing]
    if work:
        message = (
            "后台代码尚未结束，请等待原计算结束后再完成交付。"
            if any(item["kind"] == "code" for item in work)
            else "后台分析尚未结束，请先读取完成后的结果。"
        )
        raise ConflictError(message)


def finalize(record, task, *, narrative=None):
    from grammosaic.research.delegations import put
    from grammosaic.research.delivery import requested_products
    from grammosaic.research.shelf_delivery import require_shelf_delivery

    value = active_for_task(record, task)
    if value is None:
        raise ConflictError("没有进行中的研究委托。")
    check_background_finished(record, value)
    require_shelf_delivery(record, value)
    artifacts = requested_products(
        object_session(record), record, value, task, {}, narrative=narrative,
    )
    put(
        record,
        {
            **value,
            "status": "completed",
            "delivered_artifacts": artifacts,
            "feedback": "研究报告已保存。",
        },
    )
