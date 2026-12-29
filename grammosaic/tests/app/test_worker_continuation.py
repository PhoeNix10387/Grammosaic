"""Synthetic Worker waits, notifications and exact stop identities."""

# ruff: noqa: F401,F811
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.store import StartTask, TaskCommand
from grammosaic.assistant.tasks.worker_continuation import after_turn
from grammosaic.assistant.tasks.workers import read, start
from grammosaic.assistant.tools.handlers.workers import WorkerRead, WorkerStart
from grammosaic.assistant.tools.types import Invocation
from grammosaic.research.background_work import pending_for_task, status_for_task, stop_for_task
from grammosaic.research.delegations import StartResearchDelegation, start_research
from grammosaic.storage.workspace import CodeRunRow, TaskRow
from tests.fixtures.workspace import clients, create

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


@pytest.fixture
def work(clients, monkeypatch, request):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    service = runtime.store.service
    owner = client.get("/api/auth/me").json()["id"]
    delegated = getattr(request, "param", None) == "delegated"
    question = (
        "Pursue the study independently until you can deliver a report."
        if delegated
        else "Inspect sources"
    )
    source = runtime.store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=research["version"],
            question=question,
        ),
    )
    submitted = []
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args))
    with service.database.session() as session:
        session.get(TaskRow, source["id"]).status = "running"
        session.commit()
    if delegated:
        start_research(
            service,
            owner,
            research["id"],
            StartResearchDelegation(operation_id=uuid4().hex),
            task_context={"task_id": source["id"], "generation": source["generation"]},
        )
        source = runtime.store.get(owner, research["id"], source["id"])
    child_id = start_worker(runtime, owner, research["id"], source, allow_computation=True)
    with service.database.session() as session:
        session.get(TaskRow, child_id).status = "running"
        session.commit()
    submitted.clear()
    return runtime, service, owner, research["id"], source, child_id, submitted


def start_worker(runtime, owner, research, parent, *, allow_computation=False):
    ctx = Invocation(
        owner, research, parent["input"], task_id=parent["id"], task_generation=parent["generation"]
    )
    return start(
        runtime,
        ctx,
        WorkerStart(
            operation_id=uuid4().hex,
            title="Read definitions",
            question="What does the measurement describe?",
            rationale="Check the definition before interpreting the measurement",
            expected_output="The definition and its source",
            allow_computation=allow_computation,
        ),
    )["id"]


def test_running_refresh_and_wait_completion_deduplicate(work):
    runtime, service, owner, research, parent, child, submitted = work
    assert (
        pending_for_task(service, owner, research, parent["id"], parent["generation"])[0]["kind"]
        == "worker"
    )
    ctx = Invocation(owner, research, parent["input"], task_id=parent["id"], task_generation=1)
    assert read(runtime, ctx, WorkerRead(worker_id=child))["status"] == "running"
    assert not runtime.store.get(owner, research, child).get("worker_consumed_by")
    with service.database.session() as session:
        row = session.get(TaskRow, child)
        row.status = "failed"
        row.payload = {**row.payload, "error": "Partial source scan saved"}
        session.commit()
    after_turn(runtime, owner, research, child, 1)
    assert not submitted
    assert (
        status_for_task(service, owner, research, parent["id"], parent["generation"])[0]["read"][
            "tool"
        ]
        == "research.worker.read"
    )
    with service.database.session() as session:
        row = session.get(TaskRow, parent["id"])
        row.status = "succeeded"
        row.payload = {**row.payload, "result": {"disposition": "wait_background"}}
        session.commit()
    after_turn(runtime, owner, research, parent["id"], parent["generation"])
    after_turn(runtime, owner, research, child, 1)
    assert len(submitted) == 1
    assert submitted[0][-1]["parent_id"] == parent["id"]
    assert (
        runtime.store.get(owner, research, child)["worker_completion_task_id"]
        == submitted[0][-1]["id"]
    )


