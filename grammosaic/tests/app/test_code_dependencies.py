"""Dependent programs are submitted once, without occupying a worker while waiting."""

import threading

import pytest

from grammosaic.research import code
from tests.fixtures.analysis_runs import wait_for_code
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


@pytest.fixture
def scope(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.research
    state = service, client.get("/api/auth/me").json()["id"], create(client)["id"]
    gates = {"A": threading.Event(), "B": threading.Event()}
    started = []
    invoke = code._invoke

    def observe(args, stdout, *rest):
        command = (code.Path(stdout.name).parent / "script").read_text()
        label = command.splitlines()[0].lstrip("#")
        started.append(label)
        if label in gates:
            assert gates[label].wait(15)
        return invoke(args, stdout, *rest)

    monkeypatch.setattr(code, "_invoke", observe)
    try:
        yield state, gates, started
    finally:
        for gate in gates.values():
            gate.set()
        service.numerical_executor.shutdown()


def producer(state, key, fail=False):
    return code.execute(
        *state,
        op(
            title=key,
            language="python",
            background=True,
            code=f"#{key}\nopen('outputs/x.txt','w').write('{key}')"
            + ("\nraise RuntimeError('error after write')" if fail else ""),
        ),
    )


def command(*sources):
    return op(
        title="Join",
        language="python",
        inputs={"label": "frozen"},
        code="""#join
import json
paths = json.load(open("files.json"))
print(json.load(open("input.json"))["label"], "".join(open(f["path"]).read() for f in paths))
open("outputs/join.txt", "w").write("done")
""",
        files=[
            dict(name=f"f{i}", kind="artifact", run_id=r.id, artifact_name="x.txt")
            for i, r in enumerate(sources)
        ],
    )


def test_join_on_two_exact_files_is_automatic_idempotent_and_ordered(scope):
    state, gates, started = scope
    a, b = producer(state, "A"), producer(state, "B")
    cmd = command(a, b)
    join = code.execute(*state, cmd)
    assert join.status == "queued" and join.background and join.auto_background
    assert state[0].numerical_executor.waiting_for(join.id) == sorted([a.id, b.id])
    pending = code.read_run(*state, join.id).progress
    assert pending.phase == "waiting_files"
    assert pending.waiting_for == sorted([a.id, b.id])
    assert code.execute(*state, cmd).id == join.id
    gates["B"].set()
    b = wait_for_code(state, b)
    assert b.status == "succeeded" and "join" not in started
    assert code.read_run(*state, join.id).resolved_files == []
    gates["A"].set()
    final = wait_for_code(state, join)
    assert final.status == "succeeded", final.error
    assert final.stdout.strip() == "frozen AB"
    assert final.timing.dependencies_ready_at >= b.timing.registered_at
    assert final.timing.dequeued_at >= final.timing.dependencies_ready_at
    assert [f.provenance["run_id"] for f in final.resolved_files] == [a.id, b.id]
    assert started.count("join") == 1
    assert code.execute(*state, cmd).id == join.id


@pytest.mark.parametrize("action", ["stop_child", "stop_parent", "fail", "missing", "cross_study"])
def test_no_unregistered_inputs_or_unrequested_restarts(scope, action):
    state, gates, started = scope
    a = producer(state, "A", fail=action == "fail")
    cmd = command(a)
    if action == "missing":
        cmd["files"][0]["artifact_name"] = "never.txt"
    if action == "cross_study":
        cmd["files"][0]["run_id"] = "not_in_this_study"
    child = code.execute(*state, cmd)
    if action in ("stop_child", "stop_parent"):
        code.stop(*state, child.id if action == "stop_child" else a.id)
    gates["A"].set()
    wait_for_code(state, a)
    final = wait_for_code(state, child)
    assert final.status == ("stopped" if action == "stop_child" else "failed")
    assert not final.started_at and not final.artifacts and "join" not in started


def test_failed_unfinished_file_is_not_an_input_after_failure_either(scope):
    state, gates, started = scope
    a = producer(state, "A", fail=True)
    gates["A"].set()
    parent = wait_for_code(state, a)
    assert parent.status == "failed"
    assert not parent.artifacts and [f.name for f in parent.recovery_files] == ["x.txt"]
    assert code.recovery_input(*state, a.id, "x.txt")[0] == b"A"
    downstream = wait_for_code(state, code.execute(*state, command(parent)))
    assert downstream.status == "failed" and not downstream.started_at
    assert "join" not in started


def test_completion_in_submit_gap_rechecks_once(scope, monkeypatch):
    state, gates, started = scope
    a = producer(state, "A")
    scheduler = state[0].numerical_executor
    submit = scheduler.submit_run

    def race(*args):
        gates["A"].set()
        assert wait_for_code(state, a).status == "succeeded"
        return submit(*args)

    monkeypatch.setattr(scheduler, "submit_run", race)
    join = code.execute(*state, command(a))
    assert wait_for_code(state, join).stdout.strip() == "frozen A"
    assert started.count("join") == 1


def test_failure_in_submit_gap_does_not_wait_for_unrelated_slow_source(scope, monkeypatch):
    state, gates, started = scope
    slow, failed = producer(state, "B"), producer(state, "A", fail=True)
    scheduler = state[0].numerical_executor
    submit = scheduler.submit_run

    def race(*args):
        gates["A"].set()
        assert wait_for_code(state, failed).status == "failed"
        return submit(*args)

    monkeypatch.setattr(scheduler, "submit_run", race)
    join = code.execute(*state, command(failed, slow))
    result = wait_for_code(state, join)
    assert result.status == "failed" and not result.started_at and "join" not in started
    assert code.read_run(*state, slow.id).status in {"queued", "running"}
    gates["B"].set()
    assert wait_for_code(state, slow).status == "succeeded"
    assert code.read_run(*state, join.id).status == "failed"
    assert "join" not in started


def test_pending_run_preserves_both_script_paths_and_original_bytes(scope):
    from grammosaic.research import code_environment, code_workspace

    state, gates, _ = scope
    a = producer(state, "A")
    cmd = command(a)
    entry, helper = "a/main.py", "b/main.py"
    scripts = {
        entry: cmd.pop("code") + "\nfrom b.main import n\nprint(n)",
        helper: "n = 7\r\n",
    }
    files = {
        k: code_workspace.save_file(*state, k, text=v)["revision"] for k, v in scripts.items()
    }
    child = code.execute(*state, dict(cmd, workspace_snapshot=dict(entry=entry, files=files)))
    assert child.status == "queued"
    code_workspace.save_file(
        *state, helper, base_revision=files[helper], old_text="7", new_text="8"
    )
    gates["A"].set()
    result = wait_for_code(state, child)
    assert result.status == "succeeded", result.error
    assert result.stdout.splitlines() == ["frozen A", "7"]
    invocation = code_environment.describe(*state, child.id)["invocation"]
    assert set(invocation["scripts"]) == {entry, helper}
    repeat = code.execute(*state, op(title="Repeat", language="python", repeat_run_id=result.id))
    assert repeat.stdout == result.stdout
