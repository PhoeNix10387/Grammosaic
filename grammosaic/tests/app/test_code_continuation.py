"""Synthetic saved execution completion creates ordinary durable child turns only."""
# ruff: noqa: F401,F811

from concurrent.futures import Future
from uuid import uuid4

import pytest

from grammosaic.app.storage import CodeRunRow, ResearchRecord, TaskRow
from grammosaic.assistant.tasks.code_continuation import (
    after_turn,
    completed_run_reads,
    install,
)
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.native_bindings import direct_readers
from grammosaic.research.code import CodeRun, read_run
from grammosaic.research.delegations import ResearchDelegation
from grammosaic.research.workspace import now
from tests.fixtures.assistant.native import current_frame, response
from tests.fixtures.workspace import clients, create


class PendingPool:
    def __init__(self):
        self.jobs = []

    def submit(self, fn, *args):
        future = Future()
        self.jobs.append((future, fn, args))
        return future

    def drain(self):
        while self.jobs:
            future, fn, args = self.jobs.pop(0)
            try:
                future.set_result(fn(*args))
            except Exception as error:
                future.set_exception(error)
                raise


@pytest.fixture
def continuation(clients, monkeypatch, request):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    service = runtime.store.service
    owner = client.get("/api/auth/me").json()["id"]
    pool = PendingPool()
    monkeypatch.setattr(runtime, "pool", pool)
    submitted = []
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args))
    source = runtime.store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=research["version"],
            origin=getattr(request, "param", "user"),
            question="Inspect the existing synthetic table and explain the requested chart.",
        ),
    )
    context = {"task_id": source["id"], "generation": source["generation"]}
    install(runtime)

    runs = []

    def status(value):
        with service.database.session() as session:
            row = session.get(TaskRow, source["id"])
            row.status = value
            if value == "succeeded":
                row.payload = {
                    **row.payload,
                    "result": {
                        "disposition": "wait_background",
                        "delivery": {
                            "status": "partial",
                            "items": [{"id": "pending:" + i, "state": "blocked"} for i in runs],
                        },
                    },
                }
            session.commit()

    def run(value="succeeded"):
        identity = uuid4().hex
        item = CodeRun(
            id=identity,
            research_id=research["id"],
            operation_id=identity,
            title="Synthetic saved calculation",
            language="python",
            code="pass",
            background=True,
            status=value,
            created_at=now(),
            error="large saved failure" * 100 if value == "failed" else None,
        )
        with service.database.session() as session:
            session.add(
                CodeRunRow(
                    id=identity,
                    research_id=research["id"],
                    operation_id=identity,
                    payload={**item.model_dump(mode="json"), "task_context": context},
                )
            )
            session.commit()
        runs.append(identity)
        return identity

    return runtime, service, owner, research, source, context, pool, submitted, status, run


@pytest.mark.parametrize("waiting", [False, True])
def test_only_runs_in_saved_delivery_can_wake_origin(continuation, waiting):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    intermediate, scan = run(), run()
    with service.database.session() as session:
        task = session.get(TaskRow, source["id"])
        task.status = "succeeded"
        task.payload = {**task.payload, "result": {
            "disposition": "wait_background" if waiting else "deliver",
            "delivery": {"status": "partial" if waiting else "complete", "items":
                [{"id": "pending:" + scan, "state": "blocked"}] if waiting else []},
        }}
        session.commit()
    for _ in range(2):
        for identity in (intermediate, scan):
            service.code_completed(owner, research["id"], identity, context)
        after_turn(runtime, owner, research["id"], source["id"], source["generation"])
        pool.drain()
    assert len(submitted) == int(waiting)
    with service.database.session() as session:
        assert not completed_run_reads(session, research["id"], source["id"])
        assert session.get(CodeRunRow, intermediate).payload["continuation_task_id"] == source["id"]
        if waiting:
            reads = completed_run_reads(session, research["id"], submitted[0][-1]["id"])
            assert [r["run_id"] for r in reads] == [scan]


@pytest.mark.parametrize("delegated", [False, True])
def test_multiple_ready_runs_share_one_notice_with_only_outstanding_ids(continuation, delegated):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    if delegated:
        research_scope(continuation)
    discarded, first, second = run(), run(), run("failed")
    status("succeeded")
    with service.database.session() as session:
        task = session.get(TaskRow, source["id"])
        task.payload = {**task.payload, "result": {
            "disposition": "wait_background",
            "delivery": {"status": "partial", "items": [
                {"id": "pending:" + i, "state": "blocked"} for i in (first, second)
            ]},
        }}
        session.commit()
    for identity in (second, discarded, first, second):
        service.code_completed(owner, research["id"], identity, context)
    pool.drain()
    assert len(submitted) == 1
    with service.database.session() as session:
        reads = completed_run_reads(session, research["id"], submitted[0][-1]["id"])
        assert {r["run_id"] for r in reads} == {first, second}
        assert session.get(CodeRunRow, discarded).payload["continuation_task_id"] == source["id"]


