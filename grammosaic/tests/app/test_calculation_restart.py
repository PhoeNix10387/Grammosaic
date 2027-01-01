"""Actual bubblewrap processes, with the service disconnected at a known boundary."""

import json
import os
import signal
import time
from contextlib import ExitStack

import pytest
from sqlalchemy.exc import OperationalError

from grammosaic.app.http import create_app
from grammosaic.research import code, code_jobs
from tests.fixtures.analysis_runs import wait_for_code
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op

PROGRAM = """
from pathlib import Path
import time, os
from grammosaic.research.progress import preview, checkpoint

def main():
    marker = Path("/work/starts")
    with marker.open("a") as f:
        f.write("start\\n")
    out = Path("outputs/counts.csv")
    out.write_text("n\\n2\\n")
    preview(out)
    state = Path("/tmp/step")
    state.write_bytes(b"step 1")
    if SAVE:
        checkpoint(state)
    Path("/work/ready").touch()
    until = time.monotonic() + 50
    while not Path("/work/release").exists():
        assert time.monotonic() < until
        time.sleep(.025)
    out.write_text("n\\n3\\n")
    print("done")
main()
"""


def until(predicate):
    end = time.monotonic() + 18
    while not predicate():
        if time.monotonic() > end:
            pytest.fail("No signal from the sandbox")
        time.sleep(0.025)


def attach(stack, service):
    app = create_app(service.config)
    stack.callback(app.state.database.dispose)
    stack.callback(app.state.assistant.close)
    stack.callback(app.state.assets.close)
    service = app.state.research
    stack.callback(service.upload_preparation.close)
    stack.callback(service.numerical_executor.shutdown)
    code.recover(service)
    return service


def test_foreground_exit_loses_the_request_before_publication(clients, monkeypatch):
    client = clients[0]
    service = client.app.state.research
    owner, study = client.get("/api/auth/me").json()["id"], create(client)["id"]
    request = op(title="Fast check", language="python", code="print('once')")

    def disconnected(*args, **kwargs):
        raise RuntimeError("before registration")

    with monkeypatch.context() as patch:
        patch.setattr(code, "_publish", disconnected)
        with pytest.raises(RuntimeError, match="before registration"):
            code.execute(service, owner, study, request)
    pending, = code.list_runs(service, owner, study)
    assert not pending.background
    service.numerical_executor.shutdown()
    monkeypatch.setattr(code, "_invoke", lambda *args, **kw: pytest.fail("duplicate execution"))
    with ExitStack() as cleanup:
        fresh = attach(cleanup, service)
        code.recover(fresh)
        result = code.execute(fresh, owner, study, request)
        assert result.id == pending.id and result.status == "succeeded"
        assert result.background and result.auto_background
        assert result.stdout.strip() == "once" and result.timing.processes == 1


