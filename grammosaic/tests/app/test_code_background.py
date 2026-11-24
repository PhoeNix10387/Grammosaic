"""Queued and longer execution use saved authorization and synthetic scripts only."""
# ruff: noqa: F401,F811

from concurrent.futures import Future
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from grammosaic.app.storage import CodeRunRow, EventRow, TaskRow
from grammosaic.research import code
from tests.fixtures.workspace import clients, create


class ManualExecutor:
    def __init__(self):
        self.jobs = []

    def submit(self, fn, *args):
        future = Future()
        self.jobs.append((future, fn, args))
        return future

    def run(self):
        future, fn, args = self.jobs.pop(0)
        result = fn(*args)
        future.set_result(result)
        return result


@pytest.fixture
def background(clients):
    client, _, _ = clients
    research = create(client)
    service = client.app.state.relationships.research
    owner = client.get("/api/auth/me").json()["id"]
    executor = ManualExecutor()
    service.numerical_executor = executor
    task_id = uuid4().hex
    with service.database.session() as session:
        session.add(
            TaskRow(
                id=task_id,
                research_id=research["id"],
                kind="assistant",
                status="running",
                version=1,
                generation=1,
                payload={},
            )
        )
        session.commit()
    context = {"task_id": task_id, "generation": 1}
    return service, owner, research["id"], context, executor


def command(**kwargs):
    return code.CodeCommand(
        operation_id=uuid4().hex,
        title="Synthetic queued calculation",
        language="python",
        background=True,
        timeout_seconds=300,
        code="from pathlib import Path; Path('outputs/data.csv').write_text('x,y\\na,2\\n')",
        **kwargs,
    )


def test_queued_receipt_freezes_inputs_and_survives_successful_origin(background):
    service, owner, research, context, executor = background
    callbacks = []
    service.code_completed = lambda *args: callbacks.append(
        (args, code.read_run(service, owner, research, args[2]).status)
    )
    request = command(inputs={"frozen": 12})
    receipt = code.execute(service, owner, research, request, context)
    assert receipt.status == "queued"
    assert receipt.inputs == {"frozen": 12}
    assert (code._root(service, receipt.id) / "script").read_text() == request.code
    assert code.execute(service, owner, research, request, context).id == receipt.id
    assert len(executor.jobs) == 1
    with service.database.session() as session:
        row = session.get(TaskRow, context["task_id"])
        row.status = "succeeded"
        session.commit()
    result = executor.run()
    assert result.status == "succeeded", result
    assert len(result.artifacts) == 1
    assert callbacks == [((owner, research, receipt.id, context), "succeeded")]
    with service.database.session() as session:
        assert session.get(CodeRunRow, receipt.id).payload["task_context"] == context
        events = list(session.scalars(
            select(EventRow).where(EventRow.task_id == context["task_id"]).order_by(EventRow.id)
        ))
        assert [event.payload["kind"] for event in events] == ["code_work"] * 3
        assert [event.payload["data"]["status"] for event in events] == [
            "queued", "running", "succeeded",
        ]
        assert all(event.payload["data"]["background"] for event in events)


@pytest.mark.parametrize("action", ["stop_run", "stop_origin", "generation", "recover"])
def test_queued_cancellation_never_starts_or_calls_back(background, action):
    service, owner, research, context, executor = background
    callbacks = []
    service.code_completed = lambda *args: callbacks.append(args)
    receipt = code.execute(service, owner, research, command(), context)
    if action == "stop_run":
        assert code.stop(service, owner, research, receipt.id).finished_at
    elif action == "recover":
        code.recover(service)
    else:
        with service.database.session() as session:
            row = session.get(TaskRow, context["task_id"])
            if action == "stop_origin":
                row.status = "stopped"
            else:
                row.generation += 1
            session.commit()
    result = executor.run()
    assert result.status == "stopped"
    assert callbacks == []
    assert not (code._root(service, receipt.id) / "stdout.txt").exists()


def test_wall_and_cpu_limits_are_consistent(background):
    service, *_ = background
    request = command().model_copy(update={"timeout_seconds": 3600})
    args, _ = code._sandbox(service.config.runtime_root, request.language, request.timeout_seconds)
    assert "--cpu=3600" in args
    with pytest.raises(ValidationError):
        code.CodeCommand(
            operation_id="sync", title="sync", language="python", code="pass", timeout_seconds=121
        )


