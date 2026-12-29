"""Exercise the real command with a disposable checkout and no running service."""

import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scripts.dev import test


@pytest.fixture
def checkout(tmp_path):
    app = tmp_path / "checkout"
    script = app / "scripts/dev/test.py"
    script.parent.mkdir(parents=True)
    shutil.copyfile(test.__file__, script)
    (app / "original").write_text("keep")
    (app / "original").chmod(0o400)
    (app / "test_sample.py").write_text(
        """import os, subprocess, sys, time
from pathlib import Path
import pytest

@pytest.mark.parametrize("private", ["private@example.org"])
def test_material(tmp_path, private):
    scratch = Path(os.environ["TMPDIR"])
    assert tmp_path.is_relative_to(scratch)
    assert Path(os.environ["CODEX_HOME"]).is_relative_to(scratch)
    assert Path(os.environ["GRAMMOSAIC_RUNTIME_ROOT"]).is_relative_to(scratch)
    assert not os.environ.get("GRAMMOSAIC_DATABASE_URL_OVERRIDE")
    frozen = tmp_path / "frozen"
    frozen.mkdir()
    (frozen / "link").symlink_to(Path.cwd(), target_is_directory=True)
    (frozen / "original").hardlink_to("original")
    frozen.chmod(0o500)
    mode = os.environ["MODE"]
    worker = subprocess.Popen([sys.executable, "-c",
        "import fcntl, signal, sys, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "lock = open(sys.argv[1], 'w'); fcntl.flock(lock, fcntl.LOCK_EX); "
        "print('ready', flush=True); time.sleep(60)", "worker-" + mode],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert worker.stdout.readline().strip() == b"ready"
    Path(mode).write_text(str(scratch))
    if mode == "interrupt":
        time.sleep(60)
    assert mode != "fail", "private test input"
"""
    )
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    env = dict(
        os.environ,
        TMPDIR=str(scratch),
        CODEX_HOME=str(tmp_path),
        GRAMMOSAIC_DATABASE_URL_OVERRIDE="invalid",
        PYTEST_DEBUG_TEMPROOT=str(app),
        PYTHONPATH=str(test.APP),
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
    )
    return app, scratch, env


def command(app):
    return [sys.executable, str(app / "scripts/dev/test.py"), "app", "-q", "test_sample.py"]


def assert_worker_stopped(app, mode):
    deadline = time.monotonic() + 3
    with (app / f"worker-{mode}").open() as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except BlockingIOError:
                assert time.monotonic() < deadline, f"{mode} worker still running"
                time.sleep(0.02)


def test_concurrent_runs_discard_only_own_files_and_stop_children(checkout):
    app, scratch, env = checkout
    with subprocess.Popen(command(app), cwd=app, env=dict(env, MODE="interrupt")) as active:
        try:
            deadline = time.monotonic() + 20
            while not (app / "interrupt").exists():
                assert active.poll() is None and time.monotonic() < deadline
                time.sleep(0.05)
            subprocess.run(command(app), cwd=app, env=dict(env, MODE="pass"), check=True)
            assert not Path((app / "pass").read_text()).exists()
            assert Path((app / "interrupt").read_text()).exists()
            assert_worker_stopped(app, "pass")
            with (app / "worker-interrupt").open() as lock, pytest.raises(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            active.terminate()
            assert active.wait(timeout=15) == 128 + signal.SIGTERM
        assert_worker_stopped(app, "interrupt")
    assert not list(scratch.iterdir())
    assert (app / "original").read_text() == "keep"
    assert (app / "original").stat().st_mode & 0o777 == 0o400
    assert not (app / "runtime").exists()


@pytest.mark.parametrize(
    ("args", "module"),
    [([], "test_sample"), (["--rootdir", ".."], "checkout.test_sample")],
)
def test_failure_keeps_identifiers_without_the_test_database_or_output(checkout, args, module):
    app, scratch, env = checkout
    # The developer may keep TMPDIR inside another configured Python project.
    (app.parent / "pytest.ini").write_text("[pytest]\n")
    result = subprocess.run([*command(app), *args], cwd=app, env=dict(env, MODE="fail"))
    assert result.returncode == 1
    assert_worker_stopped(app, "fail")
    assert not list(scratch.iterdir())
    (log,) = (app / "runtime/development/test-failures").glob("*.json")
    assert json.loads(log.read_text()) == {
        "project": "app",
        "exit": 1,
        "failed": [[module, "test_material"]],
    }


def test_frontend_failure_keeps_the_test_file_without_interpolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(test, "APP", tmp_path)
    report = tmp_path / "results.xml"
    report.write_text(
        '<testsuite><testcase classname="src/view.test.tsx" name="shows a@b.test">'
        '<failure>private input</failure></testcase></testsuite>'
    )
    test._record_failure("frontend", 1, report)
    (log,) = (tmp_path / "runtime/development/test-failures").glob("*.json")
    assert json.loads(log.read_text())["failed"] == [["src/view.test.tsx", None]]


@pytest.mark.parametrize("mode", [0o000, 0o100])
def test_locked_directories_are_discarded_without_chmod_of_linked_inputs(tmp_path, mode):
    original = tmp_path / "source"
    original.mkdir()
    data = original / "data"
    data.write_text("original")
    data.chmod(0o400)
    original.chmod(0o500)
    scratch = tmp_path / "dispose"
    frozen = scratch / "locked" / "inputs"
    frozen.mkdir(parents=True)
    (frozen / "file").hardlink_to(data)
    (frozen / "link").symlink_to(original, target_is_directory=True)
    for directory in (frozen, frozen.parent, scratch):
        directory.chmod(mode)
    try:
        test.remove_directory(scratch)
        assert not scratch.exists()
        assert original.stat().st_mode & 0o777 == 0o500
        assert data.stat().st_mode & 0o777 == 0o400
        assert data.read_text() == "original"
    finally:
        original.chmod(0o700)
