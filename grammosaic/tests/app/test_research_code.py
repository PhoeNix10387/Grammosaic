"""Real namespace sandbox with synthetic inputs; no scientific/model calls."""
# ruff: noqa: F401,F811

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest

from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research import code
from tests.fixtures.workspace import clients, create


@pytest.fixture
def coding(clients):
    a, b, config = clients
    research = create(a)
    service = a.app.state.research
    with service.database.session() as session:
        from grammosaic.storage.workspace import ResearchRecord

        owner = session.get(ResearchRecord, research["id"]).owner_id
    return service, owner, research["id"], a, b, config


def command(script, **kwargs):
    return code.CodeCommand(
        operation_id=uuid4().hex, title="Synthetic code", language="python", code=script, **kwargs
    )


def test_code_inputs_outputs_isolation_and_retry(coding):
    service, owner, research_id, a, b, config = coding
    secret = config.runtime_root / "not-exposed.txt"
    secret.write_text("private host file")
    request = command(
        """import json, os, socket
from pathlib import Path
inputs = json.loads(Path('input.json').read_text())
from research_methods.transforms import formula
assert formula('x1 + 1', 1)([2]) == 3
assert not Path("""
        + repr(str(secret))
        + """).exists()
assert not Path('/home').exists()
assert not os.environ.get('PARATERA_API_KEY')
try:
    socket.create_connection(('1.1.1.1', 443), timeout=0.2)
except OSError:
    pass
else:
    raise AssertionError('Network available')
Path('outputs/result.json').write_text(json.dumps({'n': inputs['n'] + 1}))
Path('outputs/unsafe').symlink_to('/usr/bin/python3')
print('completed')
""",
        inputs={"n": 2},
        source_refs=[{"kind": "label", "id": "synthetic"}],
    )
    result = code.execute(service, owner, research_id, request)
    assert result.status == "succeeded", (result.error, result.stdout, result.stderr)
    assert result.stdout == "completed\n"
    assert [item.name for item in result.artifacts] == ["result.json"]
    path, mime = code.read_artifact(service, owner, research_id, result.id, "result.json")
    assert path.read_text() == '{"n": 3}' and mime == "application/json"
    assert code.execute(service, owner, research_id, request).id == result.id
    with pytest.raises(ConflictError):
        code.execute(service, owner, research_id, request.model_copy(update={"code": "print(4)"}))
    with pytest.raises(NotFoundError):
        code.read_artifact(service, owner, research_id, result.id, "../input.json")
    assert b.get(f"/api/researches/{research_id}/code-runs/{result.id}").status_code == 404
    response = a.get(result.artifacts[0].url)
    assert response.status_code == 200
    assert "sandbox" in response.headers["content-security-policy"]
    path.write_text("changed")
    with pytest.raises(ConflictError):
        code.read_artifact(service, owner, research_id, result.id, "result.json")


def test_rows_and_partial_downloads_use_exact_bytes_even_during_restore(coding, monkeypatch):
    service, owner, rid, client, *_ = coding
    original = 'a,b\r\n1,"first\r\nline"\r\n\r\n2,3\r\n'.encode("utf-8-sig")
    run = code.execute(
        service, owner, rid, command(f"open('outputs/table.csv', 'wb').write({original!r})")
    )
    artifact, = run.artifacts
    target = service, owner, rid, run.id, artifact.name
    path, _ = code.read_artifact(*target)
    verify = code._verified_product

    def swap_after_verification(*args):
        checked = verify(*args)
        replacement = path.with_suffix(".restore")
        replacement.write_bytes(b"a,b\n1,9\n\n2,8\n")
        replacement.replace(path)
        return checked

    monkeypatch.setattr(code, "_verified_product", swap_after_verification)
    rows = code.artifact_rows(*target, [2, 1, 0])
    assert rows.columns == ["a", "b"]
    assert rows.rows == [["2", "3"], [""], ["1", "first\r\nline"]]
    with pytest.raises(ConflictError):
        code.artifact_rows(*target, [0])
    path.write_bytes(original)
    etag = f'"{artifact.sha256}"'
    response = client.get(artifact.url, headers={"Range": "bytes=3-12", "If-Range": etag})
    assert response.status_code == 206
    assert response.content == original[3:13]
    assert response.headers["etag"] == etag
    assert response.headers["content-range"] == f"bytes 3-12/{len(original)}"
    assert client.get(artifact.url).status_code == 409


def test_restore_checks_saved_code_artifacts_before_exposing_the_copy(coding, recovery_root):
    from scripts.ops.restore_workspace import restore_runtime

    service, owner, rid, _, _, config = coding
    run = code.execute(service, owner, rid, command("open('outputs/table.csv', 'w').write('a,b\\n1,2\\n')"))
    assert run.status == "succeeded"
    path, _ = code.read_artifact(service, owner, rid, run.id, "table.csv")
    target = recovery_root / "restore"
    path.write_bytes(b"a,b\n1,3\n")
    with pytest.raises(ValueError, match="differs"):
        restore_runtime(config.runtime_root, target, current=config.runtime_root)
    assert not target.exists()


