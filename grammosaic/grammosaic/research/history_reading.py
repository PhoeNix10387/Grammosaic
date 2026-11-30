"""One chronological reader over real discussions and saved research products."""

import json
import re
from datetime import UTC, datetime

from sqlalchemy import case, func, select, true

from grammosaic.app import storage as s
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.activities import (
    Activity,
    HistorySource,
    _discussion_events,
    _overview,
)
from grammosaic.research.path import PathTarget


class HistoryReadingSource(HistorySource):
    excerpt: str | None = None


class HistoryReading(Model):
    research_id: str
    activities: list[Activity]
    sources: list[HistoryReadingSource]
    total: int
    ungrouped_count: int
    next_offset: int | None = None


class ActivityWorkItem(Model):
    title: str
    target: PathTarget
    activity_ids: list[str]
    source_task_id: str | None = None
    source_question: str | None = None


class ActivityWorkCatalog(Model):
    activities: list[Activity]
    items: list[ActivityWorkItem]


def activity_work(service, owner, research_id):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        overview = _overview(session, record, limit=None)
        artifact = func.json_each(s.CodeRunRow.payload, "$.artifacts").table_valued("value")
        figures = {}
        for run_id, name, title in session.execute(
            select(
                s.CodeRunRow.id,
                func.json_extract(artifact.c.value, "$.name"),
                func.json_extract(artifact.c.value, "$.view.title"),
            )
            .select_from(s.CodeRunRow)
            .join(artifact, true())
            .where(
                s.CodeRunRow.research_id == research_id,
                s.CodeRunRow.payload["status"].as_string() == "succeeded",
                func.json_type(artifact.c.value, "$.view") == "object",
            )
        ):
            figures.setdefault(run_id, []).append((name, title))
        items = []
        questions = {
            source.ref.id: source.title for source in overview.sources if source.ref.kind == "task"
        }
        for source in overview.sources:
            ids = (
                [source.primary_activity_id] if source.primary_activity_id else source.activity_ids
            )
            origin = {"source_task_id": source.task_id, "source_question": questions.get(source.task_id)}
            kind, identity = source.ref.kind, source.ref.id
            if kind == "code":
                for name, title in figures.get(identity, []):
                    items.append(
                        ActivityWorkItem(
                            title=title,
                            activity_ids=ids,
                            target=PathTarget(kind="code", id=identity, artifact_name=name),
                            **origin,
                        )
                    )
            elif kind in {"analysis", "report", "visualization", "result", "material", "plan"}:
                target = (
                    PathTarget(kind="job", id=source.details["job_id"])
                    if kind == "result"
                    else PathTarget(kind=kind, id=identity)
                )
                items.append(ActivityWorkItem(title=source.title, activity_ids=ids, target=target, **origin))
        return ActivityWorkCatalog(activities=overview.activities, items=items)


def _visible_parts():
    """Project assistant output text/annotations in SQLite, never native receipts."""
    output = func.json_each(s.EventRow.payload, "$.data.response.output").table_valued(
        "key", "value"
    )
    parts = func.json_each(output.c.value, "$.content").table_valued("value")
    return (
        select(
            func.json_group_array(
                func.json_object("message", output.c.key, "part", func.json(parts.c.value))
            )
        )
        .select_from(output)
        .join(parts, true())
        .where(
            func.json_extract(output.c.value, "$.type") == "message",
            func.json_extract(output.c.value, "$.role") == "assistant",
            func.json_extract(parts.c.value, "$.type") == "output_text",
        )
        .correlate(s.EventRow)
        .scalar_subquery()
    )


def _message_projection():
    data = s.EventRow.payload["data"]
    return select(
        s.EventRow.id,
        s.EventRow.task_id,
        s.EventRow.generation,
        s.EventRow.payload["kind"].as_string().label("kind"),
        s.EventRow.payload["at"].as_string().label("at"),
        data["source"].as_string().label("source"),
        data["role"].as_string().label("role"),
        func.coalesce(data["text"].as_string(), data["question"].as_string(), "").label("text"),
        case(
            (s.EventRow.payload["kind"].as_string() == "model_completed", _visible_parts()),
            else_="[]",
        ).label("parts"),
    )


def _text(row):
    if row.kind != "model_completed":
        return row.text
    from grammosaic.assistant.workflows.web_citations import visible_message

    messages = {}
    for part in json.loads(row.parts):
        messages.setdefault(part["message"], []).append(part["part"])
    return "\n\n".join(visible_message({"content": parts}) for parts in messages.values())


