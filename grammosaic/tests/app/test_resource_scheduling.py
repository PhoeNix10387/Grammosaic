"""Admission is by study and resource, independent of the timing of model answers."""

import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from grammosaic.assistant.tasks.runtime import RESEARCH_TASK_WORKERS
from grammosaic.platform.study_queue import StudyQueue
from grammosaic.research import code, code_scheduling
from grammosaic.research.code_scheduling import CalculationScheduler, cancel_after_commit
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def test_busy_study_rejoins_tail_and_cancelled_turns_never_execute():
    ready, release = threading.Event(), threading.Event()
    queue = StudyQueue(1, "test-study")
    seen = []

    def held():
        ready.set()
        assert release.wait(10)

    def failed():
        seen.append("A2")
        raise ArithmeticError

    try:
        first = queue.submit("a", held)
        assert ready.wait(5)
        assert queue.submit("a", seen.append, "cancelled").cancel()
        second = queue.submit("a", failed)
        last = queue.submit("a", seen.append, "A3")
        other = queue.submit("b", seen.append, "B")
        release.set()
        first.result(5)
        with pytest.raises(ArithmeticError):
            second.result(5)
        other.result(5)
        last.result(5)
        assert seen == ["B", "A2", "A3"]
    finally:
        release.set()
        queue.shutdown()


def test_shutdown_returns_unstarted_jobs_to_their_owner():
    queue = StudyQueue(1, "test-study")
    ready, release = threading.Event(), threading.Event()

    def held():
        ready.set()
        return release.wait(10)

    try:
        active = queue.submit("a", held)
        assert ready.wait(5)
        same = queue.submit("a", pytest.fail, "same study")
        other = queue.submit("b", pytest.fail, "other study")
        queue.shutdown(wait=False)
        assert same.cancelled() and other.cancelled()
        with pytest.raises(RuntimeError):
            queue.submit("c", pytest.fail)
    finally:
        release.set()
        queue.shutdown()
    assert active.result()


@pytest.mark.parametrize("expected", ["failed", "stopped", "succeeded"])
def test_task_failure_receipt_survives_an_outage_without_repeating_work(
    clients, monkeypatch, caplog, expected
):
    from grammosaic.assistant.tasks.store import StartTask, TaskCommand

    client, _, _ = clients
    runtime = client.app.state.assistant
    study = create(client)
    owner = client.get("/api/auth/me").json()["id"]
    rid = study["id"]
    row = runtime.store.command(
        owner, rid, "start", StartTask(**op(expected_version=study["version"], question="A"))
    )
    calls, deferred = [], []
    runtime.store.service.completion_retry = SimpleNamespace(defer=lambda *a: deferred.append(a))
    write = runtime.store.write

    def interrupted(*args):
        calls.append(1)
        raise ValueError("private question")

    def unavailable(*args, **kwargs):
        raise OSError("private storage path")

    monkeypatch.setattr(runtime, "_work", interrupted)
    monkeypatch.setattr(runtime.store, "write", unavailable)
    try:
        runtime.submit(owner, rid, row)
        # The next turn waits for completion callbacks, including the error handler.
        runtime.turns.submit(rid, lambda: None).result(5)
        assert row["id"] in caplog.text and "OSError" in caplog.text
        assert "private" not in caplog.text
        assert not runtime.active
        assert len(deferred) == 1
        _, reconcile, *args = deferred[0]
        with pytest.raises(OSError):
            reconcile(*args)
        runtime.submit(owner, rid, row)
        runtime.turns.submit(rid, lambda: None).result(5)
        assert calls == [1]
        monkeypatch.setattr(runtime.store, "write", write)
        if expected == "stopped":
            runtime.store.command(
                owner, rid, "stop", TaskCommand(**op(expected_version=row["version"])), row["id"]
            )
        if expected == "succeeded":
            assert write(row["id"], row["generation"], "result", {}, status="succeeded")
        reconcile(*args)
        reconcile(*args)
        current = runtime.store.get(owner, rid, row["id"])
        assert current["status"] == expected
        assert current["generation"] == row["generation"] + int(expected == "stopped")
        assert "private" not in str(current)
        assert calls == [1]
    finally:
        runtime.close()


def test_retrieval_warmup_does_not_occupy_an_assistant_position(clients, monkeypatch):
    client, _, _ = clients
    runtime = client.app.state.assistant
    ready, release = threading.Event(), threading.Event()
    all_studies = threading.Barrier(RESEARCH_TASK_WORKERS + 1, timeout=8)

    def warmup():
        ready.set()
        assert release.wait(15)

    monkeypatch.setattr(runtime.retrieval, "warmup", warmup)
    try:
        pending = runtime.start_retrieval_warmup()
        assert ready.wait(5)
        jobs = [
            runtime.turns.submit(str(index), all_studies.wait)
            for index in range(RESEARCH_TASK_WORKERS)
        ]
        all_studies.wait()
        assert runtime.gpu.locked() and not pending.done()
        for job in jobs:
            job.result(5)
    finally:
        release.set()
        runtime.close()


