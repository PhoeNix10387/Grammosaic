"""Run experiments in a disposable checkout, including a replay without the original work."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def checkout(tmp_path):
    app = tmp_path / "private checkout"
    scripts = app / "scripts/dev"
    scripts.mkdir(parents=True)
    (scripts.parent / "__init__.py").touch()
    for filename in ("new_experiment.sh", "experiment.py"):
        shutil.copy(ROOT / "scripts/dev" / filename, scripts)
    return app


def test_documented_storage(checkout):
    example = (ROOT / "docs/operations/commands.md").read_text()
    setup = example[example.index("task_dir=$(") : example.index("unset GRAMMOSAIC_DATABASE")]
    subprocess.run(
        [
            "bash",
            "-ec",
            setup + 'mkdir -p "$GRAMMOSAIC_RUNTIME_ROOT/state"; touch "$TMPDIR/output"',
        ],
        cwd=checkout,
        check=True,
    )
    (task,) = (checkout / "runtime/development").iterdir()
    assert {p.name for p in task.iterdir()} == {"scratch", "experiments"}
    for path in (task, task / "scratch", task / "experiments"):
        assert path.stat().st_mode & 0o777 == 0o700
    assert (task / "scratch/runtime/state").exists()
    assert (task / "scratch/output").exists()
    demo = example.split("### 保存实验和独立复核", 1)[1].split("```bash", 1)[1].split("```", 1)[0]
    subprocess.run(
        ["bash", "-ec", demo], cwd=checkout, env=dict(os.environ, task_dir=str(task)), check=True
    )
    assert (task / "experiments/counts/observed").read_text() == "2\n"


@pytest.fixture
def task(checkout):
    path = subprocess.check_output(["bash", "scripts/dev/new_experiment.sh", "test"], cwd=checkout)
    return Path(os.fsdecode(path).strip())


def experiment(task, action, script):
    return subprocess.run(
        [sys.executable, "scripts/dev/experiment.py", action, task, "test", "bash", "-euc", script],
        cwd=task.parents[2],
        env=dict(os.environ, GRAMMOSAIC_DATABASE_URL_OVERRIDE="should be unset"),
    ).returncode


@pytest.mark.parametrize("finish,status", [("exit 0", 0), ("exit 7", 7), ("kill -TERM $$", -15)])
def test_experiment_replays_after_exit(task, finish, status):
    run = """
        test "$PWD" = "$TMPDIR"
        test "$GRAMMOSAIC_RUNTIME_ROOT" = "$PWD/runtime"
        test "$CODEX_HOME" = "$PWD/runtime/cli-state/test"
        test -z "${GRAMMOSAIC_DATABASE_URL_OVERRIDE+x}"
        touch "$GRAMMOSAIC_RUNTIME_ROOT/store" built
        echo 3 > "$GRAMMOSAIC_EVIDENCE_DIR/input"
        echo "$((3 * 2))" > "$GRAMMOSAIC_EVIDENCE_DIR/result"
    """
    assert experiment(task, "run", run + finish) == status
    evidence = task / "experiments/test"
    assert {p.name for p in evidence.iterdir()} == {"input", "result"}
    assert (evidence / "result").stat().st_mode & 0o777 == 0o600
    assert experiment(task, "run", "touch built") != 0
    (work,) = (task / "scratch/experiments/test").iterdir()
    assert (work / "runtime/store").exists() and (work / "built").exists()
    shutil.rmtree(task / "scratch")
    check = """
        test ! -e built && test ! -e "$GRAMMOSAIC_RUNTIME_ROOT/store" || exit 1
        cd "$GRAMMOSAIC_EVIDENCE_DIR"
        test "$(( $(cat input) * 2 ))" = "$(cat result)"
        echo changed > result
    """
    assert experiment(task, "check", check) == 0
    assert (evidence / "result").read_text() == "6\n"
    (evidence / "result").write_text("5")
    assert experiment(task, "check", check) != 0


@pytest.mark.parametrize(
    "setup",
    ['ln -s "$TMPDIR" inputs', "mkdir -p nested/scratch", "mkfifo pipe"],
)
def test_recheck_rejects_nonportable_evidence(task, setup):
    assert experiment(task, "run", 'cd "$GRAMMOSAIC_EVIDENCE_DIR"\n' + setup) == 0
    assert experiment(task, "check", "true") != 0
