"""Attribute an expert correction to an actual, still-current researcher message."""

from sqlalchemy import func, select

from grammosaic.app.research.user_messages import USER_INPUT_SOURCES, read_user_message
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
            .join(EventRow, EventRow.id == TaskRow.payload["user_message_event_id"].as_integer())
            .where(
                TaskRow.research_id == study,
                EventRow.task_id == TaskRow.id,
                EventRow.generation == TaskRow.generation,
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
        message = read_user_message(session, record[0], event_id=record[1])
        return {"task_id": message.task_id, "event_id": message.event_id, "quote": wording}
