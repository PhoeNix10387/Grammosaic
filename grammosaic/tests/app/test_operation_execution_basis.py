"""Synthetic execution facts retain reasons only when work actually succeeds."""
# ruff: noqa: F401,F811

import pytest
from sqlalchemy import select

from grammosaic.app.storage import CodeRunRow, MemoryRow, ResearchRecord, TaskRow
from grammosaic.research import code
from tests.fixtures.workspace import clients, create  # noqa: F401


@pytest.mark.parametrize("status", ["running", "failed", "succeeded"])
@pytest.mark.parametrize("with_basis", [False, True])
@pytest.mark.parametrize("actor", ["user", "assistant"])
def test_code_basis_frozen_before_execution_and_only_success_linked(
    clients, monkeypatch, status, with_basis, actor
):
    client, _, _ = clients
    service = client.app.state.research
    research_id = create(client)["id"]
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research_id).owner_id
    context = None
    if actor == "assistant":
        with service.database.session() as session:
            task = TaskRow(
                    id="execution-task",
                    research_id=research_id,
                    kind="assistant",
                    status="running",
                    version=1,
                    generation=1,
                    payload={},
                )
            from grammosaic.app.research.user_messages import record_user_message
            session.add(task)
            message = record_user_message(session, session.get(ResearchRecord,research_id),task,operation_id="question",text="Inspect the actual synthetic sample.")
            session.commit()
        context = {"task_id": "execution-task", "generation": 1}
    captured = []
    monkeypatch.setattr("grammosaic.research.code_views.attach_views", lambda *args: None)

    def work(service, owner, research_id, run, args, context, executable):
        assert executable and run.environment["invocation_sha256"]
        assert run.resolved_operation_basis["reason"] == (
            command.operation_basis.reason if with_basis else ""
        )
        captured.append(run)
        if status == "running":
            return run
        run.status = status
        return code._finish(service, owner, research_id, run, context)

    monkeypatch.setattr(code, "_work", work)
    command = code.CodeCommand(
        operation_id="synthetic-basis",
        title="Synthetic",
        language="python",
        code="pass",
        inputs={"values": [1, 2]},
        source_refs=[{"kind": "synthetic", "id": "sample"}],
        operation_basis={"reason": "Inspect the actual synthetic sample"} if with_basis else None,
    )
    run = code.execute(service, owner, research_id, command, task_context=context)
    assert run.resolved_operation_basis["reason"] == (
        command.operation_basis.reason if with_basis else ""
    )
    with service.database.session() as session:
        facts = list(session.scalars(select(MemoryRow).where(MemoryRow.research_id == research_id)))
        assert len(facts) == (1 if status == "succeeded" and with_basis else 0)
        if facts:
            assert facts[0].payload["origin"] == {
                "actor": actor,
                "task_id": "execution-task" if actor == "assistant" else None,
                "message_event_id": message.event_id if actor == "assistant" else None,
            }
            operation = facts[0].payload["operation"]
            assert operation["inputs"][0]["run_id"] == run.id
            assert operation["inputs"][0]["fields"] == ["inputs", "source_refs", "resolved_files"]
            saved_run = session.get(CodeRunRow, run.id).payload
            assert saved_run["inputs"] == command.inputs
            assert saved_run["source_refs"] == command.source_refs
            assert operation["outputs"][0]["run_id"] == run.id
            assert operation["outputs"][0]["status"] == "succeeded"
        assert (
            session.get(CodeRunRow, run.id).payload["resolved_operation_basis"]
            == run.resolved_operation_basis
        )
    # Retry returns the original run without computing or duplicating a success fact.
    assert code.execute(service, owner, research_id, command).id == run.id
    assert len(captured) == 1


def test_native_transform_records_exact_adoption_once(clients, monkeypatch):
    from types import SimpleNamespace

    from tests.fixtures.measurements import install_definitions
    from tests.fixtures.transforms import product, source_definition
    from tests.fixtures.workspace import op

    client, _, _ = clients
    service = client.app.state.research
    monkeypatch.setattr(service.evidence, "measurements", lambda _: None)
    monkeypatch.setattr(service, "exploration_assets", lambda: SimpleNamespace())
    research_id = create(client)["id"]
    root = "/api/researches/" + research_id
    install_definitions(
        service, monkeypatch, {"dplace:X": source_definition("dplace:X", "X", "society")}
    )
    monkeypatch.setattr(service.evidence, "card", lambda _: {"parameter": {"Name": "X"}})
    adopted = client.post(
        root + "/bag", json={"variables": [{"id": "dplace:X", "sha256": "fixture"}]}
    )
    assert adopted.status_code == 200, adopted.text
    material = adopted.json()["materials"][0]

    def process(_, __, command, **kwargs):
        return product(
            command.output_variable_id,
            research_id=research_id,
            inputs=list(kwargs["measurement_definitions"].values()),
        ).model_copy(update={"command": command})

    monkeypatch.setattr("grammosaic.data.exploration.transforms.execute_transform", process)
    command = op(
        input_variable_ids=[material["id"]],
        method={"kind": "numeric", "function": "ln"},
        operation_basis={"reason": "Inspect skew in synthetic values"},
    )
    response = client.post(root + "/materials/transform", json=command)
    assert response.status_code == 200, response.text
    assert client.post(root + "/materials/transform", json=command).json() == response.json()
    with service.database.session() as session:
        facts = list(session.scalars(select(MemoryRow).where(MemoryRow.research_id == research_id)))
        assert len(facts) == 1
        assert facts[0].payload["origin"]["actor"] == "user"
        operation = facts[0].payload["operation"]
        assert operation["inputs"][0]["adoption"] == material["adoption"]
        assert operation["outputs"][0]["id"] == response.json()["material"]["id"]
