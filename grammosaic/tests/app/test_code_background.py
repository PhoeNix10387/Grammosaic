"""Queued and longer execution use saved authorization and synthetic scripts only."""
# ruff: noqa: F401,F811

from uuid import uuid4

import pytest
from sqlalchemy import select

from grammosaic.research import code
from grammosaic.storage.workspace import CodeExitRow, CodeRunRow, EventRow, TaskRow
from tests.fixtures.workspace import ManualExecutor, clients, create


@pytest.fixture
def background(clients):
    client, _, _ = clients
    research = create(client)
    service = client.app.state.research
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


def test_worker_admission_failure_reconciles_without_starting_program(
    background, monkeypatch, caplog
):
    from threading import Event

    from grammosaic.research.completion_retry import CompletionRetry

    service, owner, study, context, executor = background
    job = code.execute(service, owner, study, command(), context)
    delivered = Event()
    service.code_completed = lambda *_: delivered.set()
    service.completion_retry = CompletionRetry(delay=0.01)

    def unavailable(*args, **kwargs):
        raise OSError("private path")

    monkeypatch.setattr(code, "writing", unavailable)
    monkeypatch.setattr(code, "_invoke", lambda *_: pytest.fail("unexpected calculation"))
    try:
        with pytest.raises(OSError):
            executor.run()
        assert job.id in caplog.text and "OSError" in caplog.text
        assert "private" not in caplog.text
        assert delivered.wait(5)
        result = code.read_run(service, owner, study, job.id)
        assert result.status == "failed" and not result.started_at and not result.artifacts
        assert "private" not in result.error
    finally:
        service.completion_retry.close()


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
    assert (code._root(service, research, receipt.id) / "script").read_text() == request.code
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
        assert all(event.payload["data"]["title"] == receipt.title for event in events)


def test_snapshot_keeps_only_sealed_products_before_publication(
    background, monkeypatch, tmp_path, recovery_root,
):
    from grammosaic.app.http import create_app
    from scripts.ops.restore_workspace import restore_runtime

    service, owner, study, context, executor = background
    job = code.execute(service, owner, study, command(), context)

    def crash(*args, **kwargs):
        raise RuntimeError("after exit")

    with monkeypatch.context() as patch:
        patch.setattr(code, "_publish", crash)
        with pytest.raises(RuntimeError, match="after exit"):
            executor.run()
    folder = code._root(service, study, job.id) / "work/outputs"
    (folder / "scratch").write_text("never registered")
    (folder / "external").symlink_to(tmp_path)
    target = recovery_root / "restore"
    restore_runtime(tmp_path, target, current=tmp_path)
    assert [p.name for p in (target / folder.relative_to(tmp_path)).iterdir()] == ["data.csv"]
    app = create_app(service.config.model_copy(update={"runtime_root": target}))
    restored = app.state.research
    try:
        monkeypatch.setattr(code, "_invoke", lambda *_: pytest.fail("must not run saved script"))
        code.recover(restored)
        run = code.read_run(restored, owner, study, job.id)
        assert run.status == "succeeded"
        assert [item.name for item in run.artifacts] == ["data.csv"]
    finally:
        app.state.database.dispose()


@pytest.mark.parametrize("pending", [True, False])
def test_restore_keeps_failed_files_separate_before_and_after_registration(
    background, monkeypatch, tmp_path, recovery_root, pending
):
    from grammosaic.app.http import create_app
    from grammosaic.errors import NotFoundError
    from scripts.ops.restore_workspace import restore_runtime

    service, owner, study, context, executor = background
    cmd = command()
    cmd = cmd.model_copy(update={"code": cmd.code + "\nraise ValueError('failed')"})
    run = code.execute(service, owner, study, cmd, context)
    if pending:
        with monkeypatch.context() as patch:
            def crash(*args, **kwargs):
                raise RuntimeError("registration interrupted")

            patch.setattr(code, "_publish", crash)
            with pytest.raises(RuntimeError, match="registration interrupted"):
                executor.run()
    else:
        executor.run()
    folder = code._root(service, study, run.id) / "work/outputs"
    (folder / "extra").write_text("outside receipt")
    target = recovery_root / "failed-restore"
    restore_runtime(tmp_path, target, current=tmp_path)
    assert [p.name for p in (target / folder.relative_to(tmp_path)).iterdir()] == ["data.csv"]
    app = create_app(service.config.model_copy(update={"runtime_root": target}))
    restored = app.state.research
    try:
        monkeypatch.setattr(code, "_invoke", lambda *_: pytest.fail("unexpected execution"))
        code.recover(restored)
        entry = code.read_run(restored, owner, study, run.id)
        assert entry.status == "failed" and not entry.artifacts
        assert [item.name for item in entry.recovery_files] == ["data.csv"]
        assert code.recovery_input(restored, owner, study, run.id, "data.csv")[0] == b"x,y\na,2\n"
        with pytest.raises(NotFoundError):
            code.read_artifact(restored, owner, study, run.id, "data.csv")
    finally:
        app.state.database.dispose()


