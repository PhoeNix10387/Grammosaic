"""Running previews and resumable state are not evidence of a program exit."""

import hashlib
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tools.handlers.code import CodeList, CodeRunRead, CodeTools
from grammosaic.assistant.workflows.code_feedback import code_run_feedback
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research import code, code_milestones, code_progress
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.analysis_runs import wait_for_code
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op

PYTHON = r"""
from pathlib import Path
from grammosaic.research.progress import preview, checkpoint
import time
state = Path("/work/state.bin")
state.write_bytes(b"first")
checkpoint(state)
state.write_bytes(bytes([0, 2, 255]))
checkpoint(state)
table = Path("/work/outputs/表.csv")
table.write_text("n\n2\n")
preview(table)
table.write_text("n\n3\n")
for _ in range(500):
    if Path("/work/continue").exists(): break
    time.sleep(0.05)
"""

R = r"""
source(Sys.getenv("WORKBENCH_PROGRESS_R"))
writeBin(as.raw(c(0, 2, 255)), "state.bin")
checkpoint("state.bin")
unlink("state.bin")
table <- "/work/outputs/表.csv"
writeLines(c("n", "2"), table)
preview(table)
writeLines(c("n", "3"), table)
for (i in seq_len(500)) {
  if (file.exists("/work/continue")) break
  Sys.sleep(0.05)
}
"""


@pytest.mark.parametrize("language", ["python", "r"])
def test_live_preview_only_then_inspect_a_lost_jobs_state(clients, language):
    client, other, _ = clients
    study = create(client)["id"]
    service = client.app.state.research
    owner = client.get("/api/auth/me").json()["id"]
    scope = service, owner, study
    command = op(title="Snapshots", language=language, background=True)
    if language == "python":
        command["code"] = PYTHON
    else:
        archive = packed(("analysis/start.R", R.encode()))
        proj = send(client, study, archive).raise_for_status().json()["project"]
        command["project"] = dict(
            project_id=proj["id"], revision=proj["revision"], cwd="analysis",
            argv=["Rscript", "--vanilla", "start.R"],
        )
    run = code.execute(*scope, command)
    work = code._root(service, study, run.id) / "work"
    try:
        until = time.monotonic() + 25
        while time.monotonic() < until:
            if (work / ".calculation-preview").exists():
                break
            time.sleep(.05)
        status = code.read_run(*scope, run.id)
        assert status.status == "running", (status.error, status.stderr)
        assert not status.artifacts and not status.recovery_files
        assert status.progress.preview.text == "n\n2\n"
        assert status.progress.preview.name == "表.csv"
        tools = CodeTools()
        tools.service = service
        ctx = SimpleNamespace(owner=owner, research_id=study)
        (listed,) = tools.code_list(ctx, CodeList())["items"]
        assert "text" not in listed["progress"]["preview"]
        location = CodeRunRead(**listed["preview_read"]["arguments"])
        view = tools.code_read(ctx, location)["value"]
        assert view["progress"]["preview"]["text"] == "n\n2\n"
        assert "preview_scope" in code_run_feedback(
            {"result_ref": "run"}, "code.read", {"value": view}, view,
        )["data"]["value"]
        with pytest.raises(NotFoundError):
            code.verified_artifact(*scope, run.id, "表.csv")
        with pytest.raises(InvalidInputError):
            code.recovery_input(*scope, run.id, "state.bin")
        packet = (work / ".calculation-checkpoint").read_bytes()
    finally:
        (work / "continue").touch()
    final = wait_for_code(scope, run)
    assert final.status == "succeeded" and not final.progress and not final.recovery_files
    assert code.calculation_input(*scope, run.id, "表.csv")[0] == b"n\n3\n"

    # Exercise the explicit mount using the actual binary envelope from each language.
    # A separate interrupted run has the checkpoint only, never the completed table.
    root = code._root(service, study, uuid4().hex)
    (root / "work").mkdir(parents=True)
    payload = status.model_dump(mode="json", exclude={"progress"})
    payload.update(id=root.name, operation_id=uuid4().hex)
    attempt = code.code_jobs.identity(owner, code.CodeRun.model_validate(payload), None)
    assert packet.partition(b"\n")[0] == code.code_jobs.identity(owner, status, None).encode()
    (root / "worker.json").write_text(json.dumps({"attempt": attempt}))
    (root / "work/.calculation-checkpoint").write_bytes(
        attempt.encode() + b"\n" + packet.partition(b"\n")[2]
    )
    with service.database.session() as session:
        session.add(CodeRunRow(
            id=root.name, research_id=study, operation_id=payload["operation_id"], payload=payload
        ))
        session.commit()
    code.recover(service)
    (root / "work/.calculation-checkpoint").write_bytes(b"modified")
    code.recover(service)
    resumed = tools.code_read(ctx, CodeRunRead(run_id=root.name))["value"]
    assert resumed["status"] == "stopped" and resumed["recovery_state"] == "checkpoint"
    assert not resumed["artifacts"] and not resumed.get("progress")
    saved, = resumed["recovery_files"]
    feedback = code_run_feedback(
        {"result_ref": "run"}, "code.read", {"value": resumed}, resumed,
    )["data"]["value"]["recovery"]
    assert feedback["state"] == "checkpoint"
    mount = feedback["files"][0]["mount"]
    assert mount["filename"] == "state.bin"
    verification = code.execute(*scope, op(
        title="Verify binary state", language="python", files=[mount],
        code="assert open('files/check_1','rb').read()==bytes([0,2,255])",
    ))
    assert verification.status == "succeeded", (verification.error, verification.stderr)
    provenance = verification.resolved_files[0].provenance
    assert provenance["checkpoint"] == saved and provenance["requires_validation"]
    with pytest.raises(NotFoundError):
        code.recovery_input(service, other.get("/api/auth/me").json()["id"], study,
                            root.name, "state.bin")
    (root / "checkpoint").write_bytes(b"bad")
    with pytest.raises(ConflictError):
        code.recovery_input(*scope, root.name, "state.bin")


