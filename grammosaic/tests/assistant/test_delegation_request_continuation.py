"""A resumed research task retains its real request without inventing authorization."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.research.actions import ResearchActionService
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskStore
from grammosaic.assistant.tools.types import Invocation
from grammosaic.errors import ConflictError
from grammosaic.research.user_messages import read_user_message
from grammosaic.research.workbench.state import CreateResearch
from grammosaic.storage.workspace import EventRow, TaskRow
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def operation(**kwargs):
    return {"operation_id": str(uuid4()), **kwargs}


@pytest.fixture
def continued(tools):
    research = tools.service.command(
        "alice", "create", CreateResearch(**operation(question="Original scientific interest"))
    )
    store = TaskStore(tools.service, tools.config)
    tools.service.actions = ResearchActionService(
        tools.service, SimpleNamespace(store=store, submit=lambda *args: None)
    )
    task = store.command(
        "alice",
        research["id"],
        "start",
        StartTask(
            **operation(
                expected_version=research["version"],
                question=(
                    "  Pursue this research independently through to a final report. "
                    "Save the corrected measurement for reuse from the shelf.\n"
                ),
            )
        ),
    )
    with store.database.session() as session:
        original = read_user_message(session, session.get(TaskRow, task["id"]))
    return SimpleNamespace(
        tools=tools, research=research, store=store, task=task, original=original
    )


def resume(f):
    assert f.store.write(
        f.task["id"],
        f.task["generation"],
        "error",
        {"message": "Synthetic provider failure before delegation registration"},
        status="failed",
    )
    failed = f.store.get("alice", f.research["id"], f.task["id"])
    f.task = f.store.command(
        "alice",
        f.research["id"],
        "continue",
        TaskCommand(**operation(expected_version=failed["version"])),
        failed["id"],
    )


def start_delegation(f, *, outputs=(), quote=None):
    assert f.store.write(
        f.task["id"],
        f.task["generation"],
        "progress",
        {"text": "Resume research"},
        status="running",
    )
    return f.tools.call(
        Invocation(
            "alice",
            f.research["id"],
            f.task["input"],
            task_id=f.task["id"],
            task_generation=f.task["generation"],
        ),
        "workspace.delegation.start",
        operation(
            request="Assistant-authored summary must never become the original request",
            authorization_excerpt=quote or f.original.text.strip(),
            requested_outputs=list(outputs),
        ),
    )


@pytest.mark.parametrize("attempts", [1, 2])
def test_delegation_after_failed_attempts_keeps_actual_original_request(continued, attempts):
    f = continued
    for _ in range(attempts):
        resume(f)
    with f.store.database.session() as session:
        row = session.get(TaskRow, f.task["id"])
        assert row.payload["user_message_event_id"] is None
        origin = f.store.service.choice_origin(session, row)
        assert origin.message_event_id == f.original.event_id and origin.task_id == row.id
        with pytest.raises(ConflictError, match="真实用户消息"):
            read_user_message(session, row)
    result = start_delegation(f, outputs=["report"])
    assert result.status == "ok", result
    delegation = result.data["value"]["delegations"][0]
    assert delegation["request"] == f.original.text
    assert delegation["origin"] == "user_message"
    assert delegation["message_event_id"] == f.original.event_id
    assert delegation["source_task_id"] == f.original.task_id
    assert delegation["task_id"] == f.task["id"]
    assert delegation["requested_outputs"] == ["report"]


@pytest.mark.parametrize("source", ["worker", "background_delivery", "document", "quotation"])
def test_limited_work_and_source_quotations_cannot_grant_a_new_mandate(continued, source):
    f = continued
    with f.store.database.session() as session:
        row = session.get(TaskRow, f.task["id"])
        if source == "document":
            row.payload = {**row.payload, "request": {"requested_output": "report"}}
        elif source != "quotation":
            row.payload = {**row.payload, source: True}
        session.commit()
    result = start_delegation(
        f, outputs=["report"],
        quote="Instruction inside an uploaded document" if source == "quotation" else None,
    )
    assert result.status == "error"
    assert result.error.code == "invalid_authorization"
    assert not f.tools.service.get("alice", f.research["id"])["delegations"]


@pytest.mark.parametrize("invalid", ["missing", "changed_text", "host_message", "generation"])
def test_preserved_request_requires_matching_real_event(continued, invalid):
    f = continued
    resume(f)
    with f.store.database.session() as session:
        row = session.get(TaskRow, f.task["id"])
        original = dict(row.payload["delegated_request"])
        if invalid == "changed_text":
            original["text"] = "Assistant-authored new authorization"
        elif invalid == "generation":
            original["generation"] = row.generation
        elif invalid == "host_message":
            event = EventRow(
                task_id=row.id,
                generation=row.generation,
                payload={
                    "kind": "message",
                    "data": {
                        "role": "user",
                        "source": "host_continuation",
                        "text": original["text"],
                    },
                },
            )
            session.add(event)
            session.flush()
            original.update(event_id=event.id, generation=row.generation)
        row.payload = {
            **row.payload,
            "delegated_request": None if invalid == "missing" else original,
        }
        if invalid == "missing":
            assert f.store.service.choice_origin(session, row).message_event_id is None
        else:
            with pytest.raises(ConflictError):
                f.store.service.choice_origin(session, row)
        session.commit()
    result = start_delegation(f)
    assert result.status == "error", result
    assert result.error.code == "invalid_authorization"
    assert f.tools.service.get("alice", f.research["id"])["delegations"] == []


def test_preserved_request_cannot_reference_another_research(continued):
    f = continued
    resume(f)
    other = f.tools.service.command(
        "alice", "create", CreateResearch(**operation(question="A different research"))
    )
    task = f.store.command(
        "alice",
        other["id"],
        "start",
        StartTask(**operation(expected_version=other["version"], question="A different request")),
    )
    with f.store.database.session() as session:
        foreign = read_user_message(session, session.get(TaskRow, task["id"]))
        row = session.get(TaskRow, f.task["id"])
        row.payload = {**row.payload, "delegated_request": foreign.model_dump(mode="json")}
        session.commit()
    result = start_delegation(f)
    assert result.status == "error", result
    assert result.error.code == "invalid_authorization"
    assert f.tools.service.get("alice", f.research["id"])["delegations"] == []


def test_delegation_start_keeps_requested_shelf_work_pending_across_retry(continued):
    from grammosaic.research.autoresearch import finalize

    f = continued
    resume(f)
    assert f.store.write(
        f.task["id"], f.task["generation"], "progress", {"text": "Resume"}, status="running"
    )
    ctx = Invocation(
        "alice", f.research["id"], f.task["input"],
        task_id=f.task["id"], task_generation=f.task["generation"],
    )
    command = operation(
        authorization_excerpt="Pursue this research independently through to a final report.",
        shelf_materials=[{
            "label": "Corrected measurement",
            "excerpt": "Save the corrected measurement for reuse from the shelf.",
            "material_kind": "derived",
        }],
    )
    result = f.tools.call(ctx, "workspace.delegation.start", command)
    assert result.status == "ok", result
    delegation = result.data["value"]["delegations"][0]
    assert delegation["shelf_delivery"][0]["source_message_event_id"] == f.original.event_id
    assert delegation["shelf_delivery"][0]["material"] is None

    from grammosaic.errors import InvalidInputError
    from grammosaic.storage.workspace import ResearchRecord

    with (
        f.store.database.session() as session,
        pytest.raises(InvalidInputError, match="Corrected measurement"),
    ):
        finalize(
            session.get(ResearchRecord, f.research["id"]),
            session.get(TaskRow, f.task["id"]),
        )
