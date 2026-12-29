"""Synthetic saved execution completion creates ordinary durable child turns only."""
# ruff: noqa: F401,F811

from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.code_continuation import (
    after_turn,
    completed_run_reads,
    install,
    recover_deliveries,
)
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.native_bindings import direct_readers
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.code import CodeRun, read_run
from grammosaic.research.delegations import ResearchDelegation
from grammosaic.storage.workspace import CodeRunRow, ResearchRecord, TaskRow
from tests.fixtures.assistant.native import current_frame, response
from tests.fixtures.workspace import ManualExecutor, clients, create


@pytest.fixture
def continuation(clients, monkeypatch, request):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    service = runtime.store.service
    owner = client.get("/api/auth/me").json()["id"]
    pool = ManualExecutor()
    monkeypatch.setattr(runtime.turns, "pool", pool)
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
            created_at=utc_now_iso(),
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


def test_current_work_reads_only_its_background_index_and_skips_unrelated_payloads(continuation):
    from sqlalchemy import event, select

    from grammosaic.research.background_work import _assigned, snapshot_for_task

    _, service, owner, study, task, ctx, _, _, state, add = continuation
    state("running")
    target = add("running")
    research = study["id"]
    with service.database.session() as session:
        for i in range(80):
            key = uuid4().hex
            session.add(CodeRunRow(
                id=key, research_id=research, operation_id=key, payload={
                    "background": i % 2 == 0, "status": "succeeded",
                    "task_context": dict(ctx, generation=ctx["generation"] + 1),
                    "stdout": "x" * 65536,
                },
            ))
        session.commit()
        query = select(CodeRunRow.id).where(
            *_assigned(research, {(task["id"], task["generation"])})
        )
        compiled = query.compile(session.bind, compile_kwargs={"literal_binds": True})
        plan = session.connection().exec_driver_sql("EXPLAIN QUERY PLAN " + str(compiled)).all()
        assert any("ix_workspace_background_turn" in line[-1] for line in plan)
    loaded = []
    def inspect(row, _):
        loaded.append(row.id)

    event.listen(CodeRunRow, "load", inspect)
    try:
        work, notices = snapshot_for_task(service, owner, research, task["id"], task["generation"])
    finally:
        event.remove(CodeRunRow, "load", inspect)
    assert [entry["id"] for entry in work] == [target]
    assert not notices and not loaded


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
        task.payload = {**task.payload, "background_delivery": True, "result": {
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
    assert submitted[0][-1]["background_delivery"] is True
    with service.database.session() as session:
        reads = completed_run_reads(session, research["id"], submitted[0][-1]["id"])
        assert {r["run_id"] for r in reads} == {first, second}
        assert session.get(CodeRunRow, discarded).payload["continuation_task_id"] == source["id"]


def test_duplicate_callbacks_skip_delivered_outputs_but_can_recover_a_sibling(continuation):
    from sqlalchemy import event

    runtime, service, owner, study, source, context, pool, submitted, status, run = continuation
    rid = study["id"]
    delivered = [run() for _ in range(6)]
    sibling = run("running")
    status("succeeded")

    def notify(identity):
        service.code_completed(owner, rid, identity, context)
        pool.drain()

    notify(delivered[0])
    child = submitted[0][-1]
    loaded = []

    def record(row, _):
        loaded.append(row.id)

    event.listen(CodeRunRow, "load", record)
    try:
        for identity in delivered:
            notify(identity)
    finally:
        event.remove(CodeRunRow, "load", record)
    assert not loaded and len(submitted) == 1
    with service.database.session() as session:
        first = session.get(TaskRow, child["id"])
        first.status = "succeeded"
        first.payload = {**first.payload, "result": {"disposition": "answer"}}
        row = session.get(CodeRunRow, sibling)
        row.payload = {**row.payload, "status": "succeeded"}
        session.commit()
    notify(delivered[0])
    assert len(submitted) == 2
    with service.database.session() as session:
        reads = completed_run_reads(session, rid, submitted[1][-1]["id"])
        assert [item["run_id"] for item in reads] == [sibling]


def test_disabled_worker_results_do_not_schedule_delivery_on_every_turn(continuation):
    runtime, service, owner, study, source, context, pool, submitted, status, run = continuation
    run()
    status("succeeded")
    with service.database.session() as session:
        row = session.get(TaskRow, source["id"])
        row.payload = {**row.payload, "worker": {"title": "Archived review"}}
        session.commit()
    after_turn(runtime, owner, study["id"], source["id"], source["generation"])
    assert not pool.jobs and not submitted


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
    from grammosaic.assistant.tasks.interjections import foreground_target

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
        expected = None if outcome == "deliver" else task
        for parent in (task, session.get(TaskRow, source["id"])):
            assert foreground_target(session, research["id"], parent) is expected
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
            last = session.get(TaskRow, submitted[1][-1]["id"])
            last.status = "succeeded"
            last.payload = {**last.payload, "result": {"disposition": "answer"}}
            for identity in (source["id"], child["id"], last.id):
                parent = session.get(TaskRow, identity)
                assert foreground_target(session, research["id"], parent) is None


@pytest.mark.parametrize("parent", ["source", "answer"])
@pytest.mark.parametrize("late", [False, True])
def test_stop_after_local_answer_reaches_only_undelivered_sibling(continuation, parent, late):
    from grammosaic.assistant.tasks.code_continuation import recover_notices
    from grammosaic.assistant.tasks.interjections import foreground_target

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    rid = research["id"]
    first, second = run(), run("running")
    status("succeeded")
    service.code_completed(owner, rid, first, context)
    pool.drain()
    child = submitted.pop()[-1]
    link = {"task_id": child["id"], "generation": child["generation"]}
    store = runtime.store
    assert store.write(child["id"], 1, "result", {
        "disposition": "answer", "text": "首图缺少原始编码。",
    }, status="succeeded")
    separate = store.command(owner, rid, "start", StartTask(
        operation_id=uuid4().hex, expected_version=service.get(owner, rid)["version"],
        question="另一个问题。",
    ))
    assert not separate.get("interrupted_work")
    assert store.write(separate["id"], 1, "result", {"disposition": "answer"}, status="succeeded")
    with service.database.session() as session:
        assert foreground_target(session, rid, session.get(TaskRow, separate["id"])) is None
    question = store.command(owner, rid, "start", StartTask(
        operation_id=uuid4().hex, expected_version=service.get(owner, rid)["version"],
        parent_id=(source if parent == "source" else child)["id"],
        question="保留首图，停止剩余核查。",
    ))
    assert question.get("interrupted_work") == link
    prompts = []

    class StopReply:
        client = None

        async def respond(self, **kwargs):
            prompts.append(current_frame(kwargs["input"]))
            if late:
                with service.database.session() as session:
                    row = session.get(CodeRunRow, second)
                    row.payload = {**row.payload, "status": "succeeded"}
                    session.commit()
                service.code_completed(owner, rid, second, context)
            return response({"step": {
                "kind": "finish", "disposition": "answer", "text": "不再继续核查。",
                "interrupted_work_disposition": "stopped",
            }}), {}

        async def close(self):
            pass

    runtime.client_factory = StopReply
    runtime._execute(owner, rid, question)
    frame, = prompts
    assert frame["interrupted_work"]["original_request"] == source["question"]
    assert store.get(owner, rid, child["id"])["work_resolution"]["disposition"] == "stopped"
    for _ in range(2):
        service.code_completed(owner, rid, second, context)
        pool.drain()
        recover_notices(runtime)
    assert not submitted
    assert read_run(service, owner, rid, first).status == "succeeded"
    assert read_run(service, owner, rid, second).status == ("succeeded" if late else "stopped")
    with service.database.session() as session:
        assert not session.get(CodeRunRow, second).payload.get("continuation_task_id")
        assert foreground_target(session, rid, session.get(TaskRow, source["id"])) is None


def test_replacing_message_after_notice_commit_does_not_submit_withdrawn_turn(
    continuation, monkeypatch
):
    from grammosaic.assistant.tasks.replacement import replace_message
    from grammosaic.assistant.tasks.store import ReplaceUserMessage
    from grammosaic.research.user_messages import latest_research_user_event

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

    from grammosaic.assistant.tasks.replacement import replace_message
    from grammosaic.assistant.tasks.store import ReplaceUserMessage
    from grammosaic.research.code import CodeCommand, _finish, execute
    from grammosaic.storage.workspace import EventRow

    runtime, service, owner, research, source, context, pool, submitted, _, _ = continuation
    store = runtime.store
    research_id = research["id"]
    service.numerical_executor = ManualExecutor()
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
            status="active",
            task_id=source["id"],
            source_task_id=source["id"],
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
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


def test_completion_waits_for_existing_turn_without_blocking_notifier(
    continuation, monkeypatch
):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    runtime, service, owner, research, source, context, _, submitted, status, run = continuation
    identity = run()
    status("running")
    release = threading.Event()
    delivered = threading.Event()

    def submit(*args):
        submitted.append(args)
        delivered.set()

    monkeypatch.setattr(runtime, "submit", submit)
    with ThreadPoolExecutor(max_workers=1) as pool:
        monkeypatch.setattr(runtime.turns, "pool", pool)
        runtime.turns.submit(research["id"], release.wait, 5)
        try:
            service.code_completed(owner, research["id"], identity, context)
            assert not delivered.is_set()
            status("succeeded")
        finally:
            release.set()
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
            status="active",
            task_id=source["id"],
            source_task_id=source["id"],
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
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
            created_at=utc_now_iso(),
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
            status="active",
            task_id=source["id"],
            source_task_id=source["id"],
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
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
    numerical = ManualExecutor()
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


@pytest.mark.parametrize("exit_path", ["succeeded", "stop_queued", "stop_waiting", "setup_failure"])
def test_ordinary_background_completion_is_not_lost_behind_new_user_turn(
    continuation, exit_path, monkeypatch,
):
    from grammosaic.assistant.tasks.store import TaskCommand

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
    if exit_path == "stop_queued":
        # The queue entry is cancelled without entering the worker's finally block.
        type(runtime).submit(runtime, owner, research["id"], newer)
    elif exit_path == "stop_waiting":
        assert runtime.store.write(
            newer["id"], 1, "result", {"status": "needs_clarification", "question": "Which?"},
            status="waiting_for_input",
        )
        after_turn(runtime, owner, research["id"], newer["id"], 1)
    if exit_path == "stop_queued":
        # The notice has to run while the newer task is queued.
        pool.run()
    else:
        pool.drain()
    assert submitted == []
    if exit_path == "succeeded":
        with service.database.session() as session:
            session.get(TaskRow, newer["id"]).status = "succeeded"
            session.commit()
        after_turn(runtime, owner, research["id"], newer["id"], newer["generation"])
    elif exit_path == "setup_failure":
        def unavailable(*args, **kwargs):
            raise OSError("repository temporarily unavailable")

        with monkeypatch.context() as patch:
            patch.setattr(service, "get", unavailable)
            runtime._execute(owner, research["id"], newer)
        assert runtime.store.get(owner, research["id"], newer["id"])["status"] == "failed"
    else:
        version = runtime.store.get(owner, research["id"], newer["id"])["version"]
        command = TaskCommand(operation_id=uuid4().hex, expected_version=version)
        for _ in range(2):
            stopped = runtime.store.command(owner, research["id"], "stop", command, newer["id"])
            runtime.cancel(newer["id"], generation=stopped["generation"] - 1)
    pool.drain()
    assert len(submitted) == 1
    assert submitted[0][-1]["delegated_request"]["text"] == source["question"]
    assert identity in submitted[0][-1]["question"]
    service.code_completed(owner, research["id"], identity, context)
    pool.drain()
    assert len(submitted) == 1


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
def test_recover_only_confirmed_saved_work_on_original_request(continuation, delegated):
    from sqlalchemy import select

    from grammosaic.research import code

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    if delegated:
        context["delegation_id"] = research_scope(continuation)["id"]
    saved, unfinished, cancelled = run(), run("running"), run("stopped")
    status("succeeded")
    rid = research["id"]
    for _ in range(2):
        code.recover(service)
        ready = recover_deliveries(runtime)
        assert not pool.jobs and not submitted
        with service.database.session() as session:
            child = session.scalars(select(TaskRow).where(
                TaskRow.research_id == rid, TaskRow.id != source["id"]
            )).one()
            assert child.status == "queued"
            assert ready == [(owner, rid, child.id)]
            runs = completed_run_reads(session, rid, child.id)
            assert {r["run_id"]: r["status"] for r in runs} == {
                saved: "succeeded", unfinished: "stopped",
            }
            assert [r["run_id"] for r in runs if r.get("requires_confirmation")] == [unfinished]
            assert not session.get(CodeRunRow, cancelled).payload.get("continuation_task_id")
            identity = child.id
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


def test_restart_confirms_newer_report_then_releases_only_promised_results(continuation, clients):
    from tests.fixtures.assistant.report_author import draft, publish_report, writing_task

    runtime, service, owner, study, source, _, pool, submitted, status, run = continuation
    client, _, config = clients
    rid = study["id"]
    promised = run()
    status("succeeded")
    intermediate = run()
    tools, ctx, store = writing_task(
        client, config, service.get(owner, rid), requested_output="report"
    )
    reading = tools.call(ctx, "workspace.read", {})
    saved = tools.call(ctx, "workspace.report.generate", {"report": draft(reading.result_ref)})
    assert saved.status == "ok"
    assert store.write(ctx.task_id, ctx.task_generation, "model_started", {"call_id": "one"})
    publish_report(client, tools, ctx, store, saved.data["value"]["report_id"])

    # Checking a new notice must not retire a user request just recovered in another study.
    other = create(client)
    unsent = store.command(owner, other["id"], "start", StartTask(
        operation_id=uuid4().hex, expected_version=other["version"], question="Check this table.",
    ))
    unrelated = (owner, other["id"], unsent["id"])
    ready = recover_deliveries(runtime)
    assert store.get(owner, rid, ctx.task_id)["status"] == "succeeded"
    assert store.get(*unrelated)["status"] == "queued"
    assert len(ready) == 2 and unrelated in ready
    ready.remove(unrelated)
    assert recover_deliveries(runtime) == ready
    assert not pool.jobs and not submitted
    history = store.events(owner, rid, ctx.task_id)
    assert sum(item["kind"] == "publication_confirmed" for item in history) == 1
    with service.database.session() as session:
        notice = session.get(CodeRunRow, promised).payload["continuation_task_id"]
        assert ready == [(owner, rid, notice)]
        assert session.get(CodeRunRow, intermediate).payload["continuation_task_id"] == source["id"]
        assert [r["run_id"] for r in completed_run_reads(session, rid, notice)] == [promised]


@pytest.mark.parametrize("background", [False, True])
def test_continue_after_crash_inside_execute_only_inspects_that_attempt(continuation, background):
    """A worker can start before the assistant has returned a background wait receipt."""
    from grammosaic.assistant.tasks.code_continuation import recover_notices
    from grammosaic.assistant.tasks.store import TaskCommand
    from grammosaic.research import code

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    rid = research["id"]
    status("running")
    identity = run("running")
    with service.database.session() as session:
        running = session.get(CodeRunRow, identity)
        running.payload = {
            **running.payload, "background": background,
            "queued_at": utc_now_iso(), "started_at": utc_now_iso(),
        }
        session.commit()
    code.recover(service)
    recover_notices(runtime)
    store = runtime.store
    assert store.recover() == []
    task = store.get(owner, rid, source["id"])
    assert task["status"] == "interrupted"
    observed = []

    class Reader:
        client = None

        async def respond(self, **kwargs):
            observed.append((current_frame(kwargs["input"]), {t["name"] for t in kwargs["tools"]}))
            if len(observed) == 1:
                step = {"kind": "tools", "names": ["code.execute"]}
            else:
                step = {"kind": "finish", "disposition": "answer", "text": "计算完成情况未确认。"}
            return response({"step": step}), {}

        async def close(self):
            pass

    runtime.client_factory = Reader
    resume = store.command(
        owner, rid, "continue",
        TaskCommand(operation_id=uuid4().hex, expected_version=task["version"]), task["id"],
    )
    runtime._execute(owner, rid, resume)
    pool.drain()
    assert observed[0][0].get("completed_code_runs") == [{
        "run_id": identity, "status": "stopped", "requires_confirmation": True,
        "read": {"tool": "code.read", "arguments": {"run_id": identity}},
    }]
    assert all("code__execute" not in keys for _, keys in observed)
    assert "未能确认" in task["error"] and "继续" in task["error"]
    assert len(observed) == 2 and not submitted
    assert store.get(owner, rid, source["id"])["status"] == "succeeded"


@pytest.mark.parametrize("outcome", ["succeeded", "failed", "timed_out"])
@pytest.mark.parametrize("background", [False, True])
def test_continue_recovers_saved_run_with_lost_tool_receipt(continuation, background, outcome):
    from grammosaic.assistant.tasks.store import TaskCommand

    runtime, service, owner, research, source, _, pool, submitted, status, run = continuation
    rid, tid, store = research["id"], source["id"], runtime.store
    status("running")
    saved, already_delivered = run(outcome), run(outcome)
    with service.database.session() as session:
        prior = session.get(CodeRunRow, already_delivered)
        prior.payload = {**prior.payload, "continuation_task_id": "different-turn"}
        original = session.get(CodeRunRow, saved)
        original.payload = {**original.payload, "background": background}
        session.commit()
    assert store.recover() == []
    interrupted = store.get(owner, rid, tid)
    assert interrupted["status"] == "interrupted"
    seen = []

    class Reader:
        client = None

        async def respond(self, **kwargs):
            frame = current_frame(kwargs["input"])
            seen.append(frame.get("completed_code_runs"))
            if len(seen) == 1:
                return response({"step": {
                    "kind": "tool", "name": "code.read",
                    "arguments": frame["completed_code_runs"][0]["read"]["arguments"],
                }}), {}
            return response({"step": {
                "kind": "finish", "disposition": "answer", "text": "已查到原来的计算。",
            }}), {}

        async def close(self):
            pass

    runtime.client_factory = Reader
    resume = store.command(
        owner, rid, "continue",
        TaskCommand(operation_id=uuid4().hex, expected_version=interrupted["version"]), tid,
    )
    runtime._execute(owner, rid, resume)
    pool.drain()
    assert seen[0] == [{
        "run_id": saved, "status": outcome,
        "read": {"tool": "code.read", "arguments": {"run_id": saved}},
    }]
    assert store.get(owner, rid, tid)["status"] == "succeeded"
    operations = [e["data"]["tool"] for e in store.events(owner, rid, tid)
                  if e["kind"] == "tool_started"]
    assert operations.count("code.read") == 1 and "code.execute" not in operations
    assert len(seen) == 2 and not submitted


def test_only_bare_continue_inherits_unconfirmed_runs_for_the_same_message(continuation):
    from grammosaic.assistant.tasks.code_continuation import recovery_reads
    from grammosaic.assistant.tasks.store import TaskCommand

    runtime, service, owner, research, source, _, _, _, status, run = continuation
    rid, tid, store = research["id"], source["id"], runtime.store
    status("running")
    identity = run("stopped")
    with service.database.session() as session:
        stopped = session.get(CodeRunRow, identity)
        stopped.payload = {**stopped.payload, "interrupted_at": utc_now_iso()}
        session.commit()

    def resume(reply):
        assert store.recover() == []
        interrupted = store.get(owner, rid, tid)
        assert interrupted["status"] == "interrupted"
        fresh = store.command(
            owner, rid, "continue", TaskCommand(
                operation_id=uuid4().hex, expected_version=interrupted["version"], reply=reply,
            ), tid,
        )
        assert store.write(tid, fresh["generation"], "started", {}, status="running")
        with service.database.session() as session:
            task = session.get(TaskRow, tid)
            return [item["run_id"] for item in recovery_reads(session, task)]

    assert resume("") == [identity]
    assert resume("") == [identity]
    assert resume("改成新的分组，重新计算一次。") == []
    assert resume("") == []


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


def test_mixed_recovery_can_read_verified_work_without_sending_an_unknown_run_again(continuation):
    from sqlalchemy import select

    from grammosaic.assistant.tasks.code_continuation import recover_notices
    from grammosaic.research import code

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    rid = research["id"]
    confirmed, unknown = run(), run("running")
    status("succeeded")
    code.recover(service)
    recover_notices(runtime)
    [(_, _, notice)] = runtime.store.recover()
    seen = []

    class ReadOnlyReply:
        client = None

        async def respond(self, **kwargs):
            seen.append(current_frame(kwargs["input"]))
            if len(seen) == 1:
                step = {"kind": "tools", "names": ["code.execute"]}
            elif len(seen) == 2:
                assert "code__execute" not in {t["name"] for t in kwargs["tools"]}
                step = {"kind": "tool", "name": "code.read", "arguments": {"run_id": confirmed}}
            elif len(seen) == 3:
                step = {
                    "kind": "finish", "disposition": "answer",
                    "text": "第一项计算已完成。第二项没有确认完成，尚未重新运行。",
                }
            else:
                raise AssertionError("Unexpected replay")
            return response({"step": step}), {}

        async def close(self):
            pass

    runtime.client_factory = ReadOnlyReply
    runtime._execute(owner, rid, runtime.store.get(owner, rid, notice))
    pool.drain()
    assert seen[0]["execution_recovery"]
    readings = seen[0]["completed_code_runs"]
    assert {r["status"]: r.get("requires_confirmation", False) for r in readings} == {
        "succeeded": False, "stopped": True,
    }
    assert len(seen) == 3 and not submitted
    assert runtime.store.get(owner, rid, notice)["status"] == "succeeded"
    [read] = runtime.store.artifacts(owner, rid, notice, reusable_tools={"code.read"}).values()
    assert read["data"]["value"]["id"] == confirmed
    with service.database.session() as session:
        assert set(session.scalars(select(CodeRunRow.id))) == {confirmed, unknown}
    assert runtime.store.recover() == []


@pytest.mark.parametrize("decision", [None, "continue", "fulfilled", "stopped", "superseded"])
@pytest.mark.parametrize("after_explanation", [False, True])
def test_direct_question_during_background_wait_resolves_only_the_promised_work(
    continuation, decision, after_explanation, tmp_path
):
    from grammosaic.assistant.tasks.surrogate_threads import ResearchThreadBinding

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    rid = research["id"]
    store = runtime.store
    saved, outstanding = run(), run("running")
    status("running")

    def cursor(task_id):
        return ResearchThreadBinding(store.database, owner, rid, task_id, 1, cwd=tmp_path)

    first = cursor(source["id"])
    assert first.claim() is None
    first.save("same-thread", prompt_state={"version": 1})
    status("succeeded")
    question = store.command(
        owner, rid, "start",
        StartTask(
            operation_id=uuid4().hex, expected_version=service.get(owner, rid)["version"],
            parent_id=source["id"], question="这张表已经回答了哪个问题？",
        ),
    )
    assert question["interrupted_work"] == context
    service.code_completed(owner, rid, saved, context)
    pool.drain()
    assert not submitted
    assert store.write(question["id"], 1, "progress", {}, status="running")
    side = cursor(question["id"])
    assert side.claim() == "same-thread"
    side.save("same-thread", prompt_state={"version": 2})
    reply = {"disposition": "answer", "text": "表中记录了两种语言。"}
    if after_explanation:
        assert store.write(question["id"], 1, "result", reply, status="succeeded")
        after_turn(runtime, owner, rid, question["id"], 1)
        question = store.command(
            owner, rid, "start",
            StartTask(
                operation_id=uuid4().hex, expected_version=service.get(owner, rid)["version"],
                parent_id=question["id"], question="再按地区核查遗漏的语言。",
            ),
        )
        assert question["interrupted_work"] == context
        pool.drain()
        assert not submitted
        assert store.write(question["id"], 1, "progress", {}, status="running")
        side = cursor(question["id"])
        assert side.claim() == "same-thread"
        assert side.prompt_state == {"version": 2}
        side.save("same-thread", prompt_state={"version": 3})
        reply = {"disposition": "answer", "text": "已按地区核查。"}
    if decision:
        reply["interrupted_work_disposition"] = decision
    assert store.write(question["id"], 1, "result", reply, status="succeeded")
    after_turn(runtime, owner, rid, question["id"], 1)
    service.code_completed(owner, rid, saved, context)
    pool.drain()
    assert read_run(service, owner, rid, saved).status == "succeeded"
    stopped = decision in {"superseded", "stopped"}
    expected = "stopped" if stopped else "running"
    assert read_run(service, owner, rid, outstanding).status == expected
    if decision in {None, "continue"}:
        assert len(submitted) == 1
        child = submitted[0][-1]
        assert child["delegated_request"]["text"] == source["question"]
        assert store.write(child["id"], 1, "progress", {}, status="running")
        resumed = cursor(child["id"])
        assert resumed.claim() == "same-thread"
        assert resumed.prompt_state == {"version": 3 if after_explanation else 2}
    else:
        assert not submitted


@pytest.mark.parametrize("stage", [
    "claimed", "bootstrap", "action", "in_flight", "only_unknown", "resolved", "stopping",
])
def test_restart_resumes_only_unsent_confirmed_delivery(continuation, stage, tmp_path):
    from grammosaic.assistant.tasks.code_continuation import recover_notices
    from grammosaic.assistant.tasks.store import TaskCommand
    from grammosaic.assistant.tasks.surrogate_threads import (
        ResearchThreadBinding,
        ResearchThreadClaimRejected,
    )
    from grammosaic.research import code

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    rid = research["id"]
    store = runtime.store
    saved = run("running" if stage == "only_unknown" else "succeeded")
    status("succeeded")
    code.recover(service)
    recover_notices(runtime)
    with service.database.session() as session:
        notice = session.get(CodeRunRow, saved).payload["continuation_task_id"]

    def binding():
        return ResearchThreadBinding(store.database, owner, rid, notice, 1, cwd=tmp_path)

    assert store.write(notice, 1, "progress", {}, status="running")
    old = binding()
    old.claim()
    old.save("original-thread", prompt_state={"known": ["source"]})
    if stage in {"bootstrap", "action"}:
        tool = "research.context" if stage == "bootstrap" else "code.execute"
        assert store.write(notice, 1, "tool_started", {"tool": tool})
        assert store.write(notice, 1, "tool_completed", {"tool": tool, "status": "ok"})
    if stage == "in_flight":
        assert store.write(notice, 1, "model_started", {"name": "assistant", "call_id": "once"})
    if stage == "resolved":
        assert store.write(notice, 1, "result", {"text": "已核对"}, status="succeeded")
    if stage == "stopping":
        assert store.write(notice, 1, "progress", {}, status="stopping")
    recover_notices(runtime)
    ready = store.recover()
    assert not submitted and not pool.jobs
    task = store.get(owner, rid, notice)
    if stage in {"claimed", "bootstrap"}:
        assert ready == [(owner, rid, notice)]
        assert store.write(notice, 1, "progress", {}, status="running")
        old.save("lost-thread")
        current = binding()
        assert current.claim() == "original-thread"
        assert current.prompt_state == {"known": ["source"]}
        with pytest.raises(ResearchThreadClaimRejected):
            binding().claim()
        assert store.recover() == []
        assert store.get(owner, rid, notice)["status"] == "interrupted"
    else:
        assert not ready
        assert task["status"] == ("succeeded" if stage == "resolved" else "interrupted")
        if stage == "in_flight":
            assert sum(
                event["kind"] == "external_call_unknown"
                for event in store.events(owner, rid, notice)
            ) == 1
            resumed = store.command(
                owner, rid, "continue",
                TaskCommand(operation_id=uuid4().hex, expected_version=task["version"]), notice,
            )
            assert resumed["delegated_request"]["text"] == source["question"]
            assert store.recover() == []


@pytest.mark.parametrize("after_commit", [False, True])
def test_live_reconciliation_recovers_notice_before_and_after_child_commit(
    continuation, monkeypatch, after_commit
):
    import time

    from grammosaic.assistant.tasks import code_continuation
    from grammosaic.research.completion_retry import CompletionRetry

    runtime, service, owner, study, source, context, pool, submitted, status, new_run = continuation
    identity = new_run()
    status("succeeded")
    service.completion_retry = CompletionRetry(delay=0.15)

    def fault(*args, **kwargs):
        raise RuntimeError("transient")

    try:
        with monkeypatch.context() as first:
            if after_commit:
                first.setattr(runtime, "submit", fault)
            else:
                first.setattr(code_continuation, "_deliver", fault)
            service.code_completed(owner, study["id"], identity, context)
            pool.drain()
            assert not submitted
        deadline = time.monotonic() + 8
        while not submitted and time.monotonic() < deadline:
            pool.drain()
            time.sleep(0.02)
        assert len(submitted) == 1
        service.code_completed(owner, study["id"], identity, context)
        pool.drain()
        assert len(submitted) == 1
        with service.database.session() as db:
            assert db.query(TaskRow).count() == 2
            child_id = db.get(CodeRunRow, identity).payload["continuation_task_id"]
            assert child_id == submitted[0][2]["id"]
    finally:
        service.completion_retry.close()


@pytest.mark.parametrize("kind", ["all", "dependencies", "independent", "failure", "stop"])
def test_delivery_groups_cover_races_failures_stops_and_declared_dependencies(continuation, kind):
    from grammosaic.research import code

    runtime, service, owner, research, source, context, pool, submitted, _, run = continuation
    rid = research["id"]
    first, second = run("running"), run("running")
    third = run("running") if kind == "independent" else None
    if kind == "dependencies":
        with service.database.session() as session:
            row = session.get(CodeRunRow, second)
            row.payload = {**row.payload, "dependency_ids": [first]}
            session.commit()

    def finish(identity, state="succeeded"):
        with service.database.session() as session:
            row = session.get(CodeRunRow, identity)
            row.payload = {**row.payload, "status": state}
            session.commit()
        service.code_completed(owner, rid, identity, context)

    class Reply:
        client = None

        async def respond(self, **kwargs):
            work = current_frame(kwargs["input"])["current_work"]["background_status"]
            assert {first, second} <= {w["id"] for w in work}
            # A changes state while the response is still being generated.
            finish(first, "failed" if kind == "failure" else "succeeded")
            return response({"step": {
                "kind": "finish", "disposition": "wait_background", "text": "等待计算完成。",
                "wait_groups": None if kind == "dependencies" else (
                    [[first, second]] if third else "all"
                ),
            }}), {}

        async def close(self):
            pass

    runtime.client_factory = Reply
    runtime._execute(owner, rid, source)
    pool.drain()
    with service.database.session() as session:
        task = session.get(TaskRow, source["id"])
        assert task.status == "succeeded", task.payload.get("error")
        policy = task.payload["result"]["delivery"].get("wait_groups", [])
        assert policy == ([] if kind == "dependencies" else [sorted([first, second])])
    if kind == "failure":
        expected = {first}
    else:
        assert not submitted
        if kind == "stop":
            code.stop(service, owner, rid, second)
            expected = {first}
        elif third:
            finish(third)
            expected = {third}
        else:
            finish(second)
            expected = {first, second}
        pool.drain()
    assert len(submitted) == 1
    for _ in range(2):
        after_turn(runtime, owner, rid, source["id"], source["generation"])
        service.code_completed(owner, rid, first, context)
    pool.drain()
    assert len(submitted) == 1
    with service.database.session() as session:
        reads = completed_run_reads(session, rid, submitted[0][-1]["id"])
        assert {r["run_id"] for r in reads} == expected


@pytest.mark.parametrize("delegated", [True, False])
def test_grouped_wait_survives_missing_and_duplicate_notifications(continuation, delegated):
    from grammosaic.assistant.tasks.code_continuation import recover_notices

    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    if delegated:
        research_scope(continuation)
    first, second = run(), run("queued")
    status("succeeded")
    with service.database.session() as session:
        task = session.get(TaskRow, source["id"])
        current = task.payload["result"]
        task.payload = {**task.payload, "result": {**current, "delivery": {
            **current["delivery"], "wait_groups": [[first, second]],
        }}}
        session.commit()
    recover_notices(runtime)
    service.code_completed(owner, research["id"], first, context)
    pool.drain()
    assert not submitted
    with service.database.session() as session:
        assert not session.get(CodeRunRow, first).payload.get("continuation_task_id")
        row = session.get(CodeRunRow, second)
        row.payload = {**row.payload, "status": "succeeded"}
        session.commit()
    for _ in range(2):
        service.code_completed(owner, research["id"], second, context)
    pool.drain()
    assert len(submitted) == 1
    with service.database.session() as session:
        reads = completed_run_reads(session, research["id"], submitted[0][-1]["id"])
        assert {r["run_id"] for r in reads} == {first, second}


def test_grouped_wait_joins_inherited_and_new_runs_only_on_this_branch(continuation):
    runtime, service, owner, research, source, context, pool, submitted, status, run = continuation
    rid = research["id"]
    # First result asks for an extra check while another run continues.
    initial, inherited = run(), run("running")
    status("succeeded")
    service.code_completed(owner, rid, initial, context)
    pool.drain()
    child = submitted[0][-1]
    child_ctx = {"task_id": child["id"], "generation": child["generation"]}
    fresh = run("running")
    with service.database.session() as session:
        row = session.get(CodeRunRow, fresh)
        row.payload = {**row.payload, "task_context": child_ctx}
        task = session.get(TaskRow, child["id"])
        task.status = "succeeded"
        task.payload = {**task.payload, "result": {
            "disposition": "wait_background",
            "delivery": {"status": "partial", "wait_groups": [[inherited, fresh]],
                         "items": [
                             {"id": "pending:" + i, "state": "blocked"} for i in (inherited, fresh)
                         ]},
        }}
        session.commit()
    for identity, origin in ((inherited, context), (fresh, child_ctx)):
        with service.database.session() as session:
            row = session.get(CodeRunRow, identity)
            row.payload = {**row.payload, "status": "succeeded"}
            session.commit()
        service.code_completed(owner, rid, identity, origin)
        pool.drain()
        if identity == inherited:
            assert len(submitted) == 1
    assert len(submitted) == 2
    assert submitted[1][-1]["parent_id"] == child["id"]
    with service.database.session() as session:
        reads = completed_run_reads(session, rid, submitted[1][-1]["id"])
        assert {r["run_id"] for r in reads} == {fresh, inherited}
