"""Actual UI operations remain readable without inventing scientific reasons."""

import pytest
from sqlalchemy import select

from grammosaic.app.storage import MemoryRow, TaskRow
from grammosaic.errors import ConflictError
from grammosaic.research.operation_basis import record_operation
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op, seed_trial


def test_basis_free_ui_operation_is_retained_without_scientific_record(clients):
    from grammosaic.research import activities

    client, _, _ = clients
    research = create(client)
    service = client.app.state.relationships.research
    owner = client.get("/api/auth/me").json()["id"]
    with service.database.session() as session:
        record = service.owned(session, owner, research["id"])
        numerical_inputs = {"values": [1, 3, None], "fingerprint": "frozen"}
        record.payload = {**record.payload, "operation_binding_test": numerical_inputs}
        operation = dict(
            operation_id="ui-save",
            operation="material_scope_saved",
            basis={"reason": "", "guidance": [], "records": []},
            origin={"actor": "user"},
            inputs=[{"kind": "material", "id": "original", "rows": [1, 3, None]}],
            outputs=[{"id": "scoped", "rows": [1, 3], "name": "Scoped material"}],
            targets=[{"kind": "material", "id": "scoped"}],
        )
        assert record_operation(session, record, **operation) is None
        assert record_operation(session, record, **operation) is None
        session.commit()
        assert (
            list(session.scalars(select(MemoryRow).where(MemoryRow.research_id == record.id))) == []
        )
        assert record.payload["operation_binding_test"] == numerical_inputs

    history = activities.read(service, owner, research["id"]).model_dump(mode="json")
    sources = [
        item
        for item in history["sources"]
        if item["ref"] == {"kind": "operation", "id": "ui-save:material_scope_saved"}
    ]
    assert len(sources) == 1
    assert sources[0]["primary_activity_id"] is None
    assert sources[0]["task_id"] is None
    assert "rows" not in str(sources[0])


def test_ui_material_save_without_basis_has_exact_history_entry(clients, monkeypatch):
    from grammosaic.research import activities
    from tests.fixtures.measurements import definition, install_definitions

    client, _, _ = clients
    service = client.app.state.relationships.research
    research = create(client)
    root = "/api/researches/" + research["id"]
    owner = client.get("/api/auth/me").json()["id"]
    install_definitions(
        service,
        monkeypatch,
        {"grambank:GB001": definition("grambank:GB001", name="Original", kind="language")},
    )
    material = dict(
        id="draft-ui",
        measurement=dict(id="grambank:GB001", sha256="fixture"),
        name="Original",
        scope=dict(kind="language"),
    )
    response = client.post(root + "/bag", json={"variables": [material["measurement"]]})
    assert response.status_code == 200, response.text
    trial = seed_trial(client, root, variables=[material])
    command = op(expected_trial_version=trial["version"], item_ids=[material["id"]])
    response = client.post(root + "/trial/save-materials", json=command)
    assert response.status_code == 200, response.text
    assert client.post(root + "/trial/save-materials", json=command).status_code == 200
    history = activities.read(service, owner, research["id"]).model_dump(mode="json")
    identity = command["operation_id"] + ":working_materials_saved"
    assert (
        sum(
            item["ref"]["kind"] == "operation" and item["ref"]["id"] == identity
            for item in history["sources"]
        )
        == 1
    )
    with service.database.session() as session:
        assert not list(
            session.scalars(select(MemoryRow).where(MemoryRow.research_id == research["id"]))
        )