@pytest.mark.parametrize("continuation", ["user", "initial_question"], indirect=True)
def test_fast_completion_and_after_turn_deduplicate_and_keep_actual_request(continuation):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    identity = run("failed")
    status("running")
    service.code_completed(owner, research["id"], identity, context)
    pool.drain()
    assert submitted == []
    status("succeeded")
    after_turn(runtime, owner, research["id"], source["id"], source["generation"])
    service.code_completed(owner, research["id"], identity, context)
    pool.drain()
    assert len(submitted) == 1
    child = submitted[0][-1]
    assert child["parent_id"] == source["id"]
    assert child["delegated_request"]["text"] == source["question"]
    assert child["background_delivery"] is False
    assert "user_message_event_id" not in child or child["user_message_event_id"] is None
    assert f"run_id={identity}; status=failed; saved_failure=yes" in child["question"]
    assert "large saved failure" not in child["question"]
    assert read_run(service, owner, research["id"], identity).status == "failed"
    with service.database.session() as session:
        assert session.get(CodeRunRow, identity).payload["continuation_task_id"] == child["id"]
        reads = completed_run_reads(session, research["id"], child["id"])
        assert reads == [{
            "run_id": identity,
            "status": "failed",
            "read": {"tool": "code.read", "arguments": {"run_id": identity}},
        }]
        assert completed_run_reads(session, research["id"], source["id"]) == []
        assert completed_run_reads(session, "another-research", child["id"]) == []

    assert direct_readers(
        {"code.read", "code.artifact", "code.list", "code.execute", "evidence.result"}, reads
    ) == ["code.read"]


@pytest.mark.parametrize("has_running_sibling", [False, True])
def test_run_completed_during_finish_decision_still_wakes_waiting_turn(
    continuation, has_running_sibling
):
    runtime, service, owner, research, source, context, pool, submitted, _, run = continuation
    first = run("running")
    sibling = run("running") if has_running_sibling else None

    def complete(identity):
        with service.database.session() as session:
            row = session.get(CodeRunRow, identity)
            row.payload = {**row.payload, "status": "succeeded"}
            session.commit()
        service.code_completed(owner, research["id"], identity, context)

    class Reply:
        client = None

        async def respond(self, **kwargs):
            active = current_frame(kwargs["input"])["current_work"]["background_status"]
            assert any(item["status"] == "running" and item["id"] == first for item in active)
            complete(first)
            return response({"step": {
                "kind": "finish",
                "disposition": "wait_background",
                "text": "Waiting for the saved calculations.",
            }}), {}

        async def close(self):
            pass

    runtime.client_factory = Reply
    runtime._execute(owner, research["id"], source)
    pool.drain()
    assert len(submitted) == 1
    first_child = submitted[0][-1]
    with service.database.session() as session:
        receipt = session.get(TaskRow, source["id"]).payload["result"]
        assert receipt["disposition"] == "wait_background"
        assert {item["id"] for item in receipt["delivery"]["items"]} == {
            "pending:" + identity for identity in (first, sibling) if identity
        }
        assert [item["run_id"] for item in completed_run_reads(
            session, research["id"], first_child["id"]
        )] == [first]
        child = session.get(TaskRow, first_child["id"])
        child.status = "succeeded"
        child.payload = {**child.payload, "result": {"disposition": "answer"}}
        session.commit()

    complete(first)
    if sibling:
        complete(sibling)
    pool.drain()
    assert len(submitted) == (2 if sibling else 1)
    if sibling:
        with service.database.session() as session:
            assert [item["run_id"] for item in completed_run_reads(
                session, research["id"], submitted[1][-1]["id"]
            )] == [sibling]


@pytest.mark.parametrize("outcome", ["deliver", "wait_background", "answer"])
def test_late_sibling_follows_the_delivery_on_its_own_line(continuation, outcome):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    first, second = run(), run("running")
    status("succeeded")
    service.code_completed(owner, research["id"], first, context)
    pool.drain()
    child = submitted[0][-1]
    waiting = outcome == "wait_background"
    with service.database.session() as session:
        task = session.get(TaskRow, child["id"])
        task.status = "succeeded"
        task.payload = {**task.payload, "result": {
            "disposition": outcome,
            "delivery": {"status": "partial" if waiting else "complete", "items":
                [{"id": "pending:" + second, "state": "blocked"}] if waiting else []},
        }}
        row = session.get(CodeRunRow, second)
        row.payload = {**row.payload, "status": "succeeded"}
        session.commit()
    for _ in range(2):
        service.code_completed(owner, research["id"], second, context)
        after_turn(runtime, owner, research["id"], child["id"], child["generation"])
        pool.drain()
    assert len(submitted) == (1 if outcome == "deliver" else 2)
    if outcome != "deliver":
        assert submitted[1][-1]["parent_id"] == child["id"]
        with service.database.session() as session:
            assert [r["run_id"] for r in completed_run_reads(
                session, research["id"], submitted[1][-1]["id"]
            )] == [second]


