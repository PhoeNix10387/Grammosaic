"""Independent checks use the real local sandbox without registering a study calculation."""

import hashlib
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.research import code, code_environment
from grammosaic.research import review_calculation as review
from grammosaic.research.code_scheduling import CalculationScheduler
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


@pytest.fixture
def scope(clients):
    client, _, _ = clients
    study = create(client)["id"]
    service = client.app.state.research
    with service.database.session() as session:
        owner = session.get(ResearchRecord, study).owner_id
    return service, owner, study


def check(scope, script, *, inputs=None, language="python", cancelled=lambda: False):
    return review.run_review_calculation(
        *scope, inputs=inputs or {}, language=language, script=script, cancelled=cancelled,
    )


def test_private_read_only_snapshot_and_no_study_changes(scope, monkeypatch, tmp_path):
    service, owner, study = scope
    monkeypatch.setenv("REVIEW_TEST_PRIVATE", "private")
    secret = service.config.runtime_root / "private"
    secret.write_text("hidden")
    original = service.get(owner, study)
    script = f"""import os, socket, json
from pathlib import Path
assert not Path({str(secret)!r}).exists()
assert not os.environ.get("REVIEW_TEST_PRIVATE")
assert not Path("/etc/passwd").exists()
assert [name for _, name in socket.if_nameindex() if name != 'lo'] == []
assert Path.cwd() == Path("/work")
source = Path(json.loads(Path("files.json").read_text())[0]["path"])
assert source == Path("/work/files/src/数值.csv")
for path in [source, source.parent / "other", Path("script")]:
    try:
        path.write_text("overwrite")
    except OSError:
        pass
    else:
        raise AssertionError("input mount writable")
Path("outputs/local.txt").write_text("scratch")
print(sum(map(int, source.read_text().splitlines())))
"""
    data = b"13\n42\n"
    result = check(scope, script, inputs={"src/数值.csv": data})
    assert result["status"] == "succeeded", result
    assert result["stdout"] == "55\n" and result["stderr"] == ""
    assert result["returncode"] == 0 and not result["stdout_truncated"]
    assert 0 < result["process_ms"] <= result["duration_ms"]
    assert result["inputs"] == [
        {
            "path": "/work/files/src/数值.csv",
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    ]
    assert result["script_sha256"] == hashlib.sha256(script.encode()).hexdigest()
    assert result["environment"]["network"] is False
    ordinary = code_environment.record(
        tmp_path / "mock-study" / "mock-run",
        SimpleNamespace(
            language="python", cases=[], assessment=None, environment={"invocation_sha256": "fake"}
        ),
        code_environment.interpreters()["python"],
    )
    assert result["environment"]["runtime_sha256"] == ordinary["runtime_sha256"]
    assert service.get(owner, study) == original
    assert not code.list_runs(*scope)
    assert not (service.config.runtime_root / "code-runs" / study).exists()


@pytest.mark.skipif(not shutil.which("Rscript"), reason="Requires the managed R runtime")
def test_r_reads_same_bytes(scope):
    result = check(
        scope, 'cat(sum(scan("files/data", quiet=TRUE)))',
        inputs={"data": b"1 2 3"}, language="r",
    )
    assert result["status"] == "succeeded", result
    assert result["stdout"] == "6" and result["environment"]["language"] == "r"


def test_failure_and_bounded_streams(scope):
    result = check(scope, """import sys
sys.stdout.write("X" * 2000000)
sys.stderr.write("Y" * 2000000)
sys.exit(17)
""")
    assert result["status"] == "failed", result
    assert result["returncode"] == 17
    assert result["stdout"] == "X" * review.LOG_BYTES
    assert result["stderr"] == "Y" * review.LOG_BYTES
    assert result["stderr_truncated"] and result["stdout_truncated"]


def test_paths_and_ownership(scope):
    for names in [("../bad",), ("/root",), ("f", "f/path"), ("bad/./path",), ("a\\b",)]:
        with pytest.raises(InvalidInputError):
            check(scope, "print(1)", inputs=dict.fromkeys(names, b""))
    with pytest.raises(NotFoundError):
        check((scope[0], "different-owner", scope[2]), "print(1)")


def test_timeout_stops_process(scope, monkeypatch):
    monkeypatch.setattr(review, "TIMEOUT_SECONDS", 1)
    result = check(scope, "import time; print('started'); time.sleep(15)")
    assert result["status"] == "timed_out" and result["returncode"] != 0
    assert result["stdout"] == "started\n"
    assert result["process_ms"] < 10000
    assert not code.list_runs(*scope)


def test_cancel_reaps_sandbox_and_stops_descendant_in_another_session(scope, monkeypatch):
    # Observe only the subtree created by this test, including a detached grandchild.
    popen = review.subprocess.Popen
    launched, descendants = [], []

    def record(argv, **options):
        child = popen(argv, **options)
        if argv[0] == "/usr/bin/bwrap":
            launched.append(child)
        return child

    def cancel_after_spawn():
        if descendants:
            return True
        pending = [child.pid for child in launched]
        while pending:
            pid = pending.pop()
            root = Path("/proc") / str(pid)
            try:
                if (root / "comm").read_text().strip() == "sleep":
                    descendants.append(root)
                    return True
                children = (root / "task" / str(pid) / "children").read_text()
                pending.extend(map(int, children.split()))
            except FileNotFoundError:
                pass
        return False

    monkeypatch.setattr(review.subprocess, "Popen", record)
    result = check(scope, """import subprocess, time
print("do not deliver")
subprocess.Popen(["/bin/sleep", "15"], start_new_session=True)
time.sleep(15)
""", cancelled=cancel_after_spawn)
    assert result["status"] == "cancelled" and result["stdout"] == ""
    assert len(launched) == len(descendants) == 1
    assert launched[0].returncode is not None
    deadline = time.monotonic() + 2
    while descendants[0].exists():
        try:
            if (descendants[0] / "stat").read_text().split()[2] == "Z":
                break
        except FileNotFoundError:
            break
        assert time.monotonic() < deadline, "descendant survived sandbox cancellation"
        time.sleep(0.02)
    assert not code.list_runs(*scope)


@pytest.mark.parametrize("raise_on_stop", [False, True])
def test_cancel_queued_check_never_launches(scope, monkeypatch, raise_on_stop):
    scheduler = CalculationScheduler(1)
    monkeypatch.setattr(scope[0], "numerical_executor", scheduler)
    gate, admitted, cancel = threading.Event(), threading.Event(), threading.Event()
    blocker = SimpleNamespace(
        id=uuid4().hex, research_id=scope[2], background=False, assessment=None
    )
    active = scheduler.submit_run(blocker, gate.wait, 10)
    submit = scheduler.submit_run
    queued = []

    def observe(job, *args):
        future = submit(job, *args)
        queued.append(job.id)
        admitted.set()
        return future

    def stopped():
        if raise_on_stop and cancel.is_set():
            raise NotFoundError
        return cancel.is_set()

    monkeypatch.setattr(scheduler, "submit_run", observe)
    monkeypatch.setattr(review, "_sandbox", lambda *_: pytest.fail("cancelled check started"))
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(check, scope, "print(1)", cancelled=stopped)
            assert admitted.wait(3)
            cancel.set()
            if raise_on_stop:
                with pytest.raises(NotFoundError):
                    pending.result(timeout=3)
            else:
                result = pending.result(timeout=3)
                assert result["status"] == "cancelled" and result["returncode"] is None
            assert not scheduler.scheduled(queued[0]) and not active.done()
    finally:
        gate.set()
        scheduler.shutdown()


def test_unavailable_sandbox_never_runs_on_host(scope, monkeypatch):
    original = review.subprocess.Popen
    attempted = []

    def missing(argv, **kwargs):
        if argv[0] == "/usr/bin/bwrap":
            attempted.append(argv[0])
            raise FileNotFoundError("private launcher path")
        return original(argv, **kwargs)

    monkeypatch.setattr(review.subprocess, "Popen", missing)
    result = check(scope, "print(42)")
    assert attempted == ["/usr/bin/bwrap"]
    assert result["status"] == "failed" and result["returncode"] is None
    assert result["stdout"] == "" and "private" not in result["stderr"]
