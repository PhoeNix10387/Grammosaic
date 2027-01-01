"""Job delivery across process recovery, branch changes and late model receipts."""

from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.code_continuation import (
    after_turn,
    completed_run_reads,
    recover_deliveries,
    recovery_reads,
)
from grammosaic.assistant.tasks.store import TaskCommand
from grammosaic.research import background_work, code
from grammosaic.research.code import read_run
from grammosaic.storage.workspace import CodeRunRow, TaskRow
from tests.fixtures.assistant.job_delivery import continuation as continuation
from tests.fixtures.assistant.job_delivery import research_scope
from tests.fixtures.assistant.native import current_frame, response
from tests.fixtures.workspace import clients as clients


@pytest.mark.parametrize("delegated", [False, True])
@pytest.mark.parametrize("restart", [False, True])
def test_second_result_after_notice_commit_joins_the_same_first_read(
    continuation, delegated, restart,
):
    """A second exit can be saved after notification and before its first request."""
    runtime, service, owner, study, source, context, pool, submitted, status, run = continuation
    rid = study["id"]
    if delegated:
        context["delegation_id"] = research_scope(continuation)["id"]
    first, second = run(), run("running")
    status("succeeded")
    service.code_completed(owner, rid, first, context)
    pool.drain()
    [(who, where, notice)] = submitted
    assert (who, where) == (owner, rid)
    child = notice["id"]
    submitted.clear()
    # The status and marker for the first run are durable. Simulate losing
    # the second callback, then receiving it twice after delivery has started.
    extra = run("succeeded")
    with service.database.session() as session:
        row = session.get(CodeRunRow, second)
        row.payload = {**row.payload, "status": "succeeded"}
        session.commit()
    if restart:
        assert recover_deliveries(runtime) == [(owner, rid, child)]
    assert runtime.store.write(child, 1, "progress", {}, status="running")
    with service.database.session() as session:
        reads = recovery_reads(session, session.get(TaskRow, child))
        assert {item["run_id"] for item in reads} == {first, second}
        assert session.get(CodeRunRow, second).payload["continuation_task_id"] == child
        assert session.get(CodeRunRow, extra).payload.get("continuation_task_id") != child
    assert runtime.store.write(
        child, 1, "result", {"disposition": "answer", "text": "已查过两次结果。"},
        status="succeeded",
    )
    for _ in range(2):
        service.code_completed(owner, rid, second, context)
    after_turn(runtime, owner, rid, child, 1)
    pool.drain()
    assert not submitted


@pytest.mark.parametrize("delegated", [False, True])
@pytest.mark.parametrize("before_continue", [False, True])
def test_surviving_run_preserves_original_execution_across_interrupted_turn(
    continuation, delegated, before_continue,
):
    """Process recovery happens before the unfinished assistant turn is retired."""
    runtime, service, owner, study, source, context, pool, submitted, status, run = continuation
    rid, tid, store = study["id"], source["id"], runtime.store
    if delegated:
        context["delegation_id"] = research_scope(continuation)["id"]
    status("running")
    identity = run("running")

    def finish():
        original = read_run(service, owner, rid, identity)
        original.status = "succeeded"
        saved = code._finish(service, owner, rid, original, context)
        assert saved.status == "succeeded"
        pool.drain()
        assert not submitted

    assert recover_deliveries(runtime) == []
    interrupted = store.get(owner, rid, tid)
    assert interrupted["status"] == "interrupted"
    with service.database.session() as session:
        row = session.get(CodeRunRow, identity)
        assert row.payload["task_context"] == context
        recipient = background_work.responsible_turn(row.payload)
        assert recipient["generation"] == interrupted["generation"]
    if before_continue:
        finish()
    resumed = store.command(
        owner, rid, "continue",
        TaskCommand(operation_id=uuid4().hex, expected_version=interrupted["version"]), tid,
    )
    generation = resumed["generation"]
    assert store.write(tid, generation, "progress", {}, status="running")
    work = background_work.status_for_task(service, owner, rid, tid, generation)
    assert [item["id"] for item in work] == [identity]
    if before_continue:
        with service.database.session() as session:
            reads = recovery_reads(session, session.get(TaskRow, tid))
            assert [item["run_id"] for item in reads] == [identity]
    else:
        assert work[0]["status"] == "running" and work[0]["awaiting_delivery"]
        finish()
    receipt = {
        "disposition": "wait_background",
        "delivery": {"status": "partial", "items": [
            {"id": "pending:" + identity, "state": "blocked"},
        ]},
    }
    assert store.write(tid, generation, "result", receipt, status="succeeded")
    for _ in range(2):
        service.code_completed(owner, rid, identity, context)
        after_turn(runtime, owner, rid, tid, generation)
    pool.drain()
    assert len(submitted) == 1
    with service.database.session() as session:
        row = session.get(CodeRunRow, identity)
        assert row.payload["task_context"] == context
        assert row.payload["continuation_task_id"] == submitted[0][-1]["id"]
        assert [r["run_id"] for r in completed_run_reads(
            session, rid, submitted[0][-1]["id"]
        )] == [identity]