def test_stop_cascades_worker_and_code_without_resurrection(work):
    runtime, service, owner, research, parent, child, submitted = work
    code_id = uuid4().hex
    with service.database.session() as session:
        session.add(
            CodeRunRow(
                id=code_id,
                research_id=research,
                operation_id=code_id,
                payload={
                    "status": "running",
                    "background": True,
                    "task_context": {"task_id": child, "generation": 1},
                },
            )
        )
        record = service.owned(session, owner, research)
        stop_for_task(session, service, record, parent["id"], parent["generation"])
        source = session.get(TaskRow, parent["id"])
        source.status = "stopped"
        source.generation += 1
        session.commit()
        assert session.get(TaskRow, child).status == "stopped"
        assert session.get(CodeRunRow, code_id).payload["status"] == "stopped"
    after_turn(runtime, owner, research, child, 1)
    assert not submitted


def test_readability_completion_keeps_document_and_actionable_feedback(work):
    runtime, service, owner, research, parent, child, submitted = work
    reference = {"kind": "report", "report_id": "saved-reader-version"}
    output = {
        "summary": "The comparison needs a unit explanation.",
        "actual_read_scope": ["Saved body and figure captions"],
        "findings": ["The result remains uncertain."],
        "requests": ["Explain what the plotted difference compares before its interval."],
        "limitations": ["No geometry check was performed."],
        "evidence_refs": [],
    }
    with service.database.session() as session:
        row = session.get(TaskRow, child)
        row.status = "succeeded"
        row.payload = {
            **row.payload,
            "worker": {**row.payload["worker"], "purpose": "readability"},
            "references": [
                {"kind": "report", "request": reference, "value": {"id": "saved-reader-version"}}
            ],
            "result": {"disposition": "answer", "worker_output": output},
        }
        source = session.get(TaskRow, parent["id"])
        source.status = "succeeded"
        source.payload = {**source.payload, "result": {"disposition": "wait_background"}}
        session.commit()
    after_turn(runtime, owner, research, child, 1)
    assert len(submitted) == 1
    continuation = submitted[0][-1]
    assert '"purpose": "readability"' in continuation["question"]
    assert "saved-reader-version" in continuation["question"]
    assert output["requests"][0] not in continuation["question"]  # one actual output reader
    with service.database.session() as session:
        session.get(TaskRow, continuation["id"]).status = "running"
        session.commit()
    ctx = Invocation(
        owner, research, continuation["input"], task_id=continuation["id"], task_generation=1
    )
    feedback = read(runtime, ctx, WorkerRead(worker_id=child))
    assert feedback["purpose"] == "readability"
    assert feedback["references"] == [reference]
    assert feedback["worker_output"] == output
    after_turn(runtime, owner, research, child, 1)
    assert len(submitted) == 1


def test_changed_parent_generation_does_not_deliver(work):
    runtime, service, owner, research, parent, child, submitted = work
    with service.database.session() as session:
        row = session.get(TaskRow, parent["id"])
        row.status = "succeeded"
        row.generation += 1
        row.payload = {**row.payload, "result": {"disposition": "wait_background"}}
        session.get(TaskRow, child).status = "succeeded"
        session.commit()
    after_turn(runtime, owner, research, child, 1)
    assert not submitted