def _read_message(session, record, event_id):
    """Read an original event regardless of later task generations or regrouping."""
    try:
        identity = int(event_id)
    except (TypeError, ValueError) as error:
        raise NotFoundError("原消息不存在。") from error
    row = session.execute(
        _message_projection()
        .join(s.TaskRow, s.TaskRow.id == s.EventRow.task_id)
        .where(
            s.TaskRow.research_id == record.id,
            s.EventRow.id == identity,
            _discussion_events(),
        )
    ).first()
    if row is None:
        raise NotFoundError("原消息不属于本研究。")
    # These are the immutable event's own attachments. Never substitute the
    # current task attachments, browser selection or latest scientific object.
    extras = session.execute(
        select(
            s.EventRow.payload["data"]["references"],
            s.EventRow.payload["data"]["evidence"],
            s.EventRow.payload["data"]["trial_focus"],
            s.EventRow.payload["data"]["operation_id"],
        ).where(s.EventRow.id == identity)
    ).one()
    return {
        "event_id": row.id,
        "task_id": row.task_id,
        "generation": row.generation,
        "kind": row.kind,
        "at": row.at,
        "data": {
            "text": _text(row),
            "source": row.source or ("assistant" if row.kind != "message" else "user_request"),
            "role": row.role or ("assistant" if row.kind != "message" else "user"),
            "references": extras[0] or [],
            **{
                key: value
                for key, value in zip(
                    ("evidence", "trial_focus", "operation_id"), extras[1:], strict=True
                )
                if value is not None
            },
        },
    }


def read_message(service, owner, research_id, event_id):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        return _read_message(session, record, event_id)


def _moment(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise InvalidInputError("时间筛选需要 ISO 日期时间。") from error
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _excerpt(text, query):
    """A readable sentence around a match; the read link retains the complete source."""
    text = text.strip()
    if not text:
        return None
    paragraphs = re.split(r"\n\s*\n|(?<=[。！？.!?])\s*", text)
    return next(
        (part.strip() for part in paragraphs if query and query in part.casefold()),
        paragraphs[0].strip(),
    )


def read(
    service,
    owner,
    research_id,
    *,
    activity_id=None,
    query=None,
    after=None,
    before=None,
    offset=0,
    limit=50,
):
    if offset < 0 or not 1 <= limit <= 1000:
        raise InvalidInputError("读取分页参数无效。")
    lower, upper = _moment(after), _moment(before)
    if lower is not None and upper is not None and lower >= upper:
        raise InvalidInputError("起始时间必须早于结束时间。")
    needle = (query or "").strip().casefold()
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        overview = _overview(session, record, activity_id=activity_id, limit=None)
        messages = {
            str(row.id): row
            for row in session.execute(
                _message_projection()
                .join(s.TaskRow, s.TaskRow.id == s.EventRow.task_id)
                .where(
                    s.TaskRow.research_id == research_id,
                    func.json_extract(s.TaskRow.payload, "$.worker").is_(None),
                    _discussion_events(),
                )
            )
        }
        records = list(
            session.execute(
                select(
                    s.MemoryRow.id,
                    s.MemoryRow.payload["title"].as_string(),
                    s.MemoryRow.payload["summary"].as_string(),
                    s.MemoryRow.payload["text"].as_string(),
                    s.MemoryRow.payload["record_type"].as_string(),
                    func.json_type(s.MemoryRow.payload, "$.concern"),
                ).where(s.MemoryRow.research_id == research_id)
            )
        )
        record_text = {
            identity: "\n\n".join(dict.fromkeys(value for value in (summary, text) if value))
            for identity, title, summary, text, record_type, concern in records
        }
        record_details = {
            identity: {"record_type": record_type, "has_concern": concern == "object"}
            for identity, title, summary, text, record_type, concern in records
        }
        from grammosaic.research.records import _guidance

        for entry in _guidance(record):
            record_text[entry.id] = entry.summary or entry.text
            record_details[entry.id] = {"record_type": "expert_guidance", "has_concern": False}
        selected = []
        for source in overview.sources:
            kind = source.ref.kind
            if kind in {"task", "operation", "job", "revision"}:
                continue
            text = record_text.get(source.ref.id, "") if kind == "record" else ""
            if kind == "message":
                message = messages.get(source.ref.id)
                if message is None:
                    continue
                if message.kind == "message" and message.source == "host_continuation":
                    continue
                text = _text(message)
                if not text.strip():
                    continue
            if not needle and kind == "record" and source.status == "superseded":
                continue
            if not needle and kind == "record" and source.ref.id.startswith("operation:"):
                continue
            # Activity-title hits are opened as activities in the same reader;
            # they do not turn every member into a matching original quotation.
            searchable = "\n\n".join((source.title, text))
            if needle and needle not in searchable.casefold():
                continue
            stamp = _moment(source.created_at)
            if not needle and activity_id is None and stamp is None:
                continue
            if lower is not None and (stamp is None or stamp <= lower):
                continue
            if upper is not None and (stamp is None or stamp >= upper):
                continue
            value = HistoryReadingSource(
                **source.model_dump(), excerpt=_excerpt(text or source.title, needle)
            )
            if kind == "message":
                value.read = f"/api/researches/{research_id}/history/messages/{source.ref.id}"
            if kind == "record":
                value.details = {**value.details, **record_details.get(source.ref.id, {})}
            selected.append(value)
        selected.sort(
            key=lambda item: (
                _moment(item.created_at) or datetime.min.replace(tzinfo=UTC),
                int(item.ref.id) if item.ref.kind == "message" else 0,
                item.ref.kind,
                item.ref.id,
            )
        )
        return HistoryReading(
            research_id=research_id,
            activities=overview.activities,
            sources=selected[offset : offset + limit],
            total=len(selected),
            ungrouped_count=sum(item.primary_activity_id is None for item in selected),
            next_offset=offset + limit if offset + limit < len(selected) else None,
        )