def test_replacing_message_after_notice_commit_does_not_submit_withdrawn_turn(
    continuation, monkeypatch
):
    from grammosaic.app.research.user_messages import latest_research_user_event
    from grammosaic.assistant.tasks.replacement import replace_message
    from grammosaic.assistant.tasks.store import ReplaceUserMessage

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    store = runtime.store
    research_id = research["id"]
    done = run()
    status("succeeded")
    with service.database.session() as session:
        event_id = latest_research_user_event(session, research_id)
    command = ReplaceUserMessage(
        operation_id=uuid4().hex,
        event_id=event_id,
        text="Replace the question before dispatch.",
    )
    read_task = store.get

    def replace_before_dispatch(owner, research_id, task_id):
        _, retired = replace_message(store, owner, research_id, command)
        assert retired == {source["id"], task_id}
        return read_task(owner, research_id, task_id)

    monkeypatch.setattr(store, "get", replace_before_dispatch)
    service.code_completed(owner, research_id, done, context)
    pool.drain()
    assert submitted == []
    with service.database.session() as session:
        assert session.get(CodeRunRow, done) is None


def test_replacing_inflight_user_turn_discards_old_reply_and_delivers_new_code(continuation):
    from sqlalchemy import select

    from grammosaic.app.storage import EventRow
    from grammosaic.assistant.tasks.replacement import replace_message
    from grammosaic.assistant.tasks.store import ReplaceUserMessage
    from grammosaic.research.code import CodeCommand, _finish, execute

    runtime, service, owner, research, source, context, pool, submitted, _, _ = continuation
    store = runtime.store
    research_id = research["id"]
    service.numerical_executor = PendingPool()
    edited = []
    new_runs = []

    def start_run(task_context):
        return execute(
            service,
            owner,
            research_id,
            CodeCommand(
                operation_id=uuid4().hex,
                title="Synthetic calculation",
                language="python",
                background=True,
                code="pass",
            ),
            task_context,
        )

    class OldReply:
        client = None

        async def respond(self, **kwargs):
            late = start_run(context)
            message = store.summaries(owner, research_id)[0].editable_message
            replacement, retired = replace_message(
                store,
                owner,
                research_id,
                ReplaceUserMessage(
                    operation_id=uuid4().hex,
                    event_id=message.event_id,
                    text="Inspect the revised question.",
                ),
            )
            assert retired == {source["id"]}
            edited.append(replacement)
            late.status = "succeeded"
            assert _finish(service, owner, research_id, late, context).status == "stopped"
            service.code_completed(owner, research_id, late.id, context)
            return response({"step": {"kind": "answer", "text": "Reply to superseded input."}}), {}

        async def close(self):
            pass

    runtime.client_factory = OldReply
    runtime._execute(owner, research_id, source)
    pool.drain()
    assert not submitted
    (replacement,) = edited
    new_context = {"task_id": replacement["id"], "generation": replacement["generation"]}
    with service.database.session() as session:
        assert session.scalars(select(CodeRunRow)).all() == []
        old_events = session.scalars(select(EventRow).where(EventRow.task_id == source["id"]))
        assert {event.payload["kind"] for event in old_events} == {"withdrawn"}

    class NewReply(OldReply):
        async def respond(self, **kwargs):
            assert "Reply to superseded input." not in repr(kwargs["input"])
            run = start_run(new_context)
            new_runs.append(run.id)
            return response({"step": {
                "kind": "finish",
                "disposition": "wait_background",
                "text": "Waiting for the revised calculation.",
            }}), {}

    runtime.client_factory = NewReply
    runtime._execute(owner, research_id, replacement)
    assert store.get(owner, research_id, replacement["id"])["status"] == "succeeded"
    (run_id,) = new_runs
    finished = read_run(service, owner, research_id, run_id)
    finished.status = "succeeded"
    assert _finish(service, owner, research_id, finished, new_context).status == "succeeded"
    service.code_completed(owner, research_id, run_id, new_context)
    pool.drain()
    ((_, _, child),) = submitted
    assert child["parent_id"] == replacement["id"]
    assert child["delegated_request"]["text"] == replacement["question"]
    with service.database.session() as session:
        assert [item["run_id"] for item in completed_run_reads(
            session, research_id, child["id"]
        )] == [run_id]


def test_each_ready_run_resumes_research_while_other_work_remains_pending(continuation):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    first, second = run(), run("running")
    status("succeeded")
    with service.database.session() as session:
        row = session.get(TaskRow, source["id"])
        delegation = ResearchDelegation(
            id=uuid4().hex,
            request=source["question"],
            origin="user_message",
            deliverable="research",
            status="active",
            task_id=source["id"],
            source_task_id=source["id"],
            created_at=now(),
            updated_at=now(),
        ).model_dump(mode="json")
        row.payload = {**row.payload, "delegation_id": delegation["id"]}
        record = session.get(ResearchRecord, research["id"])
        record.payload = {**record.payload, "delegations": [delegation]}
        session.commit()
    service.code_completed(owner, research["id"], first, context)
    pool.drain()
    assert len(submitted) == 1
    first_child = submitted[0][-1]
    assert first in first_child["question"] and second not in first_child["question"]
    assert runtime.store.write(
        first_child["id"],
        first_child["generation"],
        "result",
        {"text": "First result read"},
        status="succeeded",
    )
    with service.database.session() as session:
        row = session.get(CodeRunRow, second)
        row.payload = {**row.payload, "status": "succeeded"}
        session.commit()
    service.code_completed(owner, research["id"], second, context)
    pool.drain()
    assert len(submitted) == 2
    assert submitted[1][-1]["delegation_id"] == delegation["id"]
    assert second in submitted[1][-1]["question"] and first not in submitted[1][-1]["question"]
    with service.database.session() as session:
        saved = session.get(ResearchRecord, research["id"]).payload["delegations"][0]
        assert saved["task_id"] == submitted[1][-1]["id"]
        assert saved["request"] == source["question"]