def test_scientific_reason_identity_and_conflict_remain_unchanged(clients):
    client, _, _ = clients
    research = create(client)
    service = client.app.state.relationships.research
    owner = client.get("/api/auth/me").json()["id"]
    with service.database.session() as session:
        record = service.owned(session, owner, research["id"])
        operation = dict(
            operation_id="scientific-save",
            operation="analysis_configuration_saved",
            basis={"reason": "Control for family", "guidance": [], "records": []},
            targets=[{"kind": "plan", "id": "plan-one"}],
            origin={"actor": "user"},
            before={"version": 1},
            after={"version": 2},
        )
        item = record_operation(session, record, **operation)
        assert item.id == f"operation:{record.id}:scientific-save:analysis_configuration_saved"
        assert item.record_type == "reason"
        assert item.text == "Control for family"
        assert record_operation(session, record, **operation).id == item.id
        with pytest.raises(ConflictError):
            record_operation(session, record, **{**operation, "after": {"version": 3}})
        session.commit()
        rows = list(session.scalars(select(MemoryRow).where(MemoryRow.research_id == record.id)))
        assert len(rows) == 1
        assert rows[0].payload["operation"]["after"] == {"version": 2}


@pytest.mark.parametrize("source", ["one_target", "ambiguous_targets", "source_task"])
def test_operation_uses_explicit_source_associations(clients, source):
    from grammosaic.research import activities

    client, _, _ = clients
    research = create(client)
    service = client.app.state.relationships.research
    owner = client.get("/api/auth/me").json()["id"]
    groups = [
        activities.save(
            service,
            owner,
            research["id"],
            activities.SaveActivity(operation_id=f"save-group-{index}", title=title),
        )
        for index, title in enumerate(["Measurement interpretation", "Alternative scope"])
    ]
    with service.database.session() as session:
        record = service.owned(session, owner, research["id"])
        record.payload = {
            **record.payload,
            "materials": [
                {"id": f"material-{index}", "name": title}
                for index, title in enumerate(["First material", "Second material"])
            ],
        }
        task = TaskRow(
            id="operation-source-task",
            research_id=record.id,
            kind="discussion",
            status="running",
            version=1,
            generation=1,
            payload={},
        )
        session.add(task)
        session.flush()
        activities.bind_task(session, record, task, activity_id=groups[0].id)
        session.commit()
    for index, group in enumerate(groups):
        activities.associate(
            service,
            owner,
            research["id"],
            activities.AssociateSources(
                operation_id=f"associate-material-{index}",
                activity_id=group.id,
                sources=[activities.ActivitySourceRef(kind="material", id=f"material-{index}")],
            ),
        )
    targets = [{"kind": "material", "id": "material-0"}]
    if source in {"ambiguous_targets", "source_task"}:
        targets.append({"kind": "material", "id": "material-1"})
    origin = {"actor": "user"}
    if source == "source_task":
        origin = {"actor": "assistant", "task_id": "operation-source-task"}
    with service.database.session() as session:
        record = service.owned(session, owner, research["id"])
        record_operation(
            session,
            record,
            operation_id="source-linked-save",
            operation="material_scope_saved",
            basis=None,
            origin=origin,
            targets=targets,
        )
        session.commit()
    history = activities.read(service, owner, research["id"])
    operation = next(item for item in history.sources if item.ref.kind == "operation")
    assert operation.primary_activity_id == (
        None if source == "ambiguous_targets" else groups[0].id
    )
    assert operation.task_id == ("operation-source-task" if source == "source_task" else None)
    assert (
        activities.read_source(
            service, owner, research["id"], operation.ref.kind, operation.ref.id
        )["origin"]
        == ({**origin, "generation": 1} if source == "source_task" else origin)
    )


@pytest.mark.parametrize("outcome", ["failed", "stopped"])
def test_unsuccessful_operation_never_creates_history(clients, outcome):
    from grammosaic.research import activities

    client, _, _ = clients
    research = create(client)
    service = client.app.state.relationships.research
    owner = client.get("/api/auth/me").json()["id"]
    with service.database.session() as session:
        record = service.owned(session, owner, research["id"])
        with pytest.raises(ValueError):
            record_operation(
                session,
                record,
                operation_id="failed-attempt",
                operation="execute_code",
                basis=None,
                outcome=outcome,
            )
        session.commit()
    history = activities.read(service, owner, research["id"]).model_dump(mode="json")
    assert not any(item["ref"]["kind"] == "operation" for item in history["sources"])