@pytest.mark.parametrize("stop", [False, True])
def test_automatic_handoff_reuses_running_process_and_operation(coding, monkeypatch, stop):
    service, owner, rid, client, *_ = coding
    started, release = threading.Event(), threading.Event()
    calls, deliveries = [], []
    scheduler = service.numerical_executor
    submit = scheduler.submit_run
    invoke = code._invoke
    jobs = []

    def occupied(*args):
        calls.append(1)
        started.set()
        assert release.wait(15)
        return invoke(*args)

    def observe(*args):
        job = submit(*args)
        jobs.append(job)
        assert started.wait(15)
        return job

    monkeypatch.setattr(code, "_invoke", occupied)
    monkeypatch.setattr(code, "FOREGROUND_WAIT_SECONDS", 0.01)
    monkeypatch.setattr(scheduler, "submit_run", observe)
    monkeypatch.setattr(service, "code_completed", lambda *args: deliveries.append(args[2]))
    cmd = command("print('once')")
    try:
        run = code.execute(service, owner, rid, cmd)
        assert run.status == "running" and run.auto_background and run.background
        assert code.execute(service, owner, rid, cmd).id == run.id
        if stop:
            response = client.post(f"/api/researches/{rid}/code-runs/{run.id}/stop")
            assert response.json()["status"] == "stopped"
    finally:
        release.set()
    final = jobs[0].result(10)
    assert final.status == ("stopped" if stop else "succeeded")
    assert final.timing.processes == (0 if stop else 1)
    assert (code._root(service, rid, run.id) / "sandbox.json").exists() is not stop
    assert final.started_at == run.started_at
    assert code.execute(service, owner, rid, cmd).id == run.id
    assert len(jobs) == len(calls) == 1
    assert deliveries == ([] if stop else [run.id])


def test_completion_winning_handoff_is_returned_inline(coding):
    service, owner, rid, *_ = coding
    run = code.execute(service, owner, rid, command("print(42)"))
    observed = code._continue_in_background(service, owner, run)
    assert observed.status == "succeeded" and not observed.background
    assert observed.stdout.strip() == "42"


def test_code_failure_timeout_and_stop(coding):
    service, owner, research_id, *_ = coding
    failed = code.execute(
        service, owner, research_id, command("raise ValueError('synthetic failure')")
    )
    assert failed.status == "failed" and "synthetic failure" in failed.stderr
    timed = code.execute(
        service, owner, research_id, command("import time; time.sleep(10)", timeout_seconds=1)
    )
    assert timed.status == "timed_out" and timed.exit_code is not None
    with ThreadPoolExecutor() as pool:
        future = pool.submit(
            code.execute, service, owner, research_id,
            command("import time; open('started', 'w').close(); time.sleep(30)"),
        )
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            running = [
                r for r in code.list_runs(service, owner, research_id) if r.status == "running"
            ]
            # Admission precedes the first instruction. Only this test of
            # measured process time requires an actual interpreter.
            if running and (
                code._root(service, research_id, running[0].id) / "work/started"
            ).exists():
                break
            time.sleep(0.02)
        else:
            pytest.fail("The interpreter did not start")
        receipt = code.stop(service, owner, research_id, running[0].id)
        stopped = future.result(timeout=5)
    assert stopped.status == "stopped" and stopped.finished_at == receipt.finished_at
    assert stopped.timing.processes == 1 and stopped.timing.process_ms > 0
    persisted = code.read_run(service, owner, research_id, stopped.id)
    assert persisted.timing == stopped.timing and not persisted.artifacts


def test_code_run_keeps_declared_science_with_original_execution(coding):
    from grammosaic.assistant.tools.handlers.code import CodeRunRead, CodeTools
    from grammosaic.assistant.tools.types import Invocation

    service, owner, research_id, client, _, _ = coding
    choices = code.CodeScienceChoices(
        estimand="Mean per language in the synthetic sample.",
        sample_selection="Retain language rows with X at least 2.",
        weighting="Equal weights across the retained languages.",
        method="Arithmetic mean.",
        rationale="Describe the selected sample.",
    )
    request = command("print('synthetic')", science_choices=choices)
    base = f"/api/researches/{research_id}/code-runs"
    response = client.post(base, json=request.model_dump(mode="json"))
    assert response.status_code == 200
    run = response.json()
    assert run["status"] == "succeeded"
    assert run["science_choices"] == choices.model_dump()
    assert client.get(f"{base}/{run['id']}").json()["science_choices"] == choices.model_dump()
    reader = CodeTools()
    reader.service = service
    context = Invocation(owner, research_id, {})
    saved = reader.code_read(context, CodeRunRead(run_id=run["id"]))["value"]
    assert saved["science_choices_declared"] is True
    assert saved["science_choices"] == choices.model_dump()
    assert code.execute(service, owner, research_id, request).id == run["id"]
    with pytest.raises(ConflictError):
        changed = choices.model_copy(update={"sample_selection": "Use X at least 3."})
        code.execute(
            service, owner, research_id, request.model_copy(update={"science_choices": changed})
        )


