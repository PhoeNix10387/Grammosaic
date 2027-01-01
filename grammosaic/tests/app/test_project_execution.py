"""Run pinned projects through the same queues, sandbox and output readers as scripts."""

import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.errors import InvalidAuthorizationError, InvalidInputError
from grammosaic.research import code, code_environment, code_workspace
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.analysis_runs import wait_for_code
from tests.fixtures.calculation_runs import command, intake
from tests.fixtures.research_archives import packed
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


def test_debug_relative_path_preserve_original_and_repeat(clients):
    client, visitor, config = clients
    source = b"""from pathlib import Path
import sys
assert sys.argv[1] == 'x;echo BAD'
assert not Path('/etc/passwd').exists()
data = Path('data.csv')
print(Path.cwd())
Path('summary.csv').write_bytes(data.read_bytes())
data.write_text('x\\n3')
Path('/work/outputs/check.txt').write_text('ok')
Path('ignore').symlink_to('/etc/passwd')
"""
    scope, project = intake(client, ("src/main.py", source), ("data.csv", b"x\n2"))
    study = scope[-1]
    base = f"/api/researches/{study}"
    url = base + "/projects/" + project["project_id"]
    cmd = command(project, ["python", "main.py", "x;echo BAD"], cwd="src")
    failed = code.execute(*scope, cmd)
    assert failed.status == "failed" and "data.csv" in failed.stderr, failed.error
    edit = op(
        base_revision=project["revision"], action="edit", path="src/main.py",
        text=source.decode().replace("'data.csv'", "'../data.csv'"),
    )
    revised = client.post(url, json=edit).json()
    cmd = command(
        {**project, "revision": revised["revision"]}, cmd["project"]["argv"], cwd="src"
    )
    result = client.post(base + "/code-runs", json=cmd)
    assert result.status_code == 200, result.text
    run = code.read_run(*scope, result.json()["id"])
    assert run.status == "succeeded", (run.error, run.stderr)
    assert run.stdout.strip() == "/work/project/src"
    assert code.execute(*scope, cmd).id == run.id
    assert not (config.runtime_root / "code-runs" / study / run.id / "work/project").exists()
    assert run.project_members["data.csv"] == hashlib.sha256(b"x\n2").hexdigest()
    artifacts = {a.name: a for a in run.artifacts}
    assert set(artifacts) == {"check.txt", "project/data.csv", "project/src/summary.csv"}
    result = artifacts["project/src/summary.csv"]
    assert client.get(result.url).content == b"x\n2"
    assert visitor.get(result.url).status_code == 404
    page = client.post(result.url.replace("/files/", "/table/"), json={"sha256": result.sha256})
    assert page.json()["rows"] == [["2"]]
    original = client.get(
        url + "/download", params=dict(revision=project["revision"], path="src/main.py")
    )
    assert original.content == source
    with pytest.raises(InvalidInputError, match="项目命令"):
        code_workspace.save_file(*scope, "copy.py", from_run_id=run.id)
    repeat = code.execute(*scope, op(title="Repeat", language="python", repeat_run_id=run.id))
    assert repeat.status == "succeeded", (repeat.error, repeat.stderr)
    assert repeat.project == run.project
    assert repeat.environment["invocation_sha256"] == run.environment["invocation_sha256"]


def test_users_run_isolated_scopes_concurrently(clients):
    a, b, _ = clients
    projects = [
        intake(
            client, ("folder/value.txt", label), ("folder/private.txt", b"hidden"),
            ("folder/paper.dat", b"%PDF-1.7\n%%EOF"), ("opaque.rds", b"\x00\x01"),
        )
        for client, label in [(a, b"A"), (b, b"B")]
    ]
    barrier = threading.Barrier(2)

    def execute(pair):
        scope, project = pair
        barrier.wait(10)
        return code.execute(*scope, command(
            project, ["sh", "-ec", "test ! -e private.txt; test ! -e paper.dat; cat value.txt"],
            cwd="folder", paths=["folder/value.txt"],
        ))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(execute, projects))
    assert [r.stdout for r in results] == ["A", "B"], results
    for run in results:
        assert set(run.project_members) == {"folder", "folder/value.txt"}
        assert run.environment["network"] is False
    (scope, project), (_, foreign) = projects
    for paths in (None, ["folder/paper.dat"], ["opaque.rds"]):
        blocked = code.execute(*scope, command(project, ["echo", "unsafe"], paths=paths))
        assert blocked.status == "failed" and not blocked.stdout
        assert "project.paths" in blocked.error
    blocked = code.execute(*scope, command(foreign, ["echo", "unsafe"]))
    assert blocked.status == "failed" and not blocked.stdout


def test_queue_freezes_revision_and_deferred_inputs(clients, monkeypatch):
    client, _, _ = clients
    scope, project = intake(client, ("main.R", b"cat('first', readLines('/work/files/x'))"))
    gate = threading.Event()
    invoke = code._invoke

    def paused(*args, **kw):
        assert gate.wait(15)
        return invoke(*args, **kw)

    monkeypatch.setattr(code, "_invoke", paused)
    try:
        producer = code.execute(*scope, op(
            title="Producer", language="python", background=True,
            code="open('outputs/data', 'w').write('attached\\n')",
        ))
        cmd = command(
            project, ["Rscript", "--vanilla", "main.R"], language="r",
            files=[dict(name="x", kind="artifact", run_id=producer.id, artifact_name="data")],
        )
        waiting = code.execute(*scope, cmd)
        assert waiting.status == "queued" and waiting.dependency_ids == [producer.id]
        assert code.execute(*scope, cmd).id == waiting.id
        edit = op(
            base_revision=project["revision"], action="edit", path="main.R", text="cat('new')"
        )
        url = f"/api/researches/{scope[-1]}/projects/{project['project_id']}"
        assert client.post(url, json=edit).status_code == 200
    finally:
        gate.set()
    final = wait_for_code(scope, waiting)
    assert final.status == "succeeded", (final.error, final.stderr)
    assert final.stdout == "first attached"
    invoked = code_environment.describe(*scope, final.id)["invocation"]
    assert invoked["project"] == cmd["project"]
    assert invoked["project_members"] == final.project_members
    assert invoked["files"]["x"] == hashlib.sha256(b"attached\n").hexdigest()


