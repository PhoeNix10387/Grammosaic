"""Real process control with disposable Python children; never launch R/INLA."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from research_methods import execution as domain


def placeholder(monkeypatch, script):
    popen = subprocess.Popen
    children = []

    def launch(argv, **kwargs):
        child = popen([*argv[:5], sys.executable, "-c", script, argv[-1]], **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(domain.subprocess, "Popen", launch)
    return children


def test_registration_is_durable_before_numerical_child_release(tmp_path, monkeypatch):
    marker = tmp_path / "released"
    children = placeholder(
        monkeypatch,
        "import pathlib,sys; p=pathlib.Path(sys.argv[1]); "
        "assert (p/'registered').exists(); (p/'released').write_text('started')",
    )

    def register(pid):
        assert not marker.exists()
        assert json.loads((tmp_path / "state.json").read_text())["pid"] == pid
        assert os.getpgid(pid) == pid
        (tmp_path / "registered").write_text(str(pid))

    domain.run_r(
        "prepare",
        tmp_path,
        tmp_path,
        runner="unused-test-runner.R",
        state={},
        on_process_started=register,
    )
    assert marker.read_text() == "started"
    assert len(children) == 1 and children[0].returncode == 0


@pytest.mark.parametrize("rejected", [False, True])
def test_rejected_or_failed_registration_never_releases_child(tmp_path, monkeypatch, rejected):
    children = placeholder(
        monkeypatch,
        "import pathlib,sys; (pathlib.Path(sys.argv[1])/'released').write_text('bad')",
    )

    def register(pid):
        if rejected:
            return False
        raise OSError("registration failed")

    error = InterruptedError if rejected else OSError
    with pytest.raises(error, match="registration"):
        domain.run_r(
            "fit",
            tmp_path,
            tmp_path,
            runner="unused-test-runner.R",
            state={},
            on_process_started=register,
        )
    assert children[0].poll() is not None
    assert not (tmp_path / "released").exists()


def wait_until(predicate):
    deadline = time.monotonic() + 5
    while not predicate():
        if time.monotonic() > deadline:
            pytest.fail("Disposable process did not reach the expected state")
        time.sleep(0.01)


def dead(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
    # A process may exit between opening /proc/<pid>/stat and reading it.
    except (FileNotFoundError, ProcessLookupError):
        return True


def test_stop_kills_descendants_even_if_they_ignore_sigterm(tmp_path, monkeypatch):
    children = placeholder(
        monkeypatch,
        "import pathlib,signal,subprocess,sys,time; "
        "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
        "p=subprocess.Popen([sys.executable,'-c',"
        "'import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(30)']); "
        "(pathlib.Path(sys.argv[1])/'descendant').write_text(str(p.pid)); time.sleep(30)",
    )
    with pytest.raises(InterruptedError):
        domain.run_r(
            "fit",
            tmp_path,
            tmp_path,
            runner="unused-test-runner.R",
            stop_requested=lambda: (tmp_path / "descendant").exists(),
            state={},
        )
    assert children[0].poll() is not None
    pid = int((tmp_path / "descendant").read_text())
    wait_until(lambda: dead(pid))


@pytest.mark.parametrize("release", [False, True])
def test_host_death_kills_guardian_and_descendants(tmp_path, release):
    # Before release the host exits without registering; afterwards it exits with
    # an active numerical child. Both cases exercise the actual Linux death guard.
    child_code = (
        "import pathlib,subprocess,sys,time; "
        "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']); "
        "(pathlib.Path(sys.argv[1])/'descendant').write_text(str(p.pid)); time.sleep(30)"
    )
    host_code = """
import os,pathlib,subprocess,sys,time
p=pathlib.Path(sys.argv[1]); read,write=os.pipe()
child=subprocess.Popen([sys.executable,'-c',sys.argv[2],str(read),str(os.getpid()),
    sys.executable,'-c',sys.argv[3],str(p)],pass_fds=(read,),start_new_session=True)
(p/'guardian').write_text(str(child.pid)); os.close(read)
if sys.argv[4]=='True':
    os.write(write,b'1'); os.close(write)
    while not (p/'descendant').exists(): time.sleep(0.01)
os._exit(0)
"""
    host = subprocess.Popen(
        [
            sys.executable,
            "-c",
            host_code,
            str(tmp_path),
            domain._CHILD_GUARDIAN,
            child_code,
            str(release),
        ],
    )
    pids = []
    try:
        host.wait(timeout=8)
        pids.append(int((tmp_path / "guardian").read_text()))
        if release:
            pids.append(int((tmp_path / "descendant").read_text()))
        wait_until(lambda: all(dead(pid) for pid in pids))
    finally:
        if host.poll() is None:
            host.kill()
            host.wait()
        if pids and not dead(pids[0]):
            os.killpg(pids[0], signal.SIGKILL)


def test_process_cleanup_requires_matching_start_identity(monkeypatch):
    killed = []
    monkeypatch.setattr(domain, "process_identity", lambda pid: {"pid": pid, "start": "new"})
    monkeypatch.setattr(domain.os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(domain.os, "killpg", lambda pid, sig: killed.append(pid))
    domain.terminate_owned({"pid": 123, "start": "old"})
    assert killed == []
    domain.terminate_owned({"pid": 123, "start": "new"})
    assert killed == [123]