def test_r_uses_maintained_runtime(coding):
    service, owner, research_id, *_ = coding
    request = command(
        '''stopifnot(all(c("package:utils", "package:stats") %in% search()))
stopifnot(nzchar(Sys.which("sh")), !file.exists("/etc/passwd"))
stopifnot(identical(setNames(3, "value"), c(value=3)))
x <- readLines("input.json", warn=FALSE)
writeLines(x, "outputs/input.txt"); cat("R works\\n")''',
        inputs={"value": 3},
    ).model_copy(update={"language": "r"})
    result = code.execute(service, owner, research_id, request)
    assert result.status == "succeeded", (result.error, result.stdout, result.stderr)
    assert "R works" in result.stdout
    assert result.stderr == ""
    assert result.artifacts[0].name == "input.txt"


@pytest.mark.parametrize(
    "algorithm,columns,numeric",
    [
        ("pca", {"a": [1, 2, 4, 8], "b": [4, 2, 3, 1]}, [True, True]),
        ("mca", {"a": ["a", "a", "b", "b"], "b": ["x", "y", "x", "x"]}, [False, False]),
        ("famd", {"a": [1, 2, 4, 8], "b": ["x", "y", "x", "x"]}, [True, False]),
    ],
)
def test_code_reuses_numeric_method_and_saved_projection(coding, algorithm, columns, numeric):
    from research_methods.reduction import fit_reduction_values

    service, owner, research_id, *_ = coding
    result = code.execute(
        service,
        owner,
        research_id,
        command(
            """import json
from pathlib import Path
from research_methods.reduction import fit_reduction_values
inputs = json.loads(Path('input.json').read_text())
parameters = fit_reduction_values(**inputs)
Path('outputs/parameters.json').write_text(json.dumps(parameters))
""",
            inputs={"columns": columns, "numeric": numeric, "algorithm": algorithm},
        ),
    )
    assert result.status == "succeeded", (result.error, result.stderr)
    path, _ = code.read_artifact(service, owner, research_id, result.id, "parameters.json")
    parameters = json.loads(path.read_text())
    assert parameters == fit_reduction_values(columns, numeric, algorithm=algorithm)
    projection = code.execute(
        service,
        owner,
        research_id,
        command(
            """import json
from pathlib import Path
import numpy as np
from research_methods.reduction import project_reduction_values
def no_refit(*args, **kwargs):
    raise AssertionError('Projection must reuse the saved fit')
np.linalg.svd = no_refit
parameters = json.loads(Path('files/parameters.json').read_text())
columns = json.loads(Path('input.json').read_text())
scores = [project_reduction_values(dict(zip(columns, values)), parameters)
          for values in zip(*columns.values())]
Path('outputs/scores.json').write_text(json.dumps(scores))
""",
            inputs=columns,
            files=[
                dict(
                    kind="artifact",
                    name="parameters.json",
                    run_id=result.id,
                    artifact_name="parameters.json",
                )
            ],
        ),
    )
    assert projection.status == "succeeded", (projection.error, projection.stderr)
    path, _ = code.read_artifact(service, owner, research_id, projection.id, "scores.json")
    scores = json.loads(path.read_text())
    assert len(scores) == 4
    assert all(len(row) == len(parameters["components"]) for row in scores)
    assert all(abs(sum(row[i] for row in scores)) < 1e-12 for i in range(len(scores[0])))


def test_stopped_originating_task_cannot_complete_code(coding):
    from grammosaic.storage.workspace import TaskRow

    service, owner, research_id, *_ = coding
    task_id = uuid4().hex
    with service.database.session() as session:
        session.add(
            TaskRow(
                id=task_id,
                research_id=research_id,
                kind="research",
                status="running",
                version=1,
                generation=1,
                payload={},
            )
        )
        session.commit()
    with ThreadPoolExecutor() as pool:
        future = pool.submit(
            code.execute,
            service,
            owner,
            research_id,
            command("import time; time.sleep(30)"),
            {"task_id": task_id, "generation": 1},
        )
        deadline = time.monotonic() + 5
        running = []
        while time.monotonic() < deadline:
            running = [
                r for r in code.list_runs(service, owner, research_id) if r.status == "running"
            ]
            if running:
                break
            time.sleep(0.02)
        assert running
        with service.database.session() as session:
            task = session.get(TaskRow, task_id)
            task.status = "stopped"
            session.commit()
        result = future.result(timeout=5)
    assert result.status == "stopped" and result.finished_at
    assert code.read_run(service, owner, research_id, result.id).status == "stopped"


