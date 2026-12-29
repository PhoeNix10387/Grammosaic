"""Actual work keeps exact guidance without inventing completion."""

import pytest

from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.choices import SaveRequirement, save_requirement
from grammosaic.research.objects import ChoiceOrigin
from grammosaic.research.operation_basis import OperationBasis, record_operation, resolve_basis
from grammosaic.research.records import read_records
from grammosaic.storage.workspace import EventRow, TaskRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


def test_exact_guidance_snapshot_and_success_link(clients):
    a, _, _ = clients
    research = create(a)
    service = a.app.state.research
    owner = a.get("/api/auth/me").json()["id"]
    with service.database.session() as session:
        record = service.owned(session, owner, research["id"])
        save_requirement(
            record,
            SaveRequirement(operation_id="guidance", text="Original advice"),
            ChoiceOrigin(actor="user"),
        )
        requirement = record.payload["requirements"][0]
        identity = f"requirement:{requirement['id']}:1"
        frozen = resolve_basis(
            session, record, OperationBasis(reason="Adjusted meaning", guidance_ids=[identity])
        )
        save_requirement(
            record,
            SaveRequirement(
                operation_id="operation-edit",
                requirement_id=requirement["id"],
                expected_version=1,
                text="Revised advice",
            ),
            ChoiceOrigin(actor="user"),
        )
        assert frozen["guidance"][0]["content"] == "Original advice"
        assert (
            record_operation(
                session,
                record,
                operation_id="empty",
                operation="edit",
                basis=resolve_basis(session, record, None),
            )
            is None
        )
        item = record_operation(
            session,
            record,
            operation_id="actual",
            operation="edit",
            basis=frozen,
            before={"meaning": "old"},
            after={"meaning": "new"},
        )
        session.commit()
        found = next(entry for entry in read_records(session, record) if entry.id == item.id)
        assert found.operation["basis"]["guidance"][0]["id"] == identity
        assert found.operation["after"] == {"meaning": "new"}
        assert found.status == "active"
        assert found.related_record_ids == [identity]
        assert record.payload["requirements"][0]["status"] == "active"
        assert (
            record_operation(
                session,
                record,
                operation_id="actual",
                operation="edit",
                basis=frozen,
                before={"meaning": "old"},
                after={"meaning": "new"},
            ).id
            == item.id
        )
        with pytest.raises(NotFoundError):
            resolve_basis(
                session, record, OperationBasis(guidance_ids=[identity.rsplit(":", 1)[0]])
            )


def test_assistant_requires_same_research_real_user_message(clients):
    a, _, _ = clients
    research = create(a)
    service = a.app.state.research
    owner = a.get("/api/auth/me").json()["id"]
    foreign = create(a)
    with service.database.session() as session:
        record = service.owned(session, owner, research["id"])
        task = TaskRow(
            id="attribution-task",
            research_id=record.id,
            kind="discussion",
            status="running",
            version=1,
            generation=1,
            payload={},
        )
        session.add(task)
        session.flush()
        event = EventRow(
            task_id=task.id,
            generation=1,
            payload={
                "kind": "message",
                "data": {
                    "role": "user",
                    "source": "user_request",
                    "operation_id": "message",
                    "text": "My actual words",
                    "evidence": None,
                    "references": [],
                },
            },
        )
        session.add(event)
        session.flush()
        task.payload = {"user_message_event_id": event.id}
        recorder_task = TaskRow(
            id="later-recorder",
            research_id=record.id,
            kind="discussion",
            status="running",
            version=1,
            generation=1,
            payload={"references": [{
                "kind": "research_path",
                "request": {"kind": "research_path", "node_id": "unrelated-recorder-attachment"},
            }]},
        )
        session.add(recorder_task)
        session.flush()
        origin = ChoiceOrigin(actor="assistant", task_id=recorder_task.id)
        with pytest.raises(ConflictError):
            save_requirement(
                record,
                SaveRequirement(operation_id="operation-bad", text="Summary", author="user"),
                origin,
                session=session,
            )
        save_requirement(
            record,
            SaveRequirement(
                operation_id="operation-good",
                text="Organized guidance",
                author="user",
                source_message_event_id=event.id,
            ),
            origin,
            session=session,
        )
        saved = record.payload["requirements"][0]
        assert saved["origin"]["actor"] == "user"
        assert saved["recorder"]["actor"] == "assistant"
        assert saved["source_message"] == "My actual words"
        assert saved["origin"]["task_id"] == task.id
        assert saved["recorder"]["task_id"] == recorder_task.id
        assert saved["references"] == []
        host_event = EventRow(
            task_id=task.id,
            generation=1,
            payload={
                "kind": "message",
                "data": {"role": "user", "source": "host_continuation", "text": "Host"},
            },
        )
        session.add(host_event)
        session.flush()
        with pytest.raises(ConflictError):
            save_requirement(
                record,
                SaveRequirement(
                    operation_id="host-event-rejected",
                    text="Wrong",
                    author="user",
                    source_message_event_id=host_event.id,
                ),
                origin,
                session=session,
            )
        foreign_task = TaskRow(
            id="foreign-task",
            research_id=foreign["id"],
            kind="discussion",
            status="running",
            version=1,
            generation=1,
            payload={},
        )
        session.add(foreign_task)
        session.flush()
        foreign_event = EventRow(task_id=foreign_task.id, generation=1, payload=event.payload)
        session.add(foreign_event)
        session.flush()
        with pytest.raises(ConflictError):
            save_requirement(
                record,
                SaveRequirement(
                    operation_id="foreign-event-rejected",
                    text="Wrong",
                    author="user",
                    source_message_event_id=foreign_event.id,
                ),
                origin,
                session=session,
            )
        save_requirement(
            record,
            SaveRequirement(operation_id="operation-own", text="Agent suggestion"),
            origin,
            session=session,
        )
        assert record.payload["requirements"][-1]["origin"]["actor"] == "assistant"
        assert record.payload["requirements"][-1]["references"][0]["node_id"] == (
            "unrelated-recorder-attachment"
        )


def test_basis_accepts_synthesized_readable_findings(clients, monkeypatch):
    from grammosaic.research.memory_contracts import MemoryEntry

    a, _, _ = clients
    research = create(a)
    service = a.app.state.research
    owner = a.get("/api/auth/me").json()["id"]
    calls = []

    def synthesized(session, record):
        calls.append(record.id)
        return [
            MemoryEntry(
                id="task-finding:one",
                kind="evidence",
                record_type="finding",
                text="Long body",
                content="Long body",
                summary="Observed issue",
            )
        ]

    monkeypatch.setattr("grammosaic.research.records.read_records", synthesized)
    with service.database.session() as session:
        record = service.owned(session, owner, research["id"])
        basis = resolve_basis(session, record, OperationBasis(record_ids=["task-finding:one"]))
        assert calls == [record.id]
        assert basis["records"][0]["summary"] == "Observed issue"
        assert "content" not in basis["records"][0]
        item = record_operation(
            session,
            record,
            operation_id="synthetic-basis-operation",
            operation="interpretation_updated",
            basis=basis,
        )
        assert item.text == "已修正材料解释"
        assert item.related_record_ids == ["task-finding:one"]