@pytest.mark.parametrize(
    "state", [
        "live", "exited", "changed", "mismatch", "stop", "missed_stop",
        "lost", "checkpoint", "wrong_worker", "busy",
    ],
)
def test_restart_does_not_resubmit(clients, state, monkeypatch):
    client = clients[0]
    service = client.app.state.research
    owner, study = client.get("/api/auth/me").json()["id"], create(client)["id"]
    monkeypatch.setattr(code, "FOREGROUND_WAIT_SECONDS", 0.03)
    cmd = op(title="Count", language="python", code=PROGRAM.replace("SAVE", str(state != "lost")))
    run = code.execute(service, owner, study, cmd)
    root = code._root(service, study, run.id)
    work = root / "work"
    until((work / "ready").exists)
    current = code.read_run(service, owner, study, run.id)
    assert current.auto_background and current.progress.preview.text == "n\n2\n"
    assert not current.artifacts
    pid = json.loads((root / "worker.json").read_bytes())["pid"]
    launch = (root / "sandbox.json").read_bytes()
    with ExitStack() as cleanup:
        cleanup.callback(code_jobs.cancel, root)
        code.recover(service, shutting_down=True)
        service.numerical_executor.shutdown()
        assert code_jobs.alive(root)
        monkeypatch.setattr(code, "_invoke", lambda *a, **k: pytest.fail("duplicate execution"))
        if state in {"exited", "changed", "mismatch"}:
            (work / "release").touch()
            until(lambda: not code_jobs.alive(root))
            if state == "changed":
                (work / "outputs/counts.csv").write_text("n\n4\n")
            if state == "mismatch":
                receipt = json.loads((root / "exit.json").read_bytes())
                (root / "exit.json").write_text(json.dumps({**receipt, "attempt": "other"}))
        if state in {"lost", "checkpoint", "wrong_worker"}:
            os.kill(pid, signal.SIGKILL)
            until(lambda: not code_jobs.alive(root))
            if state == "wrong_worker":
                (root / "worker.json").write_text('{"attempt":"different"}')
        if state == "missed_stop":
            with monkeypatch.context() as patch:
                patch.setattr(code, "cancel_after_commit", lambda *_: None)
                assert code.stop(service, owner, study, run.id).status == "stopped"
            assert code_jobs.alive(root) and not (root / "cancel").exists()
        if state == "busy":
            attempts = []
            check = code._execution_check

            def temporarily_busy(*args):
                original = check(*args)

                def verify():
                    attempts.append(1)
                    if len(attempts) == 2:
                        raise OperationalError("read", {}, Exception("busy"))
                    original()

                return verify

            monkeypatch.setattr(code, "_execution_check", temporarily_busy)
        fresh = attach(cleanup, service)
        scope = fresh, owner, study
        recovered = code.read_run(*scope, run.id)
        if state == "missed_stop":
            until(lambda: not code_jobs.alive(root) and not work.exists())
            assert recovered.status == "stopped" and not recovered.artifacts
            return
        if state in {"live", "stop", "busy"}:
            if state == "busy":
                until(lambda: len(attempts) >= 3)
                assert code_jobs.alive(root) and not (root / "cancel").exists()
            assert recovered.recovery_state == "reconnected"
            assert fresh.numerical_executor.stop_signal(run.id) is not None
            assert recovered.progress.preview == current.progress.preview
            assert (root / "sandbox.json").read_bytes() == launch
            if state == "stop":
                assert code.stop(*scope, run.id).status == "stopped"
                until(lambda: not code_jobs.alive(root))
                until(lambda: not work.exists())
                stopped = code.read_run(*scope, run.id)
                assert stopped.error == "研究者已停止这项计算。"
                assert not stopped.recovery_files and not stopped.artifacts
                return
            (work / "release").touch()
            recovered = wait_for_code(scope, recovered)
        if state in {"live", "exited", "busy"}:
            assert recovered.status == "succeeded", recovered.error
            assert recovered.timing.processes == 1
            assert recovered.stdout.strip() == "done"
            assert code.read_artifact(*scope, run.id, "counts.csv")[0].read_text() == "n\n3\n"
            if state == "exited":
                assert recovered.recovery_state == "completed_offline"
        else:
            assert recovered.status == "stopped" and recovered.interrupted_at == "running"
            assert not recovered.artifacts and not recovered.stdout
            if state == "checkpoint":
                assert recovered.recovery_state == "checkpoint"
                assert code.recovery_input(*scope, run.id, "step")[0] == b"step 1"
            else:
                assert recovered.recovery_state == "rerun_required"
                assert not recovered.recovery_files
        assert (work / "starts").read_text() == "start\n"
        code.recover(fresh)
        assert code.execute(*scope, cmd).id == run.id
        assert len(code.list_runs(*scope)) == 1


@pytest.mark.parametrize("condition", ["intact", "changed", "later", "claimed", "withdrawn"])
def test_unstarted_consumer_after_restart(clients, condition):
    client = clients[0]
    service = client.app.state.research
    owner, study = client.get("/api/auth/me").json()["id"], create(client)["id"]
    parent = code.execute(
        service, owner, study,
        op(title="Count", background=True, language="python", code=PROGRAM.replace("SAVE", "True")),
    )
    root = code._root(service, study, parent.id)
    with ExitStack() as cleanup:
        cleanup.callback(code_jobs.cancel, root)
        until((root / "work/ready").exists)
        request = op(
            title="Read only the final table", language="python",
            code="import json;print(open(json.load(open('files.json'))[0]['path']).read())",
            files=[
                dict(name="frame", kind="artifact", run_id=parent.id, artifact_name="counts.csv")
            ],
        )
        child = code.execute(service, owner, study, request)
        assert child.status == "queued" and not child.environment
        directory = code._root(service, study, child.id)
        if condition == "claimed":
            assert code.code_dependencies.claim_wait(service, child)
        if condition == "withdrawn":
            code.stop(service, owner, study, child.id)
        code.recover(service, shutting_down=True)
        service.numerical_executor.shutdown()
        if condition == "changed":
            (directory / "script").write_text("print('changed')")
        fresh = attach(cleanup, service)
        scope = fresh, owner, study
        assert not fresh.numerical_executor.scheduled(child.id)
        code.resume_waiting(fresh)
        code.resume_waiting(fresh)
        if condition == "intact":
            assert fresh.numerical_executor.waiting_for(child.id) == [parent.id]
        if condition == "later":
            (directory / "input.json").write_text('{"unexpected": true}')
        (root / "work/release").touch()
        assert wait_for_code(scope, parent).status == "succeeded"
        result = wait_for_code(scope, child)
        if condition == "intact":
            assert result.status == "succeeded", result.error
            assert result.stdout.strip() == "n\n3" and result.timing.processes == 1
        else:
            assert result.status == "stopped"
            assert not (directory / "process.lock").exists()
        assert code.execute(*scope, request).id == child.id