def test_followups_do_not_occupy_other_study_slots(clients, monkeypatch):
    a, b, _ = clients
    runtime = a.app.state.assistant
    seen = []
    ready, release, started_b = threading.Event(), threading.Event(), threading.Event()

    def work(owner, rid, row):
        key = row["id"], row["generation"]
        if not runtime.store.write(*key, "progress", {}, status="running"):
            return
        name = row["question"]
        seen.append(name)
        if name == "A":
            ready.set()
            assert release.wait(15)
        if name == "B":
            started_b.set()
        runtime.store.write(*key, "result", {"text": "done"}, status="succeeded")

    def post(client, rid, question):
        path = f"/api/researches/{rid}"
        version = client.get(path).json()["version"]
        res = client.post(path + "/tasks", json=op(expected_version=version, question=question))
        assert res.status_code == 202
        return res.json()

    monkeypatch.setattr(runtime, "_work", work)
    try:
        study_a, study_b = create(a)["id"], create(b)["id"]
        original = post(a, study_a, "A")
        assert ready.wait(5)
        for number in range(3):
            row = post(a, study_a, f"A{number}")
            assert row["interrupted_work"]["task_id"] == original["id"]
        post(b, study_b, "B")
        assert started_b.wait(5)
        assert seen == ["A", "B"]
        with runtime.lock:
            waiting = list(runtime.active.values())
        release.set()
        for future in waiting:
            future.result(10)
        assert seen == ["A", "B", "A0", "A1", "A2"]
    finally:
        release.set()
        runtime.close()


@pytest.mark.parametrize("slots", [1, 2])
@pytest.mark.parametrize("background,assessment", [(True, None), (False, {}), (False, None)])
def test_short_calculations_can_pass_a_long_run_when_capacity_allows(slots, background, assessment):
    scheduler = CalculationScheduler(slots)
    ready, release = threading.Event(), threading.Event()
    long_run = SimpleNamespace(
        id="1", research_id="a", background=background, assessment=assessment
    )
    short_run = SimpleNamespace(id="2", research_id="b", background=False, assessment=None)

    def held():
        ready.set()
        return release.wait(10)

    try:
        first = scheduler.submit_run(long_run, held)
        assert ready.wait(5)
        second = scheduler.submit_run(short_run, int, "42")
        if slots == 2:
            assert second.result(5) == 42
        else:
            assert not second.running() and not second.done()
        release.set()
        assert first.result(5)
        assert second.result(5) == 42
    finally:
        release.set()
        scheduler.shutdown()


@pytest.mark.parametrize("interrupt", ["stop", "service_exit"])
def test_stop_unblocks_a_queued_interactive_run_without_waiting_for_a_worker(
    clients, monkeypatch, interrupt,
):
    client, _, _ = clients
    service = client.app.state.research
    scheduler = service.numerical_executor
    scope = service, client.get("/api/auth/me").json()["id"], create(client)["id"]
    release, queued = threading.Event(), threading.Event()
    original = scheduler.submit_run

    def observe(*args):
        future = original(*args)
        queued.set()
        return future

    monkeypatch.setattr(scheduler, "submit_run", observe)
    cmd = code.CodeCommand(**op(
        language="python", title="排队时停止", code="print(42)", timeout_seconds=30,
    ))
    with ThreadPoolExecutor(1) as caller:
        try:
            gates = [
                original(
                    SimpleNamespace(
                        id=str(i), research_id="another-study", background=False, assessment=None,
                    ),
                    release.wait, 20,
                )
                for i in range(scheduler.slots)
            ]
            result = caller.submit(code.execute, *scope, cmd)
            assert queued.wait(10)
            run, = code.list_runs(*scope)
            assert run.status == "queued" and run.queued_at and not run.started_at
            if interrupt == "stop":
                assert code.stop(*scope, run.id).status == "stopped"
            else:
                code.recover(service)
            saved = result.result(5)
            assert saved.status == "stopped" and not saved.started_at and saved.finished_at
            assert saved.interrupted_at == ("queued" if interrupt == "service_exit" else None)
            assert all(not gate.done() for gate in gates)
        finally:
            release.set()
            scheduler.shutdown()