@pytest.mark.parametrize(
    "state", ["waiting_for_input", "stopped", "failed", "generation", "new_user", "stopped_run"]
)
def test_never_revives_stale_or_waiting_user_work(continuation, state):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    identity = run("stopped" if state == "stopped_run" else "succeeded")
    status("succeeded" if state in {"generation", "new_user", "stopped_run"} else state)
    if state == "generation":
        with service.database.session() as session:
            row = session.get(TaskRow, source["id"])
            row.generation += 1
            session.commit()
    if state == "new_user":
        runtime.store.command(
            owner,
            research["id"],
            "start",
            StartTask(
                operation_id=uuid4().hex,
                expected_version=service.get(owner, research["id"])["version"],
                question="Please inspect something else first.",
            ),
        )
    service.code_completed(owner, research["id"], identity, context)
    after_turn(runtime, owner, research["id"], source["id"], source["generation"])
    pool.drain()
    assert submitted == []


def test_completion_waits_for_existing_turn_lock_without_blocking_notifier(
    continuation, monkeypatch
):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    runtime, service, owner, research, source, context, _, submitted, status, run = continuation
    identity = run()
    status("running")
    serial = threading.Lock()
    serial.acquire()
    runtime.research_locks[research["id"]] = serial
    delivered = threading.Event()

    def submit(*args):
        submitted.append(args)
        delivered.set()

    monkeypatch.setattr(runtime, "submit", submit)
    with ThreadPoolExecutor(max_workers=1) as pool:
        monkeypatch.setattr(runtime, "pool", pool)
        try:
            service.code_completed(owner, research["id"], identity, context)
            assert not delivered.is_set()
            status("succeeded")
        finally:
            serial.release()
        assert delivered.wait(5)
    assert len(submitted) == 1


def test_chained_background_completion_keeps_current_delivering_delegation(continuation):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    identity = run()
    status("succeeded")
    with service.database.session() as session:
        row = session.get(TaskRow, source["id"])
        delegation = ResearchDelegation(
            id=uuid4().hex,
            request=source["question"],
            origin="user_message",
            deliverable="research",
            status="active",
            task_id=source["id"],
            source_task_id=source["id"],
            created_at=now(),
            updated_at=now(),
        ).model_dump(mode="json")
        row.payload = {**row.payload, "delegation_id": delegation["id"]}
        record = session.get(ResearchRecord, research["id"])
        record.payload = {**record.payload, "delegations": [delegation]}
        session.commit()
    service.code_completed(owner, research["id"], identity, context)
    pool.drain()
    child = submitted[0][-1]
    child_context = {"task_id": child["id"], "generation": child["generation"]}
    assert runtime.store.write(child["id"], child["generation"], "progress", {}, status="running")
    second = uuid4().hex
    with service.database.session() as session:
        item = CodeRun(
            id=second,
            research_id=research["id"],
            operation_id=second,
            title="Second saved synthetic calculation",
            language="python",
            code="pass",
            background=True,
            status="succeeded",
            created_at=now(),
        )
        session.add(
            CodeRunRow(
                id=second,
                research_id=research["id"],
                operation_id=second,
                payload={**item.model_dump(mode="json"), "task_context": child_context},
            )
        )
        session.commit()
    assert runtime.store.write(
        child["id"],
        child["generation"],
        "result",
        {
            "disposition": "wait_background",
            "delivery": {
                "status": "partial",
                "items": [{"id": "pending:" + second, "state": "blocked"}],
            },
        },
        status="succeeded",
    )
    # A research delegation can still be delivering when the result is observed;
    # its authoritative task binding identifies the current source in either state.
    with service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        saved = record.payload["delegations"][0]
        assert saved["task_id"] == child["id"]
        record.payload = {**record.payload, "delegations": [{**saved, "status": "delivering"}]}
        session.commit()
    service.code_completed(owner, research["id"], second, child_context)
    after_turn(runtime, owner, research["id"], child["id"], child["generation"])
    pool.drain()
    assert len(submitted) == 2
    grandchild = submitted[1][-1]
    assert grandchild["parent_id"] == child["id"]
    assert grandchild["delegation_id"] == delegation["id"]
    assert grandchild["delegated_request"]["text"] == source["question"]