def test_code_inventory_omits_execution_payload_and_keeps_original_detail(coding):
    """Refreshing the workspace must not load original datasets or source text."""
    from sqlalchemy import event

    from grammosaic.storage.workspace import CodeRunRow

    service, owner, research_id, client, other, _ = coding
    run = code.CodeRun(
        id=uuid4().hex,
        research_id=research_id,
        operation_id=uuid4().hex,
        title="Inventory",
        language="python",
        code="print('original')",
        inputs={"original_dataset": ["unaltered"] * 10000},
        source_refs=[{"original": "source"}],
        stdout="original stdout",
        status="succeeded",
        created_at="2026-10-23T00:00:00Z",
        artifacts=[
            code.CodeArtifact(
                name="original.csv",
                media_type="text/csv",
                size=12,
                sha256="original-hash",
                url="/original.csv",
            )
        ],
    )
    with service.database.session() as session:
        session.add(
            CodeRunRow(
                id=run.id,
                research_id=research_id,
                operation_id=run.operation_id,
                payload=run.model_dump(mode="json"),
            )
        )
        session.commit()
    statements = []

    def capture(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement)

    event.listen(service.database.engine, "before_cursor_execute", capture)
    try:
        response = client.get(f"/api/researches/{research_id}/code-runs")
    finally:
        event.remove(service.database.engine, "before_cursor_execute", capture)
    assert response.status_code == 200
    summary = response.json()[0]
    assert summary["id"] == run.id
    assert "output_links" not in summary
    assert summary["artifacts"] == [run.artifacts[0].model_dump(mode="json")]
    assert (
        not {
            "inputs",
            "code",
            "source_refs",
            "stdout",
            "stderr",
            "environment",
            "files",
            "resolved_files",
        }
        & summary.keys()
    )
    inventory_queries = [sql for sql in statements if "workspace_code_runs" in sql]
    assert inventory_queries and all("JSON_EXTRACT" in sql for sql in inventory_queries)
    detail = client.get(f"/api/researches/{research_id}/code-runs/{run.id}")
    assert detail.json()["inputs"] == run.inputs
    assert detail.json()["code"] == run.code
    assert detail.json()["stdout"] == run.stdout
    assert other.get(f"/api/researches/{research_id}/code-runs").status_code == 404


def test_code_inventory_projects_only_declared_published_file_links(coding):
    from grammosaic.storage.workspace import CodeRunRow

    service, _, research_id, client, *_ = coding
    raw = {"name": "survey", "output": "members.csv", "row_indices": list(range(10_000))}
    summary = {
        "name": "outputs/members.csv", "output": "comparison.csv",
        "source_rows_column": "member_rows", "rowwise": False,
    }
    choices = {
        "estimand": "Mean per language.",
        "sample_selection": "All observations.",
        "weighting": "Equal.",
        "method": "Arithmetic mean.",
        "calculation_inputs": [
            raw, summary,
            {"name": "survey", "output": "stdout"},
            {"name": "survey", "output": "not-published.csv"},
            {"name": "not-mounted", "output": "comparison.csv"},
            {**summary, "name": "outputs/not-published.csv"},
        ],
    }
    with service.database.session() as session:
        for status in ("succeeded", "failed"):
            run = code.CodeRun(
                id=uuid4().hex, research_id=research_id, operation_id=uuid4().hex,
                title="Inventory", language="python", code="pass", status=status,
                created_at="2026-10-23T00:00:00Z", science_choices=choices,
                artifacts=[
                    code.CodeArtifact(
                        name=name, media_type="text/csv", size=12, sha256=name, url="/" + name,
                    )
                    for name in ("comparison.csv", "members.csv", "other.csv")
                ],
            )
            payload = run.model_dump(mode="json")
            payload["resolved_files"] = [{"name": "survey", "preview": {"huge": True}}]
            session.add(CodeRunRow(
                id=run.id, research_id=research_id, operation_id=run.operation_id, payload=payload,
            ))
        session.commit()

    response = client.get(f"/api/researches/{research_id}/code-runs")
    assert response.status_code == 200
    rows = {row["status"]: row for row in response.json()}
    assert rows["succeeded"]["output_links"] == [
        {"name": "survey", "output": "members.csv"}, summary,
    ]
    assert "output_links" not in rows["failed"]
    assert "row_indices" not in response.text
    assert "science_choices" not in response.text
    assert "preview" not in response.text