def test_worker_code_wait_continues_worker_then_notifies_parent(work):
    from grammosaic.assistant.tasks.code_continuation import _deliver
    from grammosaic.assistant.tasks.context import bounded_worker_context

    runtime, service, owner, research, parent, child, submitted = work
    code_id, later_code_id = uuid4().hex, uuid4().hex
    with service.database.session() as session:
        source = session.get(TaskRow, child)
        assert source.payload["user_message_event_id"] is None
        assert not source.payload.get("delegated_request")
        source.status = "succeeded"
        source.payload = {
            **source.payload,
            "result": {
                "disposition": "wait_background",
                "delivery": {
                    "items": [
                        {"id": "pending:" + identity, "state": "blocked"}
                        for identity in (code_id, later_code_id)
                    ]
                },
            },
        }
        for identity, status in [(code_id, "succeeded"), (later_code_id, "running")]:
            session.add(
                CodeRunRow(
                    id=identity,
                    research_id=research,
                    operation_id=identity,
                    payload={
                        "status": status,
                        "background": True,
                        "created_at": "2026-01-01",
                        "task_context": {"task_id": child, "generation": 1},
                    },
                )
            )
        session.commit()
    assert pending_for_task(service, owner, research, parent["id"], parent["generation"])
    with service.database.session() as session:
        main = session.get(TaskRow, parent["id"])
        main.status = "succeeded"
        main.payload = {**main.payload, "result": {"disposition": "wait_background"}}
        session.commit()
    after_turn(runtime, owner, research, child, 1)
    assert not submitted
    _deliver(runtime, owner, research, {"task_id": child, "generation": 1}, code_id)
    assert len(submitted) == 1
    resumed = submitted[0][-1]
    assert resumed["worker"]["parent_task_id"] == parent["id"]
    assert resumed["worker"]["allow_computation"]
    assert not resumed.get("delegated_request")
    with service.database.session() as session:
        row = session.get(TaskRow, resumed["id"])
        ctx = Invocation(owner, research, resumed["input"])
        frame = bounded_worker_context(
            ctx, {**resumed, "session_context": row.payload["session_context"]}
        )
        assert frame["current_request"]["text"] == resumed["worker"]["question"]
        assert f"run_id={code_id}; status=succeeded" in frame["background_completion"]
        row.status = "succeeded"
        row.payload = {**row.payload, "result": {"disposition": "wait_background", "delivery": {
            "items": [{"id": "pending:" + later_code_id, "state": "blocked"}]
        }}}
        later = session.get(CodeRunRow, later_code_id)
        later.payload = {**later.payload, "status": "succeeded"}
        session.commit()
    _deliver(runtime, owner, research, {"task_id": child, "generation": 1}, later_code_id)
    assert len(submitted) == 2
    latest = submitted[-1][-1]
    assert latest["parent_id"] == resumed["id"]
    assert latest["worker"] == resumed["worker"]
    assert later_code_id in latest["question"] and code_id not in latest["question"]
    with service.database.session() as session:
        row = session.get(TaskRow, latest["id"])
        row.status = "succeeded"
        row.payload = {**row.payload, "result": {"disposition": "answer"}}
        session.commit()
    _deliver(runtime, owner, research, {"task_id": child, "generation": 1}, code_id)
    assert len(submitted) == 2
    after_turn(runtime, owner, research, latest["id"], latest["generation"])
    assert len(submitted) == 3
    assert submitted[-1][-1]["parent_id"] == parent["id"]
    assert latest["id"] in submitted[-1][-1]["question"]


@pytest.mark.parametrize("stop", [False, True])
def test_second_worker_completion_follows_latest_turn_and_respects_stop(work, stop):
    runtime, service, owner, research, parent, first, submitted = work
    second = start_worker(runtime, owner, research, parent)
    submitted.clear()
    with service.database.session() as session:
        source = session.get(TaskRow, parent["id"])
        source.status = "succeeded"
        source.payload = {**source.payload, "result": {"disposition": "wait_background"}}
        session.get(TaskRow, first).status = "succeeded"
        session.get(TaskRow, second).status = "running"
        session.commit()
    after_turn(runtime, owner, research, first, 1)
    assert len(submitted) == 1
    resumed = submitted[0][-1]
    if stop:
        runtime.store.command(
            owner,
            research,
            "stop",
            TaskCommand(operation_id=uuid4().hex, expected_version=resumed["version"]),
            resumed["id"],
        )
        assert runtime.store.get(owner, research, second)["status"] == "stopped"
    else:
        with service.database.session() as session:
            row = session.get(TaskRow, resumed["id"])
            row.status = "succeeded"
            row.payload = {**row.payload, "result": {"disposition": "wait_background"}}
            session.get(TaskRow, second).status = "succeeded"
            session.commit()
    after_turn(runtime, owner, research, second, 1)
    assert len(submitted) == (1 if stop else 2)
    if not stop:
        assert submitted[-1][-1]["parent_id"] == resumed["id"]