@pytest.mark.parametrize("bad", [
    {"cwd": "../"}, {"cwd": "/tmp"}, {"paths": ["a/../../other"]},
    {"paths": ["/etc/passwd"]}, {"paths": []}, {"argv": []}, {"argv": ["sh\0"]},
])
def test_invalid_scope_or_arguments(bad):
    request = command(dict(project_id="p", revision="r"), ["sh"])
    request["project"].update(bad)
    with pytest.raises(ValidationError):
        code.CodeCommand.model_validate(request)


def test_stop_after_writing_withholds_outputs_and_discards_copy(clients, monkeypatch):
    client, _, _ = clients
    scope, project = intake(client, ("value", b"initial"))
    invoke = code._invoke

    def withdraw(*args, **kw):
        result = invoke(*args, **kw)
        root = Path(args[1].name).parent
        assert (root / "work/project/value").read_text() == "partial"
        code.stop(*scope, root.name)
        return result

    monkeypatch.setattr(code, "_invoke", withdraw)
    run = code.execute(*scope, command(
        project, ["sh", "-ec", "printf partial > value; cp value /work/outputs/out"],
    ))
    assert run.status == "stopped" and not run.artifacts and not run.recovery_files
    assert not (code._root(scope[0], scope[-1], run.id) / "work").exists()


def test_links_collision_failures_and_generated_caches(clients):
    client, _, _ = clients
    scope, project = intake(client, ("lib.py", b"value = 8"))
    failed = code.execute(*scope, command(project, [
        "sh", "-ec", "echo incomplete > result; exit 7",
    ]))
    assert failed.status == "failed" and "7" in failed.error and not failed.artifacts
    assert [item.name for item in failed.recovery_files] == ["project/result"]
    collision = code.execute(*scope, command(project, [
        "sh", "-ec", "ln -s /tmp /work/outputs/project; echo result > new",
    ]))
    assert collision.status == "failed" and not collision.artifacts
    assert "/work/outputs/project" in collision.error
    cached = code.execute(*scope, command(project, [
        "python", "-c",
        "import lib, os, py_compile; assert lib.value == 8; py_compile.compile('lib.py'); "
        "os.symlink('/etc', 'link'); os.mkfifo('pipe')",
    ]))
    assert cached.status == "succeeded" and not cached.artifacts


def test_registered_original_checks_survive_renames_and_embedded_images(clients):
    client, _, _ = clients
    scope, project = intake(
        client, ("paper.pdf", b"%PDF-1.7\n%%EOF"), ("raw.csv", "x\n3".encode("utf-16")),
        ("photo.csv", b"\x89PNG\r\n\x1a\n"),
        ("with.xlsx", packed(("xl/media/foo.png", b"image"))),
    )
    url = f"/api/researches/{scope[-1]}/projects/{project['project_id']}"
    edit = op(
        base_revision=project["revision"], action="rename", path="paper.pdf", new_path="data.txt"
    )
    project["revision"] = client.post(url, json=edit).json()["revision"]
    for name in ("data.txt", "photo.csv", "with.xlsx"):
        blocked = code.execute(*scope, command(project, ["cat", name], paths=[name]))
        assert blocked.status == "failed" and "project.paths" in blocked.error
        assert not blocked.stdout and not blocked.timing.processes
        record = code_environment.execution_record(*scope, blocked.id)
        assert not record.rebuild.started
    good = code.execute(*scope, command(project, [
        "python", "-c", "print(open('raw.csv', encoding='utf-16').read())",
    ], paths=["raw.csv"]))
    assert good.status == "succeeded" and good.stdout == "x\n3\n"


def test_shell_boundary_and_read_only_task_cannot_submit_or_repeat(clients, monkeypatch):
    client, _, config = clients
    scope, project = intake(client, ("source", b"original"))
    marker = config.runtime_root / "host-only"
    marker.write_text("private")
    monkeypatch.setenv("WORKBENCH_PRIVATE", "host")
    request = command(project, [
        "sh", "-ec",
        'test -z "$WORKBENCH_PRIVATE"; test ! -e "$1"; test ! -w /work/input.json; '
        "test -z \"$(grep : /proc/net/dev | grep -v 'lo:')\"; cat source",
        "verify", str(marker),
    ])
    result = code.execute(*scope, request)
    assert result.status == "succeeded" and result.stdout == "original", result.stderr
    task_id = uuid4().hex
    with scope[0].database.session() as session:
        session.add(TaskRow(
            id=task_id, research_id=scope[-1], kind="assistant", status="running", version=1,
            generation=1, payload={"operation_scope": {
                "mode": "read", "target": "原表", "products": [], "forbid": [],
            }},
        ))
        session.commit()
    context = dict(task_id=task_id, generation=1)
    for attempt in (
        command(project, ["sh", "-c", "echo new"], background=True),
        op(title="Repeat", language="python", repeat_run_id=result.id),
    ):
        with pytest.raises(InvalidAuthorizationError):
            code.execute(*scope, attempt, task_context=context)
    assert [run.id for run in code.list_runs(*scope)] == [result.id]
