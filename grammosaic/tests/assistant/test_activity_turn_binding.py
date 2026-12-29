"""Turn activity provenance follows actual sources across messages and continuations."""

from uuid import uuid4

from grammosaic.assistant.tasks.session import initialize_turn, new_turn
from grammosaic.research import activities
from grammosaic.research.workbench.state import CreateResearch
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_turn_binding_uses_exact_parent_and_message_identity(tools, monkeypatch):
    research = tools.service.command(
        "alice", "create", CreateResearch(operation_id=str(uuid4()), question="Original question")
    )
    task_calls = []
    message_calls = []
    monkeypatch.setattr(
        activities,
        "bind_task",
        lambda session, record, task, **kwargs: task_calls.append((task.id, kwargs)),
    )
    monkeypatch.setattr(
        activities,
        "bind_message",
        lambda session, record, task, event_id: message_calls.append(
            (task.id, task.generation, event_id)
        ),
    )
    with tools.service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        parent = new_turn(session, record, owner="alice", question="Original", resources={})
        initialize_turn(
            session,
            record,
            parent,
            source="user_request",
            message="Original request",
            operation_id=str(uuid4()),
        )
        # A later unrelated discussion cannot replace the actual background source.
        unrelated = new_turn(session, record, owner="alice", question="Other", resources={})
        child = new_turn(
            session,
            record,
            owner="alice",
            question="Background",
            resources={},
            parent_id=parent.id,
            activity_id="explicit-activity",
        )
        initialize_turn(
            session,
            record,
            child,
            source="host_continuation",
            message="Background work",
        )
        first_child_message = child.payload["session_context"]["through_event"] + 1
        child.generation += 1
        initialize_turn(
            session,
            record,
            child,
            source="host_continuation",
            message="Continue",
            continuation_from={"task_id": child.id, "reason": "continue"},
        )
        child_bindings = [kwargs for task_id, kwargs in task_calls if task_id == child.id]
        assert child_bindings == [
            {"activity_id": "explicit-activity", "references": [], "source_task_id": parent.id},
            {"references": [], "source_task_id": None},
            {"references": [], "source_task_id": child.id},
        ]
        assert all(call[1]["source_task_id"] != unrelated.id for call in task_calls)
        assert message_calls == [
            (parent.id, 1, parent.payload["user_message_event_id"]),
            (child.id, 1, first_child_message),
            (child.id, 2, child.payload["session_context"]["through_event"] + 1),
        ]
        assert parent.payload["session_context"]["source"] == "user_request"
        assert child.payload["session_context"]["source"] == "host_continuation"


def test_background_turn_retains_parent_activity_across_unrelated_work(tools):
    research = tools.service.command(
        "alice", "create", CreateResearch(operation_id=str(uuid4()), question="Original question")
    )
    with tools.service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        parent = new_turn(session, record, owner="alice", question="Original", resources={})
        initialize_turn(
            session,
            record,
            parent,
            source="user_request",
            message="Original request",
            operation_id=str(uuid4()),
        )
        parent_id = parent.id
        parent_message = parent.payload["user_message_event_id"]
        session.commit()
    activity = activities.save(
        tools.service,
        "alice",
        research["id"],
        activities.SaveActivity(operation_id=str(uuid4()), title="核对测量"),
    )
    activities.associate(
        tools.service,
        "alice",
        research["id"],
        activities.AssociateSources(
            operation_id=str(uuid4()),
            activity_id=activity.id,
            sources=[activities.ActivitySourceRef(kind="task", id=parent_id)],
        ),
    )
    with tools.service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        unrelated = new_turn(session, record, owner="alice", question="Other", resources={})
        unrelated_id = unrelated.id
        child = new_turn(
            session,
            record,
            owner="alice",
            question="Background",
            resources={},
            parent_id=parent_id,
        )
        initialize_turn(
            session,
            record,
            child,
            source="host_continuation",
            message="Background work",
        )
        child_id = child.id
        first_message = child.payload["session_context"]["through_event"] + 1
        child.generation += 1
        initialize_turn(
            session,
            record,
            child,
            source="host_continuation",
            message="Continue",
            continuation_from={"task_id": child.id, "reason": "continue"},
        )
        resumed_message = child.payload["session_context"]["through_event"] + 1
        session.commit()
    history = activities.read(tools.service, "alice", research["id"])
    sources = {(source.ref.kind, source.ref.id): source for source in history.sources}
    for ref in [
        ("task", parent_id),
        ("message", str(parent_message)),
        ("task", child_id),
        ("message", str(first_message)),
        ("message", str(resumed_message)),
    ]:
        assert sources[ref].activity_ids == [activity.id]
        assert sources[ref].primary_activity_id == activity.id
    assert sources[("task", unrelated_id)].activity_ids == []
    assert sources[("task", unrelated_id)].primary_activity_id is None
    assert len(history.activities) == 1
