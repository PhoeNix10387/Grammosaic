"""Attribute an expert correction to an actual, still-current researcher message."""

from sqlalchemy import func, select

from grammosaic.app.research.user_messages import (
    USER_INPUT_SOURCES,
    bound_user_message,
    request_event_id,
)
from grammosaic.app.storage import EventRow, TaskRow
from grammosaic.errors import InvalidInputError


def verify_pairing_decision(service, owner, study, quote):
    wording = (quote or "").strip()
    if not wording:
        raise InvalidInputError("专家纠正需要引用研究者作出该判断的原话。")
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        data = EventRow.payload["data"]
        record = session.execute(
            select(TaskRow, EventRow.id)
            .join(EventRow, EventRow.id == request_event_id())
            .where(
                TaskRow.research_id == study,
                EventRow.task_id == TaskRow.id,
                EventRow.payload["kind"].as_string() == "message",
                (TaskRow.payload["user_message_event_id"].as_integer().is_(None))
                | (EventRow.generation == TaskRow.generation),
                func.coalesce(TaskRow.payload["work_resolution"]["disposition"].as_string(), "")
                .not_in(("stopped", "superseded")),
                data["role"].as_string() == "user",
                data["source"].as_string().in_(USER_INPUT_SOURCES),
                func.instr(data["text"].as_string(), wording) > 0,
            )
            .order_by(EventRow.id.desc())
            .limit(1)
        ).one_or_none()
        if record is None:
            raise InvalidInputError(
                "当前研究中找不到这段研究者原话。未确认的对应可作为替代情景比较。"
            )
        message = bound_user_message(session, record[0])
        return {"task_id": message.task_id, "event_id": message.event_id, "quote": wording}