def test_explicit_continue_after_stop_starts_a_new_background_line(work):
    from grammosaic.assistant.tasks.code_continuation import _deliver

    runtime, service, owner, research, parent, first, submitted = work
    old_worker = start_worker(runtime, owner, research, parent)
    old_code = uuid4().hex
    original_turn = {"task_id": parent["id"], "generation": parent["generation"]}
    submitted.clear()
    with service.database.session() as session:
        row = session.get(TaskRow, parent["id"])
        row.status = "succeeded"
        row.payload = {**row.payload, "result": {"disposition": "wait_background"}}
        session.get(TaskRow, first).status = "succeeded"
        session.commit()
    after_turn(runtime, owner, research, first, 1)
    assert len(submitted) == 1
    resumed = submitted[0][-1]
    with service.database.session() as session:
        # The original work completed before Stop, while its notice was deferred.
        session.get(TaskRow, old_worker).status = "succeeded"
        session.add(
            CodeRunRow(
                id=old_code,
                research_id=research,
                operation_id=old_code,
                payload={
                    "status": "succeeded",
                    "background": True,
                    "created_at": "2026-01-01",
                    "task_context": original_turn,
                },
            )
        )
        session.commit()
    stopped = runtime.store.command(
        owner,
        research,
        "stop",
        TaskCommand(operation_id=uuid4().hex, expected_version=resumed["version"]),
        resumed["id"],
    )
    reopened = runtime.store.command(
        owner,
        research,
        "continue",
        TaskCommand(operation_id=uuid4().hex, expected_version=stopped["version"]),
        resumed["id"],
    )
    assert reopened["id"] == resumed["id"] and reopened["generation"] > resumed["generation"]
    with service.database.session() as session:
        session.get(TaskRow, reopened["id"]).status = "running"
        session.commit()
    new_worker = start_worker(runtime, owner, research, reopened)
    work_now = status_for_task(service, owner, research, reopened["id"], reopened["generation"])
    assert [item["id"] for item in work_now] == [new_worker]
    submitted.clear()
    with service.database.session() as session:
        row = session.get(TaskRow, reopened["id"])
        row.status = "succeeded"
        row.payload = {**row.payload, "result": {"disposition": "wait_background"}}
        session.get(TaskRow, new_worker).status = "succeeded"
        session.commit()
    _deliver(runtime, owner, research, original_turn, old_code)
    assert not submitted
    after_turn(runtime, owner, research, old_worker, 1)
    assert len(submitted) == 1
    child = submitted[0][-1]
    assert child["parent_id"] == reopened["id"]
    assert new_worker in child["question"] and old_worker not in child["question"]
    with service.database.session() as session:
        assert session.get(TaskRow, child["id"]).payload["background_from"] == {
            "task_id": reopened["id"],
            "generation": reopened["generation"],
        }


def test_runtime_parent_wait_worker_result_and_main_resume(work, monkeypatch):
    runtime, service, owner, research, parent, child, submitted = work
    turns = []

    async def synthetic_assist(tools, ctx, row, emit):
        turns.append(row["id"])
        if row.get("worker"):
            return {
                "text": "Definition does not fit",
                "disposition": "answer",
                "worker_output": {
                    "summary": "Definition does not fit",
                    "findings": ["A contrary definition was found"],
                },
            }
        if row["id"] == parent["id"]:
            assert pending_for_task(service, owner, research, row["id"], row["generation"])
            return {
                "text": "Independent work done; waiting for definition check",
                "disposition": "wait_background",
            }
        return {"text": "Integrated the contrary definition", "disposition": "answer"}

    monkeypatch.setattr(runtime, "_assist", synthetic_assist)
    runtime._execute(owner, research, runtime.store.get(owner, research, parent["id"]))
    assert runtime.store.get(owner, research, parent["id"])["status"] == "succeeded"
    assert not submitted
    runtime._execute(owner, research, runtime.store.get(owner, research, child))
    assert len(submitted) == 1
    resumed = submitted[0][-1]
    assert not resumed.get("worker")
    runtime._execute(owner, research, resumed)
    saved = runtime.store.get(owner, research, resumed["id"])
    assert saved["status"] == "succeeded", saved.get("error")
    assert saved["result"]["text"] == "Integrated the contrary definition"
    assert turns == [parent["id"], child, resumed["id"]]


def test_read_completion_before_later_wait_does_not_wake(work):
    runtime, service, owner, research, parent, child, submitted = work
    with service.database.session() as session:
        row = session.get(TaskRow, parent["id"])
        row.status = "succeeded"
        row.payload = {**row.payload, "result": {"disposition": "wait_background"}}
        worker = session.get(TaskRow, child)
        worker.status = "succeeded"
        worker.payload = {
            **worker.payload,
            "worker_consumed_by": {"task_id": parent["id"], "generation": parent["generation"]},
        }
        session.commit()
    after_turn(runtime, owner, research, child, 1)
    assert not submitted
    assert runtime.store.get(owner, research, child)["worker_consumed_by"] == {
        "task_id": parent["id"],
        "generation": parent["generation"],
    }