def test_normal_turn_and_shutdown_do_not_schedule_continuation_workers(continuation, monkeypatch):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    after_turn(runtime, owner, research["id"], source["id"], source["generation"])
    assert pool.jobs == []
    identity = run()
    monkeypatch.setattr(runtime, "closing", True, raising=False)
    service.code_completed(owner, research["id"], identity, context)
    after_turn(runtime, owner, research["id"], source["id"], source["generation"])
    assert pool.jobs == []
    assert submitted == []


def research_scope(continuation):
    runtime, service, owner, research, source, context, *_ = continuation
    with service.database.session() as session:
        value = ResearchDelegation(
            id=uuid4().hex,
            request=source["question"],
            origin="user_message",
            deliverable="research",
            status="active",
            task_id=source["id"],
            source_task_id=source["id"],
            created_at=now(),
            updated_at=now(),
        ).model_dump(mode="json")
        row = session.get(TaskRow, source["id"])
        row.payload = {**row.payload, "delegation_id": value["id"]}
        record = session.get(ResearchRecord, research["id"])
        record.payload = {**record.payload, "delegations": [value]}
        session.commit()
    return value


@pytest.mark.parametrize("user_state", ["running", "waiting_for_input"])
def test_saved_completion_waits_for_current_user_turn_without_losing_notice(
    continuation, user_state
):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    delegation = research_scope(continuation)
    identity = run()
    status("succeeded")
    with service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        current = service.actions._continue(
            session,
            record,
            session.get(TaskRow, source["id"]),
            owner,
            "Current expert feedback",
            resources=source["resources"],
            delegation=delegation,
            user_reply=True,
        )
        session.get(TaskRow, current).status = user_state
        session.commit()
    service.code_completed(owner, research["id"], identity, context)
    pool.drain()
    assert submitted == []
    with service.database.session() as session:
        assert session.get(CodeRunRow, identity).payload["background_notice"]["pending"]
        task = session.get(TaskRow, current)
        task.status = "succeeded"
        session.commit()
    after_turn(runtime, owner, research["id"], current, 1)
    pool.drain()
    assert len(submitted) == 1
    assert submitted[0][-1]["parent_id"] == current
    assert submitted[0][-1]["delegation_id"] == delegation["id"]
    assert identity in submitted[0][-1]["question"]


def test_one_stopped_code_does_not_hide_another_saved_completion(continuation):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    research_scope(continuation)
    stopped, complete = run("stopped"), run()
    status("succeeded")
    service.code_completed(owner, research["id"], complete, context)
    pool.drain()
    assert len(submitted) == 1
    assert complete in submitted[0][-1]["question"]
    assert stopped not in submitted[0][-1]["question"]


def test_stopping_research_after_source_success_stops_actual_queued_code(continuation):
    from grammosaic.errors import ConflictError
    from grammosaic.research.code import _check_execution_task
    from grammosaic.research.delegations import control
    from grammosaic.research.objects import Operation

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    delegation = research_scope(continuation)
    identity = run("running")
    status("succeeded")
    control(service, owner, research["id"], delegation["id"], Operation(operation_id=uuid4().hex))
    with service.database.session() as session:
        assert session.get(CodeRunRow, identity).payload["status"] == "stopped"
        with pytest.raises(ConflictError):
            _check_execution_task(service, session, research["id"], context, True)
    service.code_completed(owner, research["id"], identity, context)
    pool.drain()
    assert submitted == []


