"""Run the storage setup in the development guide in a disposable checkout."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("finish,status", [("exit 0", 0), ("exit 7", 7), ("kill -TERM $$", -15)])
def test_experiment_keeps_scratch_separate(tmp_path, finish, status):
    app = tmp_path / "private checkout"
    script = Path("scripts/dev/new_experiment.sh")
    (app / script.parent).mkdir(parents=True)
    (app / script).write_bytes((ROOT / script).read_bytes())
    example = (ROOT / "docs/operations/commands.md").read_text()
    setup = example[example.index("task_dir=$(") : example.index("unset GRAMMOSAIC_DATABASE")]
    command = (
        setup
        + """
        set -e
        mkdir -p "$GRAMMOSAIC_RUNTIME_ROOT/state"
        touch "$GRAMMOSAIC_RUNTIME_ROOT/state/store" "$TMPDIR/output"
        echo checked > "$task_dir/receipt"
    """
    )
    run = subprocess.run(["bash", "-c", command + finish], cwd=app)
    assert run.returncode == status
    (task,) = (app / "runtime/development").iterdir()
    assert {p.name for p in task.iterdir()} == {"scratch", "receipt"}
    for path in (task, task / "scratch"):
        assert path.stat().st_mode & 0o777 == 0o700
    assert (task / "scratch/runtime/state/store").exists()
    assert (task / "scratch/output").exists()
    assert (task / "receipt").read_text() == "checked\n"