@pytest.mark.parametrize("work", ["delegated"], indirect=True)
@pytest.mark.parametrize("read_successfully", [False, True])
def test_delegated_read_survives_coordinator_transport_retry(work, read_successfully):
    from grammosaic.research.delegations import find

    runtime, service, owner, research, parent, child, submitted = work
    assert runtime.store.write(child, 1, "result", {"disposition": "answer"}, status="succeeded")
    if read_successfully:
        ctx = Invocation(owner, research, parent["input"], task_id=parent["id"], task_generation=1)
        assert read(runtime, ctx, WorkerRead(worker_id=child))["status"] == "succeeded"
    assert runtime.store.write(
        parent["id"], 1, "result", {"disposition": "wait_background"}, status="succeeded"
    )
    with service.database.session() as session:
        record = service.owned(session, owner, research)
        delegated = find(record, parent["delegation_id"])
        resumed_id = service.actions._continue(
            session,
            record,
            session.get(TaskRow, parent["id"]),
            owner,
            "An independent background computation has completed.",
            resources=parent["resources"],
            delegation=delegated,
            continuation_reason="background_work",
        )
        session.commit()
    assert runtime.store.write(resumed_id, 1, "progress", {}, status="running")
    ctx = Invocation(owner, research, parent["input"], task_id=resumed_id, task_generation=1)
    assert read(runtime, ctx, WorkerRead(worker_id=child))["status"] == "succeeded"
    assert runtime.store.get(owner, research, child)["worker_consumed_by"] == {
        "task_id": parent["id"] if read_successfully else resumed_id,
        "generation": 1,
    }
    assert runtime.store.write(
        resumed_id, 1, "error", {"message": "Transport failed"}, status="failed"
    )
    resumed = runtime.store.command(
        owner,
        research,
        "continue",
        TaskCommand(
            operation_id=uuid4().hex,
            expected_version=runtime.store.get(owner, research, resumed_id)["version"],
        ),
        resumed_id,
    )
    generation = resumed["generation"]
    assert generation == 2
    assert runtime.store.write(resumed_id, generation, "progress", {}, status="running")
    new_worker = start_worker(runtime, owner, research, resumed)
    submitted.clear()
    assert runtime.store.write(
        resumed_id, generation, "result", {"disposition": "wait_background"}, status="succeeded"
    )
    after_turn(runtime, owner, research, resumed_id, generation)
    if not read_successfully:
        assert len(submitted) == 1 and child in submitted[0][-1]["question"]
        assert new_worker not in submitted[0][-1]["question"]
        return
    assert not submitted
    assert runtime.store.write(
        new_worker, 1, "result", {"disposition": "answer"}, status="succeeded"
    )
    after_turn(runtime, owner, research, new_worker, 1)
    assert len(submitted) == 1 and new_worker in submitted[0][-1]["question"]
    assert child not in submitted[0][-1]["question"]


@pytest.mark.parametrize("work", ["delegated"], indirect=True)
def test_unrelated_read_keeps_worker_completion_pending_for_its_delegation(work):
    runtime, service, owner, research, parent, child, submitted = work
    assert runtime.store.write(child, 1, "result", {"disposition": "answer"}, status="succeeded")
    independent = runtime.store.command(
        owner,
        research,
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=service.get(owner, research)["version"],
            question="A separate discussion",
        ),
    )
    ctx = Invocation(
        owner, research, independent["input"], task_id=independent["id"], task_generation=1
    )
    assert read(runtime, ctx, WorkerRead(worker_id=child))["status"] == "succeeded"
    assert not runtime.store.get(owner, research, child).get("worker_consumed_by")
    assert runtime.store.write(
        independent["id"], 1, "result", {"disposition": "answer"}, status="succeeded"
    )
    assert runtime.store.write(
        parent["id"], 1, "result", {"disposition": "wait_background"}, status="succeeded"
    )
    after_turn(runtime, owner, research, parent["id"], 1)
    assert len(submitted) == 1 and child in submitted[0][-1]["question"]
    assert submitted[0][-1]["parent_id"] == parent["id"]