@pytest.mark.parametrize("delegated", [False, True])
@pytest.mark.parametrize("decision", ["preview", "read", "disconnect", "lost_read"])
def test_late_sibling_needs_its_saved_result_not_a_status_or_preview(
    continuation, delegated, decision,
):
    from grammosaic.platform.model_requests import ModelResponseError

    runtime, service, owner, study, source, context, pool, submitted, status, run = continuation
    rid = study["id"]
    if delegated:
        context["delegation_id"] = research_scope(continuation)["id"]
    first, second = run(), run("running")
    status("succeeded")
    service.code_completed(owner, rid, first, context)
    pool.drain()
    [(_, _, notice)] = submitted
    submitted.clear()
    seen = []

    class Reader:
        client = None

        async def respond(self, **kwargs):
            seen.append(current_frame(kwargs["input"]))
            step = len(seen)
            if step == 1:
                # The first read of B is a live preview, with no final result.
                target = second
            elif step == 2:
                result = read_run(service, owner, rid, second)
                result.status = "succeeded"
                result.stdout = "verified second output"
                code._finish(service, owner, rid, result, context)
                target = first
            elif step == 3 and decision in {"read", "lost_read"}:
                target = second
            else:
                if step > 4:
                    raise AssertionError("Unexpected replay")
                if decision in {"disconnect", "lost_read"}:
                    raise ModelResponseError(code="provider_connection")
                return response({"step": {
                    "kind": "finish",
                    "disposition": "answer" if decision == "read" else "wait_background",
                    "text": "已核查结果。" if decision == "read" else "等待其余计算。",
                }}), {}
            return response({"step": {
                "kind": "tool", "name": "code.read", "arguments": {"run_id": target},
            }}), {}

        async def close(self):
            pass

    runtime.client_factory = Reader
    child = notice["id"]
    runtime._execute(owner, rid, notice)
    for _ in range(2):
        service.code_completed(owner, rid, second, context)
        after_turn(runtime, owner, rid, child, 1)
    pool.drain()
    read = decision in {"read", "lost_read"}
    assert len(seen) == (4 if read else 3)
    receipts = runtime.store.artifacts(owner, rid, child, reusable_tools={"code.read"})
    observations = {
        (value["status"], value["stdout"]) for item in receipts.values()
        if (value := item["data"]["value"])["id"] == second
    }
    assert observations == (
        {("running", ""), ("succeeded", "verified second output")} if read else {("running", "")}
    )
    with service.database.session() as session:
        task = session.get(TaskRow, child)
        result = session.get(CodeRunRow, second)
        assert task.status == "succeeded", task.payload.get("error")
        recipient = result.payload["continuation_task_id"]
        if decision == "read":
            assert recipient == child and not submitted
        else:
            [(_, _, follow)] = submitted
            assert recipient == follow["id"] != child
            assert follow["parent_id"] == child
            assert [r["run_id"] for r in completed_run_reads(session, rid, recipient)] == [second]


@pytest.mark.parametrize("branch", ["waiting", "rewrite"])
def test_recovered_job_can_wait_for_a_reply_but_cannot_cross_a_rewrite(continuation, branch):
    from grammosaic.assistant.tasks.replacement import replace_message
    from grammosaic.assistant.tasks.store import ReplaceUserMessage
    from grammosaic.research.user_messages import latest_research_user_event

    runtime, service, owner, study, source, context, pool, submitted, status, run = continuation
    rid, tid, store = study["id"], source["id"], runtime.store
    if branch == "waiting":
        context["delegation_id"] = research_scope(continuation)["id"]
    status("running")
    identity = run("running")
    outcome = read_run(service, owner, rid, identity)
    assert recover_deliveries(runtime) == []
    if branch == "rewrite":
        with service.database.session() as session:
            event_id = latest_research_user_event(session, rid)
        replacement, retired = replace_message(store, owner, rid, ReplaceUserMessage(
            operation_id=uuid4().hex, event_id=event_id, text="Ask another question instead.",
        ))
        assert retired == {tid}
        assert replacement["id"] != tid
    else:
        turn = store.command(owner, rid, "continue", TaskCommand(
            operation_id=uuid4().hex, expected_version=store.get(owner, rid, tid)["version"],
        ), tid)
        assert store.write(tid, turn["generation"], "progress", {}, status="running")
        assert store.write(tid, turn["generation"], "result", {
            "disposition": "wait_researcher",
            "delivery": {"status": "partial", "items": [
                {"id": "pending:" + identity, "state": "blocked"},
            ]},
        }, status="waiting_for_input")
        assert recover_deliveries(runtime) == []
        turn = store.command(owner, rid, "reply", TaskCommand(
            operation_id=uuid4().hex, expected_version=store.get(owner, rid, tid)["version"],
            reply="Retain that calculation.",
        ), tid)
        assert turn["status"] == "queued"
    outcome.status = "succeeded"
    saved = code._finish(service, owner, rid, outcome, context)
    assert saved.status == ("stopped" if branch == "rewrite" else "succeeded")
    for _ in range(2):
        service.code_completed(owner, rid, identity, context)
    pool.drain()
    assert not submitted
    with service.database.session() as session:
        row = session.get(CodeRunRow, identity)
        if branch == "rewrite":
            assert row is None
        else:
            assert row.payload["task_context"] == context
            assert row.payload["delivery_context"]["generation"] == turn["generation"]
