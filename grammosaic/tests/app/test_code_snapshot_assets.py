"""A restored study can read opted-in state and rebuild its exact public dependencies offline."""

import json
from uuid import uuid4

import pytest

from grammosaic.app.http import create_app
from grammosaic.research import code, code_environment
from grammosaic.research.code_workspace import save_file
from grammosaic.storage.workspace import CodeRunRow
from scripts.ops.restore_workspace import restore_runtime, snapshot_runtime
from tests.fixtures.project_software import PYTHON, WHEEL, R, run_project, software_project
from tests.fixtures.project_software import registry as registry
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def _lost_job(scope, run, packet):
    service, _, study = scope
    lost = code.CodeRun(
        id=uuid4().hex, operation_id=uuid4().hex, research_id=study, status="running",
        title="Interrupted calculation", code="pass", language="python",
        created_at=run.created_at, started_at=run.started_at, queued_at=run.queued_at,
    )
    folder = code._root(service, study, lost.id)
    (folder / "work").mkdir(parents=True)
    attempt = code.code_jobs.identity(scope[1], lost, None)
    (folder / "worker.json").write_text(json.dumps({"attempt": attempt}))
    (folder / "work/.calculation-checkpoint").write_bytes(
        attempt.encode() + b"\n" + packet.partition(b"\n")[2]
    )
    with service.database.session() as session:
        session.add(CodeRunRow(
            id=lost.id, research_id=study, operation_id=lost.operation_id,
            payload=lost.model_dump(mode="json"),
        ))
        session.commit()
    code.recover(service)
    assert code.recovery_input(*scope, lost.id, "sample.bin")[0] == bytes([42])
    return folder


def test_restored_project_reuses_its_saved_sources_and_registered_checkpoint(
    clients, registry, tmp_path, recovery_root,
):
    scope, project = software_project(clients[0])
    service, owner, study = scope
    run = run_project(scope, {**project, "software": [PYTHON, R]}, """
python -c '
from sample_verify import answer
from pathlib import Path
from grammosaic.research.progress import checkpoint
p = Path("/work/sample.bin")
p.write_bytes(bytes([answer]))
checkpoint(p)'
Rscript --vanilla -e 'library(sampleCheck); cat(result())'
""")
    assert run.status == "succeeded" and run.stdout.strip() == "42", (run.error, run.stderr)
    original = code_environment.describe(*scope, run.id)
    base = code._root(service, study, run.id)
    lost = _lost_job(scope, run, (base / "work/.calculation-checkpoint").read_bytes())
    (base / "scripts").mkdir()
    (base / "scripts/unknown.py").write_text("not registered")
    (base / "distributions/unregistered.whl").write_bytes(b"unregistered")
    (base / "checkpoint").write_bytes(b"not registered on a normal exit")
    (lost / "exit.json").write_text("no matching exit receipt")
    (lost / "process.lock").touch()
    (lost / "work/.calculation-checkpoint").write_bytes(b"scratch subsequently changed")

    snapshot, target = recovery_root / "snapshot", recovery_root / "restored"
    snapshot_runtime(tmp_path, snapshot)
    restore_runtime(snapshot, target, current=tmp_path)
    for destination in (snapshot, target):
        saved = destination / base.relative_to(tmp_path)
        assert {p.name for p in (saved / "distributions").iterdir()} == {
            WHEEL, "sampleCheck_1.0.tar.gz",
        }
        assert not {"checkpoint", "work", "scripts", "exit.json", "library", "build.log",
                    "process.lock", "sandbox.json"} & {p.name for p in saved.iterdir()}
        assert {p.name for p in (saved.parent / lost.name).iterdir()} == {"checkpoint"}

    app = create_app(service.config.model_copy(update={"runtime_root": target}))
    restored = app.state.research, owner, study
    try:
        assert code.recovery_input(*restored, lost.name, "sample.bin")[0] == bytes([42])
        assert code_environment.describe(*restored, run.id) == original
        registry[0].clear()
        again = code.execute(*restored, op(language="python", title="Repeat", repeat_run_id=run.id))
        assert again.status == "succeeded", (again.error, again.stderr)
        assert again.stdout == run.stdout
        assert again.environment["runtime_matches_original"] and not registry[0]
    finally:
        app.state.database.dispose()

    saved = snapshot / base.relative_to(tmp_path)
    for path in (
        saved / "software.json",
        saved / "distributions" / WHEEL,
        saved.parent / lost.name / "checkpoint",
    ):
        content = path.read_bytes()
        path.write_bytes(b"changed")
        with pytest.raises(ValueError, match="differs|checkpoint"):
            restore_runtime(snapshot, recovery_root / "corrupt", current=tmp_path)
        assert not (recovery_root / "corrupt").exists()
        path.write_bytes(content)


def test_snapshot_copies_only_verified_entry_and_helpers(clients, tmp_path, recovery_root):
    client = clients[0]
    owner = client.get("/api/auth/me").json()["id"]
    scope = client.app.state.research, owner, create(client)["id"]
    sources = {
        "m/main.py": "from common.util.main import size\nprint(size)",
        "common/util/main.py": "size = 41",
    }
    revisions = {k: save_file(*scope, k, text=v)["revision"] for k, v in sources.items()}
    run = code.execute(*scope, op(
        title="Study sample", language="python",
        workspace_snapshot={"entry": "m/main.py", "files": revisions},
    ))
    assert run.status == "succeeded" and run.stdout.strip() == "41"
    scripts = code._root(scope[0], scope[2], run.id) / "scripts"
    (scripts / "scratch.py").symlink_to(tmp_path)
    destination = recovery_root / "restored"
    restore_runtime(tmp_path, destination, current=tmp_path)
    copies = destination / scripts.relative_to(tmp_path)
    assert {
        str(p.relative_to(copies)): p.read_text() for p in copies.rglob("*") if p.is_file()
    } == sources