@pytest.mark.parametrize("outcome", ["available", "stop"])
def test_predictive_retry_is_pending_then_notifies_original_research(continuation, outcome):
    from grammosaic.app.relationships.predictive import _state
    from grammosaic.app.storage import RelationshipJobRow, RelationshipPlanRow
    from grammosaic.assistant.tasks.session import current_turn_text
    from grammosaic.research.background_work import pending_for_task, status_for_task

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    delegation = research_scope(continuation)
    status("running")
    with service.database.session() as session:
        session.add(
            RelationshipPlanRow(
                id="synthetic-plan", research_id=research["id"], revision=1, payload={}
            )
        )
        session.flush()
        session.add(
            RelationshipJobRow(
                id="synthetic-retry",
                research_id=research["id"],
                plan_id="synthetic-plan",
                kind="run",
                status="succeeded",
                generation=1,
                payload={
                    "status": "succeeded",
                    "input_job_id": "original-input-job",
                    "input_id": "original-input",
                    "result_handle": "original-result",
                    "predictive": {"prior": "running", "posterior": "available", "errors": {}},
                },
                binding={
                    "owner": owner,
                    "predictive_retry_contexts": {
                        "prior": {"task_context": context, "delegation_id": delegation["id"]}
                    },
                },
            )
        )
        session.commit()
    work = pending_for_task(service, owner, research["id"], source["id"], 1)
    assert [(item["kind"], item["id"]) for item in work] == [
        ("predictive:prior", "synthetic-retry")
    ]
    from grammosaic.errors import ConflictError
    from grammosaic.research.autoresearch import check_background_finished

    with service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        with pytest.raises(ConflictError, match="后台分析尚未结束"):
            check_background_finished(record, delegation)
    if outcome == "stop":
        from grammosaic.research.delegations import control
        from grammosaic.research.objects import Operation

        control(
            service, owner, research["id"], delegation["id"], Operation(operation_id=uuid4().hex)
        )
        with service.database.session() as session:
            row = session.get(RelationshipJobRow, "synthetic-retry")
            assert row.status == "succeeded"
            assert row.payload["predictive"]["prior"] == "stopped"
        with pytest.raises(InterruptedError):
            _state(service.relationships, "synthetic-retry", 1, "prior", "available", retry=True)
        pool.drain()
        assert submitted == []
        return
    _state(service.relationships, "synthetic-retry", 1, "prior", "available", retry=True)
    assert submitted == []
    status("succeeded")
    after_turn(runtime, owner, research["id"], source["id"], 1)
    pool.drain()
    assert len(submitted) == 1
    import json

    child = submitted[0][-1]
    notice = json.loads(child["question"].splitlines()[-1])
    assert notice["kind"] == "predictive:prior" and notice["id"] == "synthetic-retry"
    assert notice["predictive"]["prior"] == {
        "status": "available",
        "read": {
            "tool": "analysis.predictive",
            "arguments": {
                "input_job_id": "original-input-job",
                "kind": "prior",
                "result_id": None,
            },
        },
    }
    after_turn(runtime, owner, research["id"], source["id"], 1)
    pool.drain()
    assert len(submitted) == 1
    with service.database.session() as session:
        task = session.get(TaskRow, child["id"])
        task.status = "running"
        row = session.get(RelationshipJobRow, "synthetic-retry")
        row.payload = {
            **row.payload,
            "predictive": {
                "prior": "failed",
                "posterior": "available",
                "errors": {"prior": "Later retry exceeded memory"},
            },
        }
        session.commit()
        assert current_turn_text(session, task) == child["question"]
    (current,) = status_for_task(service, owner, research["id"], child["id"], child["generation"])
    assert current["predictive"]["prior"] == {
        **notice["predictive"]["prior"],
        "status": "failed",
        "error": "Later retry exceeded memory",
    }


@pytest.mark.parametrize("scope", ["delegation", "ordinary", "stopped"])
def test_on_demand_ess_notifies_only_the_original_ongoing_scope(continuation, scope):
    import json

    from grammosaic.app.storage import RelationshipJobRow, RelationshipPlanRow
    from grammosaic.research.background_work import deliver, mark_ess, pending_for_task

    runtime, service, owner, research, source, context, pool, submitted, status, _ = continuation
    delegation = research_scope(continuation) if scope != "ordinary" else None
    status("running")
    with service.database.session() as session:
        session.add(
            RelationshipPlanRow(
                id="ess-plan", research_id=research["id"], revision=1, payload={}
            )
        )
        session.flush()
        session.add(
            RelationshipJobRow(
                id="ess-fit",
                research_id=research["id"],
                plan_id="ess-plan",
                kind="run",
                status="succeeded",
                generation=1,
                payload={"status": "succeeded", "result_handle": "fit", "ess_status": "running"},
                binding={
                    "owner": owner,
                    "ess_context": {
                        "task_context": context,
                        "delegation_id": delegation["id"] if delegation else None,
                    },
                },
            )
        )
        session.commit()
    assert pending_for_task(service, owner, research["id"], source["id"], 1) == [
        {"kind": "ess", "id": "ess-fit", "generation": 1, "status": "running"}
    ]
    if scope == "stopped":
        from grammosaic.research.delegations import control
        from grammosaic.research.objects import Operation

        control(
            service, owner, research["id"], delegation["id"], Operation(operation_id=uuid4().hex)
        )
        with service.database.session() as session:
            row = session.get(RelationshipJobRow, "ess-fit")
            assert row.status == "succeeded" and row.payload["ess_status"] == "stopped"
        deliver(service, owner, research["id"])
        pool.drain()
        assert submitted == []
        return

    with service.database.session() as session:
        row = session.get(RelationshipJobRow, "ess-fit")
        row.payload = {**row.payload, "ess_status": "available"}
        mark_ess(row)
        session.commit()
    deliver(service, owner, research["id"])
    assert submitted == []
    status("succeeded")
    after_turn(runtime, owner, research["id"], source["id"], 1)
    pool.drain()
    assert len(submitted) == 1
    notice = json.loads(submitted[0][-1]["question"].splitlines()[-1])
    assert notice["kind"] == "ess" and notice["status"] == "available"
    assert notice["result_read"] == {"tool": "analysis.result", "arguments": {"result_id": "fit"}}
    deliver(service, owner, research["id"])
    assert len(submitted) == 1