def test_direct_task_bound_code_reports_only_actual_execution_events(background):
    service, owner, research, context, _ = background
    request = command().model_copy(update={"background": False, "timeout_seconds": 10})
    run = code.execute(service, owner, research, request, context)
    assert run.status == "succeeded"
    with service.database.session() as session:
        events = list(session.scalars(
            select(EventRow).where(EventRow.task_id == context["task_id"]).order_by(EventRow.id)
        ))
    assert [event.payload["kind"] for event in events] == ["code_work", "code_work"]
    assert [event.payload["data"] for event in events] == [
        {"run_id": run.id, "status": "running", "background": False},
        {"run_id": run.id, "status": "succeeded", "background": False},
    ]


def test_background_failure_delivers_saved_terminal_run(background):
    service, owner, research, context, executor = background
    callbacks = []
    service.code_completed = lambda *args: callbacks.append(args)
    request = command().model_copy(update={"code": "raise ValueError('synthetic failure')"})
    receipt = code.execute(service, owner, research, request, context)
    result = executor.run()
    assert result.status == "failed"
    assert "synthetic failure" in result.stderr
    assert result.finished_at
    assert callbacks == [(owner, research, receipt.id, context)]


def test_stopped_mandate_prevents_queued_code_even_after_origin_turn_succeeds(background):
    from grammosaic.app.storage import ResearchRecord
    from grammosaic.research.delegations import ResearchDelegation, control
    from grammosaic.research.objects import Operation
    from grammosaic.research.workspace import now

    service, owner, research, context, executor = background
    with service.database.session() as session:
        value = ResearchDelegation(
            id=uuid4().hex,
            request="Original synthetic computation",
            origin="user_action",
            deliverable="research",
            status="active",
            task_id=context["task_id"],
            created_at=now(),
            updated_at=now(),
        ).model_dump(mode="json")
        source = session.get(TaskRow, context["task_id"])
        source.payload = {**source.payload, "delegation_id": value["id"]}
        record = session.get(ResearchRecord, research)
        record.payload = {**record.payload, "delegations": [value]}
        session.commit()
    receipt = code.execute(service, owner, research, command(), context)
    with service.database.session() as session:
        session.get(TaskRow, context["task_id"]).status = "succeeded"
        session.commit()
    control(service, owner, research, value["id"], Operation(operation_id=uuid4().hex))
    result = executor.run()
    assert result.status == "stopped"
    assert not (code._root(service, receipt.id) / "stdout.txt").exists()


def test_ordinary_turn_pending_work_is_bound_to_its_actual_task_generation(background):
    from grammosaic.research.background_work import pending_for_task

    service, owner, research, context, executor = background
    receipt = code.execute(service, owner, research, command(), context)
    with service.database.session() as session:
        session.add(
            CodeRunRow(
                id="unrelated",
                research_id=research,
                operation_id="unrelated",
                payload={
                    "background": True,
                    "status": "running",
                    "task_context": {"task_id": "other", "generation": 1},
                },
            )
        )
        session.commit()
    assert pending_for_task(service, owner, research, context["task_id"], 1) == [
        {"kind": "code", "id": receipt.id, "generation": 1, "status": "queued"}
    ]


def test_existing_authorized_code_survives_same_mandate_expert_reply(background):
    from grammosaic.app.storage import ResearchRecord
    from grammosaic.research.delegations import ResearchDelegation
    from grammosaic.research.workspace import now

    service, owner, research, context, executor = background
    with service.database.session() as session:
        value = ResearchDelegation(
            id=uuid4().hex,
            request="Original synthetic computation",
            origin="user_action",
            deliverable="research",
            status="active",
            task_id=context["task_id"],
            created_at=now(),
            updated_at=now(),
        ).model_dump(mode="json")
        source = session.get(TaskRow, context["task_id"])
        source.payload = {**source.payload, "delegation_id": value["id"]}
        record = session.get(ResearchRecord, research)
        record.payload = {**record.payload, "delegations": [value]}
        session.commit()
    receipt = code.execute(service, owner, research, command(), context)
    resources = service.actions.tasks.resources()
    with service.database.session() as session:
        record = session.get(ResearchRecord, research)
        source = session.get(TaskRow, context["task_id"])
        child = service.actions._continue(
            session,
            record,
            source,
            owner,
            "Interpret the original output carefully",
            resources=resources,
            delegation=value,
            user_reply=True,
        )
        assert source.status == "stopped" and source.generation == context["generation"] + 1
        session.commit()
    result = executor.run()
    assert result.id == receipt.id and result.status == "succeeded"
    assert [item.name for item in result.artifacts] == ["data.csv"]
    with service.database.session() as session:
        row = session.get(CodeRunRow, result.id)
        assert row.payload["background_notice"]["pending"] is True
        assert row.payload["task_context"]["task_id"] == context["task_id"]
        assert session.get(ResearchRecord, research).payload["delegations"][0]["task_id"] == child
