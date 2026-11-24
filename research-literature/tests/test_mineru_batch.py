import json
import time
from types import SimpleNamespace

import pytest

from research_literature.commands import batch_mineru


@pytest.mark.parametrize(
    "ids,expected,completed,failed",
    [
        (["good1", "good2"], "complete", 2, 0),
        (["good1", "bad1", "good2"], "complete_with_failures", 2, 1),
        (
            ["bad1", "bad2", "bad3", "good1"],
            "blocked_three_attempts_without_completed_document",
            0,
            3,
        ),
    ],
)
def test_detached_queue_preserves_success_and_bounds_no_progress(
    tmp_path,
    monkeypatch,
    ids,
    expected,
    completed,
    failed,
):
    real_sleep = time.sleep
    monkeypatch.setattr(batch_mineru.time, "sleep", lambda _: real_sleep(0.01))
    run = tmp_path / "run"
    run.mkdir()
    (run / "manifest.json").write_text(
        json.dumps({"files": [{"document_id": d, "tier": "standard"} for d in ids]})
    )
    fake = tmp_path / "fake.py"
    fake.write_text("""import sys,json
from pathlib import Path
out=Path(sys.argv[3]);out.mkdir()
for e in json.loads(Path(sys.argv[2]).read_text())['files']:
 d=e['document_id'];(out/'activity.json').write_text(json.dumps({'document_id':d}))
 if d.startswith('bad'):sys.exit(1)
 p=out/d;p.mkdir();(p/'input.json').write_text(json.dumps(e));(p/'complete.json').write_text('{}')
""")
    args = SimpleNamespace(
        run=run,
        artifacts=tmp_path / "parsed",
        tier="standard",
        runner=fake,
        gpu=3,
        vulkan_gpu=3,
        cpus="0",
    )
    batch_mineru.run(args)
    state = json.loads((run / "standard/status.json").read_text())
    assert state["state"] == expected
    assert len(state["complete"]) == completed
    assert len(state["failed"]) == failed
    assert len(list((tmp_path / "parsed/standard").glob("*/complete.json"))) == completed


def test_default_runner_uses_module_and_explicit_worker_python(tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    calls = []
    run = tmp_path / "run"
    run.mkdir()
    (run / "manifest.json").write_text(
        json.dumps(
            {
                "files": [
                    {"document_id": "a", "tier": "standard"},
                ]
            }
        )
    )

    def launch(cmd, **kwargs):
        calls.append(cmd)
        output = Path(cmd[5])
        (output / "a").mkdir(parents=True)
        (output / "a/input.json").write_text('{"document_id": "a"}')
        (output / "a/complete.json").write_text("{}")
        return SimpleNamespace(poll=lambda: 0)

    monkeypatch.setattr(batch_mineru.subprocess, "Popen", launch)
    args = SimpleNamespace(
        run=run,
        artifacts=tmp_path / "artifacts",
        tier="standard",
        runner=None,
        python=Path("/explicit/mineru/python"),
        gpu=2,
        vulkan_gpu=1,
        cpus="0,1",
    )
    assert batch_mineru.run(args) == 0
    assert calls[0][:4] == [
        sys.executable,
        "-m",
        "research_literature.commands.mineru_runner",
        "monitor",
    ]
    assert calls[0][-2:] == ["--python", "/explicit/mineru/python"]