def test_unfinished_missing_oversize_or_untrusted_files_are_not_snapshots(tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    checkpoint = folder / ".calculation-checkpoint"
    preview = folder / ".calculation-preview"
    content = b"complete"
    packet = b"table.csv\n" + hashlib.sha256(content).hexdigest().encode() + b"\n" + content
    (folder / "outputs").mkdir()
    (folder / "outputs/checkpoint.json").write_bytes(packet)
    originals = tmp_path / "unrelated"
    originals.write_bytes(packet)
    for data in (packet[:-1], b"", packet.replace(b"table.csv", b"../state")):
        checkpoint.write_bytes(b"job\n" + data)
        assert not code_milestones.recover(tmp_path, "job")
    checkpoint.write_bytes(b"wrong\n" + packet)
    assert not code_milestones.recover(tmp_path, "job")
    checkpoint.unlink()
    checkpoint.symlink_to(originals)
    assert not code_milestones.recover(tmp_path, "job")
    os.mkfifo(preview)
    assert code_milestones.preview(tmp_path) is None
    preview.unlink()
    for content in [b"\x00", b"\xff", b"a" * 4097]:
        digest = hashlib.sha256(content).hexdigest().encode()
        preview.write_bytes(b"note\n" + digest + b"\n" + content)
        assert code_milestones.preview(tmp_path) is None
    preview.write_bytes(packet)
    assert code_milestones.preview(tmp_path).text == "complete"
    source = folder.rename(tmp_path / "outside")
    (source / checkpoint.name).unlink()
    (source / checkpoint.name).write_bytes(b"job\n" + packet)
    folder.symlink_to(source)
    assert code_milestones.preview(tmp_path) is None
    assert not code_milestones.recover(tmp_path, "job")
    folder.unlink()
    original = tmp_path / "original"
    original.mkdir()
    source.rename(original / "work")
    alias = tmp_path / "another-run"
    alias.symlink_to(original)
    assert code_milestones.preview(alias) is None
    assert not code_milestones.recover(alias, "job")


def test_a_directory_at_the_status_path_cannot_leak_descriptors_on_every_refresh(tmp_path):
    work = tmp_path / "work"
    (work / ".calculation-progress.json").mkdir(parents=True)
    (work / ".calculation-preview").mkdir()
    for _ in range(5):
        assert code_milestones.preview(tmp_path) is None
        assert code_progress.reported(tmp_path) is None
    for fd in Path("/proc/self/fd").iterdir():
        try:
            target = fd.readlink()
        except FileNotFoundError:
            continue
        assert target.parent != work