def test_registration_mismatch_clears_long_log_and_byte_cursor(background, monkeypatch):
    from types import SimpleNamespace

    from grammosaic.research import code_completion, code_progress

    service, owner, study, context, executor = background
    job = code.execute(service, owner, study, command(), context)
    with monkeypatch.context() as patch:
        def crash(*args, **kwargs):
            raise RuntimeError("registration interrupted")

        patch.setattr(code, "_publish", crash)
        with pytest.raises(RuntimeError, match="registration interrupted"):
            executor.run()
    with service.database.session() as session:
        proof = session.get(CodeExitRow, job.id).payload
    path = code._root(service, study, job.id) / "stdout.txt"
    monkeypatch.setattr("grammosaic.research.code_environment.ARTIFACT_LIMIT_BYTES", 64)
    path.write_bytes(b"wrong execution" * 100)
    code_completion.retry_registration(service, job.id, proof)
    result = code.read_run(service, owner, study, job.id)
    assert result.status == "failed" and "不一致" in result.error
    assert not result.stdout and "log_files" not in result.environment
    selection = SimpleNamespace(field="stdout", offset_bytes=0, start_line=1, line_count=1)
    assert not code_progress.read_text(service, owner, study, job.id, selection)["text"]


@pytest.mark.parametrize("after_exit", ["intact", "changed", "missing", "stop", "unconfirmed"])
def test_exit_recovery_never_repeats_script_or_promotes_unconfirmed_output(
    background, monkeypatch, after_exit
):
    service, owner, research, context, executor = background
    service.code_completed = lambda *_: pytest.fail("Recovery must not schedule a live callback")
    job = code.execute(service, owner, research, command(), context)
    path = code._root(service, research, job.id) / "work/outputs/data.csv"

    def crash(*args, **kwargs):
        raise RuntimeError("process lost")

    with monkeypatch.context() as patch:
        patch.setattr(code, "_finish" if after_exit == "unconfirmed" else "_publish", crash)
        with pytest.raises(RuntimeError, match="process lost"):
            executor.run()
    assert path.read_text() == "x,y\na,2\n"
    if after_exit == "unconfirmed":
        # Both the host's sealed record and the independent process receipt
        # must be absent to simulate an unconfirmed exit.
        (code._root(service, research, job.id) / "exit.json").unlink()
    with service.database.session() as session:
        proof = session.get(CodeExitRow, job.id)
        assert (proof is None) == (after_exit == "unconfirmed")
        finished_at = proof.payload["at"] if proof else None
    assert code.read_run(service, owner, research, job.id).artifacts == []
    if after_exit == "changed":
        path.write_text("x,y\na,3\n")
    elif after_exit == "missing":
        path.unlink()
    elif after_exit == "stop":
        code.stop(service, owner, research, job.id)
    monkeypatch.setattr(code, "_invoke", lambda *_: pytest.fail("Repeated calculation"))
    code.recover(service, shutting_down=True)
    code.recover(service)
    code.recover(service)
    assert not executor.jobs
    result = code.read_run(service, owner, research, job.id)
    with service.database.session() as session:
        assert session.get(CodeExitRow, job.id) is None
        statuses = [row.payload["data"]["status"] for row in session.scalars(
            select(EventRow).where(EventRow.task_id == context["task_id"]).order_by(EventRow.id)
        )]
    if after_exit == "intact":
        assert result.status == "succeeded" and result.exit_code == 0
        assert result.finished_at == finished_at and finished_at
        original, _ = code.read_artifact(service, owner, research, job.id, "data.csv")
        assert original.read_text() == "x,y\na,2\n"
    else:
        assert result.status == "stopped" and not result.artifacts
        if after_exit in {"changed", "missing"}:
            assert "无法核对" in result.error
    assert statuses == ["queued", "running", result.status]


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
    assert not (code._root(service, research, receipt.id) / "stdout.txt").exists()


def test_stop_after_exit_keeps_only_timing_without_publishing_a_product(background, monkeypatch):
    service, owner, research, context, executor = background
    service.code_completed = lambda *_: pytest.fail("Stopped work cannot notify")
    receipt = code.execute(service, owner, research, command(), context)
    publish = code._publish
    stops = []

    def interrupt(*args, **kwargs):
        stops.append(code.stop(service, owner, research, receipt.id))
        return publish(*args, **kwargs)

    monkeypatch.setattr(code, "_publish", interrupt)
    final = executor.run()
    stopped, = stops
    assert final.status == "stopped" and final.finished_at == stopped.finished_at
    assert final.timing.processes == 1 and final.timing.process_ms > 0
    assert not final.timing.registered_at and not final.artifacts
    assert not final.stdout and not final.stderr
    code.recover(service)
    saved = code.read_run(service, owner, research, receipt.id)
    assert saved.timing == final.timing and saved.status == "stopped" and not saved.artifacts
    with service.database.session() as session:
        statuses = [row.payload["data"]["status"] for row in session.scalars(
            select(EventRow).where(EventRow.task_id == context["task_id"]).order_by(EventRow.id)
        )]
        assert statuses == ["queued", "running", "stopped"]


