"""Persist actual user text separately from host-authored continuation messages.

This records provenance and the submitted target, never recognition of run intent.
Only a trusted semantic router may use a recognized start request to call the
internal action host; the existence of a user message alone grants no authority.
"""

from pydantic import Field, ValidationError
from sqlalchemy import JSON, func, select

from grammosaic.app.research.discussion_contracts import ResearchObjectSnapshot
from grammosaic.app.storage import EventRow, TaskRow
from grammosaic.errors import ConflictError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import ResearchExplorationQuery, TrialChoice
from grammosaic.research.workspace import now

USER_INPUT_SOURCES = ("user_request", "initial_question")


class MessageTrialFocus(Model):
    read_query: ResearchExplorationQuery
    trial_id: str
    trial_version: int
    variables: list[TrialChoice]
    sample_variables: list[TrialChoice] | None = None


class UserMessage(Model):
    event_id: int = Field(ge=1)
    task_id: str
    generation: int = Field(ge=1)
    operation_id: str
    text: str
    references: list[ResearchObjectSnapshot] = Field(default_factory=list)
    trial_focus: MessageTrialFocus | None = None


def record_user_message(session, research, task, *, operation_id, text, source="user_request"):
    """Called only at real input boundaries, in their existing write transaction."""
    if source not in USER_INPUT_SOURCES:
        raise ValueError("A saved user message requires a user input source")
    if task.research_id != research.id or not isinstance(text, str) or not text.strip():
        raise ConflictError("真实用户消息需要同研究的非空原文。")
    data = {
        "role": "user",
        "source": source,
        "operation_id": operation_id,
        "text": text,
        "references": task.payload.get("references", []),
    }
    event = EventRow(
        task_id=task.id,
        generation=task.generation,
        payload={"kind": "message", "at": now(), "data": data, "replacement_tracking": True},
    )
    session.add(event)
    session.flush()
    task.payload = {**task.payload, "user_message_event_id": event.id}
    return read_user_message(session, task, event_id=event.id)


def read_user_message(session, task, *, event_id=None):
    """Read the current generation's actual message; generic user-role events do not qualify."""
    current_id = task.payload.get("user_message_event_id")
    if (
        type(current_id) is not int
        or current_id < 1
        or (event_id is not None and event_id != current_id)
    ):
        raise ConflictError("本代次没有匹配的真实用户消息。")
    event = session.get(EventRow, current_id)
    if (
        event is None
        or event.task_id != task.id
        or event.generation != task.generation
        or event.payload.get("kind") != "message"
    ):
        raise ConflictError("真实用户消息不属于本任务或当前代次。")
    return _user_message(event)


def read_delegated_user_message(session, task):
    """Verify a preserved request against its original event, without creating new input."""
    try:
        original = UserMessage.model_validate(task.payload.get("delegated_request"), strict=True)
    except ValidationError as error:
        raise ConflictError("接续任务没有完整的原始用户请求身份。") from error
    source = session.get(TaskRow, original.task_id)
    event = session.get(EventRow, original.event_id)
    if (
        source is None
        or source.research_id != task.research_id
        or source.payload.get("withdrawn")
        or (source.payload.get("work_resolution") or {}).get("disposition") in {
            "stopped", "superseded",
        }
        or original.generation > source.generation
        or event is None
        or event.task_id != source.id
        or event.generation != original.generation
        or event.payload.get("kind") != "message"
    ):
        raise ConflictError("原始用户请求不属于本研究的真实任务输入。")
    message = _user_message(event)
    if message != original:
        raise ConflictError("接续请求与原始用户消息不一致。")
    return message


def bound_user_message(session, task):
    """Read the task's actual input, or the original input preserved at continuation."""
    if task.payload.get("user_message_event_id") is not None:
        return read_user_message(session, task)
    if task.payload.get("delegated_request") is not None:
        return read_delegated_user_message(session, task)
    return None


def request_event_id():
    """SQL projection of the bound input for bulk readers, never execution authority."""
    return func.coalesce(
        TaskRow.payload["user_message_event_id"].as_integer(),
        TaskRow.payload["delegated_request"]["event_id"].as_integer(),
    )


def _user_message(event):
    data = event.payload.get("data", {})
    if data.get("source") not in USER_INPUT_SOURCES or data.get("role") != "user":
        raise ConflictError("宿主接续文字不能作为真实用户请求。")
    try:
        message = UserMessage.model_validate(
            {
                "event_id": event.id,
                "task_id": event.task_id,
                "generation": event.generation,
                **{key: data.get(key) for key in UserMessage.model_fields if key in data},
            },
            strict=True,
        )
    except ValidationError as error:
        raise ConflictError("真实用户消息记录不完整。") from error
    if not message.text.strip():
        raise ConflictError("空接续不能成为新的开始请求。")
    return message


def _research_user_events(research_id):
    return (
        select(EventRow.id)
        .join(TaskRow, EventRow.task_id == TaskRow.id)
        .where(
            TaskRow.research_id == research_id,
            EventRow.payload["kind"].as_string() == "message",
            EventRow.payload["data"]["source"].as_string().in_(USER_INPUT_SOURCES),
            EventRow.payload["data"]["role"].as_string() == "user",
        )
    )


def latest_research_user_event(session, research_id):
    """Creation cursor for live child input; do not deserialize message snapshots."""
    return (
        session.scalar(_research_user_events(research_id).order_by(EventRow.id.desc()).limit(1))
        or 0
    )


def _input_projection():
    """Words and selectors for display and routing, without frozen reference values."""
    references = func.json_each(EventRow.payload, "$.data.references").table_valued("value")
    selectors = (
        select(func.json_group_array(
            func.json_extract(references.c.value, "$.request"), type_=JSON
        ))
        .select_from(references)
        .correlate(EventRow)
        .scalar_subquery()
    )
    return select(
        EventRow.id.label("event_id"),
        EventRow.task_id,
        EventRow.generation,
        EventRow.payload["data"]["text"].as_string().label("text"),
        selectors.label("references"),
    )


def latest_editable_input(session, research_id):
    # Only the very last user event can be editable. Filtering first would
    # expose a previous question when the latest one cannot be replaced.
    latest = _research_user_events(research_id).order_by(EventRow.id.desc()).limit(1)
    return session.execute(_input_projection().where(
        EventRow.id == latest.scalar_subquery(),
        EventRow.payload["replacement_tracking"].as_boolean().is_(True),
    )).one_or_none()


def research_user_inputs_since(session, research_id, cursor):
    """Project actual new words and request selectors, leaving frozen values in SQLite."""
    rows = session.execute(
        _input_projection()
        .where(EventRow.id.in_(_research_user_events(research_id)), EventRow.id > cursor)
        .order_by(EventRow.id)
    )
    inputs = []
    for identity, task_id, generation, text, references in rows:
        if (
            not isinstance(text, str)
            or not text.strip()
            or any(not isinstance(request, dict) for request in references)
        ):
            raise ConflictError("真实用户输入缺少原话或对象指向。")
        inputs.append(
            {
                "event_id": identity,
                "task_id": task_id,
                "generation": generation,
                "text": text,
                "references": references,
            }
        )
    return inputs


def preserve_user_request(session, task):
    """Carry the latest real input across a handoff, never the host's message."""
    current = task.payload.get("user_message_event_id")
    if current and current != (task.payload.get("delegated_request") or {}).get("event_id"):
        task.payload = {
            **task.payload,
            "delegated_request": read_user_message(session, task).model_dump(mode="json"),
        }