def test_old_unrelated_waiting_discussion_does_not_block_current_research(continuation):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    research_scope(continuation)
    identity = run()
    status("succeeded")
    with service.database.session() as session:
        session.add(
            TaskRow(
                id="older-unrelated",
                research_id=research["id"],
                kind="assistant",
                status="waiting_for_input",
                generation=1,
                version=1,
                payload={"created_at": "2000-01-01T00:00:00+00:00"},
            )
        )
        session.commit()
    service.code_completed(owner, research["id"], identity, context)
    pool.drain()
    assert len(submitted) == 1
    assert identity in submitted[0][-1]["question"]


def test_explicit_task_stop_then_fast_resume_never_revives_queued_code(continuation):
    from grammosaic.assistant.tasks.store import TaskCommand
    from grammosaic.research.code import CodeCommand, execute
    from grammosaic.research.delegations import control
    from grammosaic.research.objects import Operation

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    delegation = research_scope(continuation)
    status("running")
    numerical = PendingPool()
    service.numerical_executor = numerical
    receipt = execute(
        service,
        owner,
        research["id"],
        CodeCommand(
            operation_id=uuid4().hex,
            title="Never restart this cancelled work",
            language="python",
            background=True,
            code="print('should never execute')",
        ),
        context,
    )
    current = runtime.store.get(owner, research["id"], source["id"])
    runtime.store.command(
        owner,
        research["id"],
        "stop",
        TaskCommand(operation_id=uuid4().hex, expected_version=current["version"]),
        task_id=source["id"],
    )
    control(
        service,
        owner,
        research["id"],
        delegation["id"],
        Operation(operation_id=uuid4().hex),
        resume=True,
    )
    numerical.drain()
    assert read_run(service, owner, research["id"], receipt.id).status == "stopped"
    assert read_run(service, owner, research["id"], receipt.id).stdout == ""


def test_ordinary_background_completion_is_not_lost_behind_new_user_turn(continuation):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    identity = run()
    status("succeeded")
    newer = runtime.store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=service.get(owner, research["id"])["version"],
            question="Inspect this other question first",
        ),
    )
    service.code_completed(owner, research["id"], identity, context)
    pool.drain()
    assert submitted == []
    with service.database.session() as session:
        session.get(TaskRow, newer["id"]).status = "succeeded"
        session.commit()
    after_turn(runtime, owner, research["id"], newer["id"], newer["generation"])
    pool.drain()
    assert len(submitted) == 1
    assert submitted[0][-1]["delegated_request"]["text"] == source["question"]
    assert identity in submitted[0][-1]["question"]


@pytest.mark.parametrize("action", ["supersede", "stop"])
def test_unread_notice_transfers_after_user_supersession_but_not_explicit_stop(
    continuation, action
):
    from grammosaic.assistant.tasks.store import TaskCommand

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    identity = run()
    status("succeeded")
    service.code_completed(owner, research["id"], identity, context)
    pool.drain()
    first_child = submitted[0][-1]
    if action == "stop":
        runtime.store.command(
            owner,
            research["id"],
            "stop",
            TaskCommand(operation_id=uuid4().hex, expected_version=first_child["version"]),
            task_id=first_child["id"],
        )
    if action == "supersede":
        with service.database.session() as session:
            record = session.get(ResearchRecord, research["id"])
            child_id = service.actions._continue(
                session,
                record,
                session.get(TaskRow, first_child["id"]),
                owner,
                "Address this actual user reply first",
                resources=first_child["resources"],
                user_reply=True,
            )
            session.commit()
        newer = runtime.store.get(owner, research["id"], child_id)
    else:
        newer = runtime.store.command(
            owner,
            research["id"],
            "start",
            StartTask(
                operation_id=uuid4().hex,
                expected_version=service.get(owner, research["id"])["version"],
                parent_id=first_child["id"] if action == "supersede" else None,
                question="Address this user message first",
            ),
        )
    with service.database.session() as session:
        session.get(TaskRow, newer["id"]).status = "succeeded"
        session.commit()
    after_turn(runtime, owner, research["id"], newer["id"], newer["generation"])
    pool.drain()
    assert len(submitted) == (2 if action == "supersede" else 1)
    if action == "supersede":
        assert identity in submitted[-1][-1]["question"]
        assert submitted[-1][-1]["delegated_request"]["text"] == source["question"]


