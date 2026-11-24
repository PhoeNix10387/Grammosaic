"""Real task input boundaries and raw provenance; no intent recognition or execution."""

# ruff: noqa: F401,F811
import pytest

from grammosaic.app.research.user_messages import read_user_message
from grammosaic.app.storage import EventRow, ResearchRecord, TaskRow
from grammosaic.assistant.tasks.store import StartTask, TaskCommand
from grammosaic.errors import ConflictError
from tests.fixtures.modeling.additive_saved import saved
from tests.fixtures.relationships import owned
from tests.fixtures.workspace import clients, op


@pytest.fixture
def messages(owned, monkeypatch):
    o = owned
    o.runtime = o.a.app.state.assistant
    monkeypatch.setattr(o.runtime, "submit", lambda *args: None)
    with o.service.database.session() as session:
        research = session.get(ResearchRecord, o.research["id"])
        research.view = {
            **research.view,
            "center": "analysis",
            "analysis_contract": o.plan["specification"]["version"],
            "analysis_plan": o.plan["id"],
            "analysis_revision": o.plan["revision"],
        }
        session.commit()
    yield o
    o.runtime.close()


def start(o, text):
    research = o.runtime.store.service.get(o.owner, o.research["id"])
    request = StartTask(
        **op(
            question=text,
            expected_version=research["version"],
        )
    )
    row = o.runtime.store.command(o.owner, o.research["id"], "start", request)
    return row, request


def read(o, identity, **kwargs):
    with o.service.database.session() as session:
        task = o.runtime.store.owned(session, o.owner, o.research["id"], identity)
        return read_user_message(session, task, **kwargs)


def test_actual_initial_and_reply_text_bind_the_original_task_target(messages):
    o = messages
    text = "  Read this scheme only.\nDo not start yet.  "
    row, request = start(o, text)
    initial = read(o, row["id"])
    assert initial.text == text and initial.operation_id == request.operation_id
    assert initial.references == []
    assert row["input"]["view"]["analysis_plan"] is None
    assert initial.evidence == row["input"]["evidence"]
    # Later browsing must not retarget an actual reply to an old frozen task.
    with o.service.database.session() as session:
        research = session.get(ResearchRecord, o.research["id"])
        research.view = {**research.view, "analysis_plan": None, "analysis_revision": None}
        session.commit()
    assert o.runtime.store.write(
        row["id"], row["generation"], "result", {}, status="waiting_for_input"
    )
    current = o.runtime.store.get(o.owner, o.research["id"], row["id"])
    request = TaskCommand(**op(expected_version=current["version"], reply="  Start this scheme.\n"))
    reply = o.runtime.store.command(o.owner, o.research["id"], "reply", request, row["id"])
    message = read(o, row["id"])
    assert message.text == request.reply and message.operation_id == request.operation_id
    assert message.generation == reply["generation"] > initial.generation
    assert message.references == initial.references
    with pytest.raises(ConflictError, match="真实用户消息"):
        read(o, row["id"], event_id=initial.event_id)
    assert not o.service.executor.calls


def test_blank_continue_cannot_reuse_the_previous_start_request(messages):
    o = messages
    row, _ = start(o, "Start the current scheme")
    original = read(o, row["id"])
    assert o.runtime.store.write(
        row["id"],
        row["generation"],
        "error",
        {"message": "Synthetic interruption"},
        status="failed",
    )
    current = o.runtime.store.get(o.owner, o.research["id"], row["id"])
    continued = o.runtime.store.command(
        o.owner,
        o.research["id"],
        "continue",
        TaskCommand(**op(expected_version=current["version"])),
        row["id"],
    )
    assert continued["generation"] > original.generation
    with pytest.raises(ConflictError, match="真实用户消息"):
        read(o, row["id"])
    assert not o.service.executor.calls


def test_user_role_alone_and_legacy_tasks_do_not_supply_a_real_message(messages):
    o = messages
    row, _ = start(o, "Read the original result")
    with o.service.database.session() as session:
        task = session.get(TaskRow, row["id"])
        event = EventRow(
            task_id=task.id,
            generation=task.generation,
            payload={"kind": "message", "data": {"role": "user", "text": "Host status text"}},
        )
        session.add(event)
        session.flush()
        task.payload = {**task.payload, "user_message_event_id": event.id}
        with pytest.raises(ConflictError, match="宿主接续文字"):
            read_user_message(session, task)
        task.payload = {
            key: value for key, value in task.payload.items() if key != "user_message_event_id"
        }
        with pytest.raises(ConflictError, match="真实用户消息"):
            read_user_message(session, task)