def test_unrelated_commit_cannot_cancel_a_run_after_rollback(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.research
    stopped = []
    monkeypatch.setattr(service.numerical_executor, "cancel_pending", stopped.append)
    with service.database.session() as session:
        session.begin()
        cancel_after_commit(session, service, SimpleNamespace(id="a", payload={"status": "queued"}))
        session.rollback()
        session.begin()
        cancel_after_commit(session, service, SimpleNamespace(id="b", payload={"status": "queued"}))
        assert stopped == []
        session.commit()
    assert stopped == ["b"]


def test_parallel_study_fair_admission_and_interactive_reserve(monkeypatch):
    monkeypatch.setattr(code_scheduling, "_headroom", lambda slots: slots)
    scheduler = CalculationScheduler(4)
    release = [threading.Event() for _ in range(4)]
    started = threading.Barrier(4, timeout=8)
    seen = []

    def submit(name, fn, *args, interactive=False):
        return scheduler.submit_run(
            SimpleNamespace(
                id=name, research_id=name[0], background=not interactive, assessment=None,
            ),
            fn, *args,
        )

    def hold(index):
        started.wait()
        assert release[index].wait(10)

    def take_place(name):
        seen.append(name)
        return name

    try:
        first = [submit(f"a{i}", hold, i) for i in range(3)]
        started.wait()
        same = submit("a3", take_place, "a")
        b = submit("b0", take_place, "b")
        c = submit("c0", take_place, "c")
        assert submit("q", str, "readable", interactive=True).result(2) == "readable"
        assert not seen
        release[0].set()
        for future in (b, c, same):
            future.result(5)
        assert seen == ["b", "c", "a"]
    finally:
        for event in release:
            event.set()
        scheduler.shutdown()
    assert all(future.result() is None for future in first)


def test_released_diagnostics_precede_other_fits_using_an_existing_table(monkeypatch):
    """All scripts read an artifact. Only the check waited on this producer."""
    monkeypatch.setattr(code_scheduling, "_headroom", lambda slots: slots)
    scheduler = CalculationScheduler(2)
    release = threading.Event()
    seen = []

    def run(identity, *upstream):
        return SimpleNamespace(
            id=identity, research_id="one", background=True, assessment=None,
            files=[SimpleNamespace(kind="artifact")], dependency_ids=upstream,
            timing=SimpleNamespace(),
        )

    try:
        first = scheduler.submit_run(run("fit"), release.wait, 10)
        second = scheduler.submit_run(run("other-fit"), seen.append, "other-fit")
        check = scheduler.submit_run(run("diagnostic", "fit"), seen.append, "diagnostic")
        assert scheduler.waiting_for("diagnostic") == ["fit"]
        scheduler.registered("fit")
        assert not scheduler.waiting_for("diagnostic")
        release.set()
        assert first.result(5)
        check.result(5)
        second.result(5)
        assert seen == ["diagnostic", "other-fit"]
    finally:
        release.set()
        scheduler.shutdown()


def test_handoff_retains_process_and_reserves_next_slot_for_foreground(monkeypatch):
    monkeypatch.setattr(code_scheduling, "_headroom", lambda slots: slots)
    scheduler = CalculationScheduler(2)
    release = threading.Event()

    def run(key, background):
        return SimpleNamespace(id=key, research_id="r", background=background, assessment=None)

    try:
        first = scheduler.submit_run(run("first", False), release.wait, 10)
        signal = scheduler.stop_signal("first")
        assert first.running() and signal is not None
        scheduler.hand_off("first")
        queued = scheduler.submit_run(run("long", True), str, "second")
        check = scheduler.submit_run(run("check", False), str, "diagnostic")
        assert check.result(3) == "diagnostic"
        assert not queued.running() and not queued.done()
        assert signal is scheduler.stop_signal("first") and not signal.is_set()
        release.set()
        assert first.result(5) and queued.result(5) == "second"
    finally:
        release.set()
        scheduler.shutdown()


def test_pressure_defers_new_work_without_stopping_an_existing_run(monkeypatch):
    monkeypatch.setattr(code_scheduling, "_headroom", lambda slots: 1)
    scheduler = CalculationScheduler(4)
    release = threading.Event()
    try:
        def run(key):
            return SimpleNamespace(id=key, research_id="r", background=True, assessment=None)

        primary = scheduler.submit_run(run("first"), release.wait, 10)
        next_job = scheduler.submit_run(run("next"), int, 1)
        assert primary.running() and not next_job.running()
        monkeypatch.setattr(code_scheduling, "_headroom", lambda slots: 4)
        assert next_job.result(5) == 1
        assert not primary.done()
    finally:
        release.set()
        scheduler.shutdown()