def test_retry_delivers_new_worker_generation_after_failed_output_was_read(work):
    runtime, service, owner, research, parent, child, submitted = work
    assert runtime.store.write(child, 1, "error", {"message": "Interrupted read"}, status="failed")
    assert runtime.store.write(
        parent["id"], 1, "result", {"disposition": "wait_background"}, status="succeeded"
    )
    after_turn(runtime, owner, research, child, 1)
    assert len(submitted) == 1
    resumed = submitted[0][-1]
    assert runtime.store.write(resumed["id"], 1, "progress", {}, status="running")
    ctx = Invocation(owner, research, parent["input"], task_id=resumed["id"], task_generation=1)
    assert read(runtime, ctx, WorkerRead(worker_id=child))["status"] == "failed"
    worker = runtime.store.get(owner, research, child)
    assert worker["worker_completion_task_id"] == resumed["id"] and worker["worker_consumed_by"]
    retried = runtime.store.command(
        owner,
        research,
        "continue",
        TaskCommand(operation_id=uuid4().hex, expected_version=worker["version"]),
        child,
    )
    assert not retried["worker_completion_task_id"] and not retried["worker_consumed_by"]
    assert runtime.store.write(
        resumed["id"], 1, "result", {"disposition": "wait_background"}, status="succeeded"
    )
    assert runtime.store.write(
        child, retried["generation"], "result", {"disposition": "answer"}, status="succeeded"
    )
    after_turn(runtime, owner, research, child, retried["generation"])
    assert len(submitted) == 2
    completion = submitted[-1][-1]
    assert completion["parent_id"] == resumed["id"]
    assert child in completion["question"] and '"generation": 2' in completion["question"]


def test_original_worker_handle_points_to_and_stops_its_continuation(work):
    from types import SimpleNamespace

    from grammosaic.assistant.tasks.workers import read, stop
    from grammosaic.assistant.tools.handlers.workers import WorkerStop
    from grammosaic.assistant.tools.types import Invocation

    runtime, service, owner, research, parent, child, submitted = work
    continued = uuid4().hex
    with service.database.session() as session:
        row = session.get(TaskRow, child)
        successor = TaskRow(
            id=continued,
            research_id=research,
            generation=1,
            kind=row.kind,
            version=1,
            status="running",
            payload={**row.payload, "parent_id": child},
        )
        session.add(successor)
        row.status = "succeeded"
        row.payload = {
            **row.payload,
            "result": {"disposition": "wait_background"},
            "worker_continuation_task_id": continued,
        }
        session.commit()
    ctx = Invocation(
        owner, research, parent["input"], task_id=parent["id"], task_generation=parent["generation"]
    )
    result = read(runtime, ctx, SimpleNamespace(worker_id=child))
    assert runtime.store.get(owner, research, child)["worker_continuation_task_id"] == continued
    assert result["continuation_read"]["arguments"] == {"worker_id": continued}
    stopped = stop(runtime, ctx, WorkerStop(operation_id=uuid4().hex, worker_id=child))
    assert stopped["id"] == continued and stopped["status"] == "stopped"
    assert not pending_for_task(service, owner, research, parent["id"], parent["generation"])
    assert runtime.store.get(owner, research, child)["result"]["disposition"] == "wait_background"


@pytest.mark.parametrize("concerns,expected", [([], 0), ([{"question": "Does sparse coverage change the conclusion?"}], 1)])
def test_late_review_of_delivered_answer_returns_once_when_consequential(work, concerns, expected):
    runtime, service, owner, research, parent, child, submitted = work
    with service.database.session() as session:
        author = session.get(TaskRow, parent["id"])
        author.status = "succeeded"
        author.payload = {**author.payload, "result": {"disposition": "deliver", "text": "First interpretation"}}
        reviewer = session.get(TaskRow, child)
        reviewer.status = "succeeded"
        reviewer.payload = {**reviewer.payload, "worker": {**reviewer.payload["worker"], "review": {"subject": "science"}},
                            "result": {"disposition": "answer", "worker_output": {"review_concerns": concerns}}}
        session.commit()
    after_turn(runtime, owner, research, child, 1)
    after_turn(runtime, owner, research, child, 1)
    assert len(submitted) == expected
    if expected:
        update = submitted[0][-1]
        assert update["parent_id"] == parent["id"] and child in update["question"]
        with service.database.session() as session:
            assert session.get(TaskRow, update["id"]).payload["interpretation_review_id"] == child
            assert session.get(TaskRow, parent["id"]).payload["result"]["text"] == "First interpretation"