def test_wall_and_cpu_limits_are_consistent(background):
    service, *_ = background
    request = command().model_copy(update={"timeout_seconds": 3600})
    args, _ = code._sandbox(service.config.runtime_root, request.language, request.timeout_seconds)
    assert "--cpu=3600" in args
    default = code.CodeCommand(operation_id="sync", title="sync", language="python", code="pass")
    assert default.timeout_seconds is None
    args, _ = code._sandbox(service.config.runtime_root, default.language)
    assert not any(arg.startswith("--cpu=") for arg in args)


def test_direct_task_bound_code_reports_only_actual_execution_events(background):
    service, owner, research, context, _ = background
    request = command().model_copy(update={"background": False, "timeout_seconds": 10})
    run = code.execute(service, owner, research, request, context)
    assert run.status == "succeeded"
    with service.database.session() as session:
        events = list(session.scalars(
            select(EventRow).where(EventRow.task_id == context["task_id"]).order_by(EventRow.id)
        ))
    assert run.created_at <= run.queued_at <= run.started_at <= run.finished_at
    assert [event.payload["kind"] for event in events] == ["code_work"] * 3
    assert [event.payload["data"] for event in events] == [
        {"run_id": run.id, "status": "queued", "background": False, "title": run.title},
        {"run_id": run.id, "status": "running", "background": False, "title": run.title},
        {"run_id": run.id, "status": "succeeded", "background": False, "title": run.title},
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
    from grammosaic.platform.time import utc_now_iso
    from grammosaic.research.delegations import ResearchDelegation, control
    from grammosaic.research.objects import Operation
    from grammosaic.storage.workspace import ResearchRecord

    service, owner, research, context, executor = background
    with service.database.session() as session:
        value = ResearchDelegation(
            id=uuid4().hex,
            request="Original synthetic computation",
            origin="user_action",
            status="active",
            task_id=context["task_id"],
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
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
    assert not (code._root(service, research, receipt.id) / "stdout.txt").exists()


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
    from grammosaic.platform.time import utc_now_iso
    from grammosaic.research.delegations import ResearchDelegation
    from grammosaic.storage.workspace import ResearchRecord

    service, owner, research, context, executor = background
    with service.database.session() as session:
        value = ResearchDelegation(
            id=uuid4().hex,
            request="Original synthetic computation",
            origin="user_action",
            status="active",
            task_id=context["task_id"],
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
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


@pytest.mark.parametrize("boundary", ["seal", "publish", "modified", "callback", "withdrawn"])
def test_running_workbench_recovers_failed_boundary_without_reexecution(
    background, monkeypatch, boundary
):
    from threading import Event

    from grammosaic.research import code_completion
    from grammosaic.research.completion_retry import CompletionRetry

    service, owner, study, context, executor = background
    delivered = []
    invoked = []
    gate, done = Event(), Event()
    service.completion_retry = CompletionRetry(delay=0.05)
    job = code.execute(service, owner, study, command(), context)
    invoke = code._invoke

    def call(*args):
        invoked.append(1)
        return invoke(*args)

    def notify(*args):
        delivered.append(args[2])
        done.set()

    def failure(*args, **kwargs):
        raise RuntimeError("transient storage failure")

    monkeypatch.setattr(code, "_invoke", call)
    service.code_completed = notify
    retry = code_completion.retry_registration

    def held(*args):
        assert gate.wait(5)
        return retry(*args)

    monkeypatch.setattr(code_completion, "retry_registration", held)
    try:
        with monkeypatch.context() as first:
            if boundary == "seal":
                first.setattr(code_completion, "seal", failure)
            elif boundary == "callback":
                first.setattr(service, "code_completed", failure)
            else:
                first.setattr(code, "_publish", failure)
            executor.run()
        if boundary == "modified":
            path = code._root(service, study, job.id) / "work/outputs/data.csv"
            path.write_text("changed")
        elif boundary == "withdrawn":
            code.stop(service, owner, study, job.id)
        gate.set()
        if boundary == "withdrawn":
            assert not done.wait(0.25)
        else:
            assert done.wait(8)
    finally:
        gate.set()
        service.completion_retry.close()
    assert invoked == [1]
    final = code.read_run(service, owner, study, job.id)
    assert delivered == ([] if boundary == "withdrawn" else [job.id])
    assert final.status == {"withdrawn": "stopped", "modified": "failed"}.get(boundary, "succeeded")
    if final.status == "succeeded":
        assert final.artifacts and final.timing.registered_at
        assert (final.timing.cpu_ms is not None) == bool(final.timing.measured_processes)
    else:
        assert not final.artifacts
    with service.database.session() as session:
        assert session.get(CodeExitRow, job.id) is None