@pytest.mark.parametrize("link", ["background_work", "research_action", "user_request"])
def test_ordinary_child_pending_and_stop_follow_only_explicit_background_work_link(
    continuation, link
):
    from grammosaic.research.background_work import pending_for_task, stop_for_task

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    completed, remaining = run(), run("running")
    status("succeeded")
    service.code_completed(owner, research["id"], completed, context)
    pool.drain()
    assert len(submitted) == 1
    child = submitted[0][-1]
    with service.database.session() as session:
        row = session.get(TaskRow, child["id"])
        row.status = "running"
        actual = row.payload["session_context"]
        assert actual["source"] == "host_continuation"
        assert actual["continuation_from"] == {
            "task_id": source["id"],
            "generation": source["generation"],
            "reason": "background_work",
        }
        if link != "background_work":
            modified = (
                {**actual, "source": "user_request"}
                if link == "user_request"
                else {**actual, "continuation_from": {"task_id": source["id"], "reason": link}}
            )
            row.payload = {**row.payload, "session_context": modified}
        session.add(
            TaskRow(
                id="unrelated-origin",
                research_id=research["id"],
                kind="assistant",
                status="succeeded",
                generation=1,
                version=1,
                payload={},
            )
        )
        session.add(
            CodeRunRow(
                id="unrelated-running",
                research_id=research["id"],
                operation_id="unrelated-running",
                payload={
                    "background": True,
                    "status": "running",
                    "task_context": {"task_id": "unrelated-origin", "generation": 1},
                },
            )
        )
        session.commit()
    work = pending_for_task(service, owner, research["id"], child["id"], child["generation"])
    assert [item["id"] for item in work] == ([remaining] if link == "background_work" else [])
    with service.database.session() as session:
        stop_for_task(
            session,
            service,
            session.get(ResearchRecord, research["id"]),
            child["id"],
            child["generation"],
        )
        session.commit()
    assert read_run(service, owner, research["id"], completed).status == "succeeded"
    assert read_run(service, owner, research["id"], remaining).status == (
        "stopped" if link == "background_work" else "running"
    )
    with service.database.session() as session:
        assert session.get(CodeRunRow, "unrelated-running").payload["status"] == "running"


def test_manual_stop_and_continue_keeps_files_without_reopening_old_notices(continuation):
    from grammosaic.assistant.tasks.store import TaskCommand
    from grammosaic.research.background_work import status_for_task

    runtime, service, owner, research, _, context, pool, submitted, status, run = continuation
    rid = research["id"]
    completed, sibling = run(), run("running")
    status("succeeded")
    service.code_completed(owner, rid, completed, context)
    pool.drain()
    child = submitted[0][-1]
    # A second file was saved before the stop, but its notification arrives later.
    with service.database.session() as session:
        other = session.get(CodeRunRow, sibling)
        other.payload = {**other.payload, "status": "succeeded"}
        session.commit()
    stopped = runtime.store.command(
        owner, rid, "stop",
        TaskCommand(operation_id=uuid4().hex, expected_version=child["version"]), child["id"],
    )
    resumed = runtime.store.command(
        owner, rid, "continue",
        TaskCommand(operation_id=uuid4().hex, expected_version=stopped["version"]), child["id"],
    )
    with service.database.session() as session:
        session.get(TaskRow, resumed["id"]).status = "running"
        session.commit()
    assert not status_for_task(service, owner, rid, resumed["id"], resumed["generation"])
    for identity in (completed, sibling):
        assert read_run(service, owner, rid, identity).status == "succeeded"
        service.code_completed(owner, rid, identity, context)
    pool.drain()
    assert len(submitted) == 1


@pytest.mark.parametrize("delegated", [False, True])
def test_recover_saved_work_once_without_automatic_replay(continuation, delegated):
    from sqlalchemy import select

    from grammosaic.assistant.tasks.code_continuation import recover_notices
    from grammosaic.assistant.tasks.store import TaskCommand
    from grammosaic.research import code

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    if delegated:
        context["delegation_id"] = research_scope(continuation)["id"]
    saved, unfinished, cancelled = run(), run("running"), run("stopped")
    status("succeeded")
    rid = research["id"]
    for _ in range(2):
        code.recover(service)
        recover_notices(runtime)
        runtime.store.recover()
        assert not pool.jobs and not submitted
        with service.database.session() as session:
            child = session.scalars(select(TaskRow).where(
                TaskRow.research_id == rid, TaskRow.id != source["id"]
            )).one()
            assert child.status == "interrupted"
            assert {r["run_id"]: r["status"] for r in completed_run_reads(session, rid, child.id)} == {
                saved: "succeeded", unfinished: "stopped",
            }
            assert not session.get(CodeRunRow, cancelled).payload.get("continuation_task_id")
            version, identity = child.version, child.id
    runtime.store.command(
        owner, rid, "continue",
        TaskCommand(operation_id=uuid4().hex, expected_version=version), identity,
    )
    with service.database.session() as session:
        child = session.get(TaskRow, identity)
        assert child.status == "queued"
        assert child.payload["session_context"]["continuation_from"] == {
            "reason": "background_work", "task_id": source["id"], "generation": 1
        }
        assert child.payload["delegated_request"]["text"] == source["question"]
    service.code_completed(owner, rid, saved, context)
    pool.drain()
    assert not submitted


def test_late_or_misdirected_code_callback_never_replaces_a_saved_result(continuation):
    from grammosaic.research import code

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    status("running")
    identity = run("running")
    rid = research["id"]
    original = read_run(service, owner, rid, identity)

    def finish(origin, state):
        value = original.model_copy(update={"status": state})
        return code._finish(service, owner, rid, value, origin).status

    assert finish({**context, "generation": 2}, "failed") == "running"
    assert not pool.jobs
    assert finish(context, "succeeded") == "succeeded"
    assert finish(context, "failed") == "succeeded"
    assert len(pool.jobs) == 1
    assert read_run(service, owner, rid, identity).status == "succeeded"
