"""Borrowed inputs never become ordinary saved files or inline parameters."""

import json
from threading import Event
from types import SimpleNamespace

import pytest

from grammosaic.assistant.tools.handlers.code import CodeExecute, CodeTools
from grammosaic.assistant.tools.types import Invocation
from grammosaic.errors import InvalidInputError
from grammosaic.research import code
from grammosaic.research.knowledge.borrowing import binding
from grammosaic.storage.workspace import CodeExitRow, CodeRunRow
from tests.fixtures.analysis_runs import wait_for_code
from tests.fixtures.knowledge import coding, new_study, ok, read, run, save
from tests.fixtures.knowledge import study as study
from tests.fixtures.workspace import ManualExecutor, op

SECRET = "unpublished-observation-tq78p"


def lend(f):
    local, criterion = save(
        f,
        coding(
            dict(
                kind="manual",
                records=[
                    dict(language="1", category="?", why="unclear"),
                    dict(language="2", category="Y", why=SECRET),
                ],
            )
        ),
        dict(kind="criterion", statement="判定 " + SECRET, title="同类"),
    )
    return ok(
        f.a.post(
            f.base + "/retain",
            json=op(entries=[dict(id=item["id"], include="note") for item in (local, criterion)]),
        )
    )


def inspect_storage(f, completed):
    run_root = code._root(f.service, f.id, completed.id)
    assert SECRET not in completed.model_dump_json()
    for path in run_root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            assert SECRET.encode() not in path.read_bytes(), path


def test_table_address_is_not_a_grant_to_another_account(study):
    personal, _ = lend(study)
    mount = read(study, personal)["table"]["complete_file"]
    second = study.b
    account = ok(second.get("/api/auth/me"))["id"]
    assert account != study.owner
    other = new_study(SimpleNamespace(a=second, owner=account, service=study.service))
    key = personal["id"]
    assert second.get(other.base + "/editions/" + key).status_code == 404
    for endpoint in ("rows", "recipe"):
        assert second.post(other.base + "/" + endpoint, json={"id": key}).status_code == 404
    attempt = run(other, 'print("unexpected execution")', [mount])
    assert attempt.status == "failed" and not attempt.stdout
    inspect_storage(other, attempt)
    assert read(study, personal)["table"]["complete_file"] == mount


def test_in_memory_mount_is_live_and_not_frozen_on_disk(study):
    original = study
    p, _ = lend(original)
    f = new_study(original)
    mount = read(f, p)["table"]["complete_file"]
    page = ok(f.a.post(f.base + "/rows", json=dict(id=p["id"], rows=[0])))
    assert page["complete_file"] == mount
    assert ok(f.a.post(f.base + "/recipe", json=dict(id=p["id"])))["complete_file"] == mount
    script = """import csv
import json
from pathlib import Path
path = Path(json.load(open("files.json"))[0]["path"])
rows = list(csv.DictReader(path.open()))
assert len(rows) == 2 and rows[1]["why"].endswith("-tq78p")
try:
    path.write_bytes(b"")
except OSError:
    pass
else:
    raise RuntimeError("Borrowed files must be read-only")
Path('outputs/subset.csv').write_text("n,row\\n1,1\\n")
print(len(rows))
"""
    done = run(
        f,
        script,
        [mount],
        science_choices=dict(
            estimand="有明确记录的语言数",
            sample_selection="可读",
            weighting="相同",
            method="核对条数",
            calculation_inputs=[
                dict(
                    name=mount["name"],
                    output="subset.csv",
                    row_indices=[1],
                    source_rows_column="row",
                )
            ],
        ),
    )
    assert done.status == "succeeded", (done.error, done.stderr)
    assert done.stdout.strip() == "2" and not done.resolved_files[0].preview
    assert code.read_bound_input(f.service, done, mount["name"])["read"]["tool"] == "knowledge.rows"
    inspect_storage(f, done)
    alias = dict(kind="run_input", name="alias.csv", run_id=done.id, input_name=mount["name"])
    repeated = run(f, script, [alias])
    assert repeated.status == "succeeded", (repeated.error, repeated.stderr)
    inspect_storage(f, repeated)
    copied = ok(f.a.post(f.base + "/copy", json=op(id=p["id"])))
    ok(f.a.post(f.base + "/withdraw", json=op(id=p["id"])))
    assert run(f, script, [mount]).status == "failed"
    denied = run(f, script, [alias])
    assert denied.status == "stopped" and not denied.started_at and not denied.stdout
    assert run(f, script, [read(f, copied)["table"]["complete_file"]]).status == "succeeded"


def test_borrowed_input_references_are_materialized_only_at_invocation(study):
    p, rule = lend(study)
    f = new_study(study)
    v = read(f, rule)
    page = ok(f.a.post(f.base + "/rows", json={"id": p["id"], "match": {"category": "Y"}}))
    refs, results = [], {}
    for alias, name, body, pointer in (
        ("criteria", "read", v, ""),
        ("record", "rows", page, "/records/0/values/why"),
    ):
        key = "result:" + alias
        results[key] = dict(
            tool="knowledge." + name, data=dict(value=body), result_ref=key, status="ok"
        )
        refs.append(dict(name=alias, reference=key + "#/data/value" + pointer))
    results["result:again"] = dict(
        tool="evidence.result",
        object_ref=refs[1]["reference"],
        data=dict(value=SECRET),
        status="ok",
    )
    refs.append(dict(name="again", reference="result:again#/data/value"))
    ctx = Invocation(f.owner, f.id, {}, results=results)
    host = CodeTools()
    host.service = f.service
    host._code_analysis = lambda *_: None
    host.references = lambda *_: None
    host.saved_result = lambda ctx, key: ctx.results[key]
    script = """import json
data=json.load(open('input.json'))
assert data['criteria']['statement'].endswith(data['record'])
assert data['again'] == data['record']
print(len(data['record']))
"""
    args = CodeExecute(title="核对解释", language="python", code=script, input_refs=refs)
    reply = host.code_execute(ctx, args)["value"]
    assert SECRET not in json.dumps(reply)
    done = code.read_run(f.service, f.owner, f.id, reply["id"])
    assert done.status == "succeeded", (done.error, done.stderr)
    assert done.stdout.strip() == str(len(SECRET))
    inspect_storage(f, done)
    repeated = run(f, script, [], inherit_inputs_from_run_id=done.id)
    assert repeated.status == "succeeded", (repeated.error, repeated.stderr)
    inspect_storage(f, repeated)
    with pytest.raises(InvalidInputError):
        binding(
            dict(tool="knowledge.find", data=dict(value={"items": [p]})), "result:f#/data/value", p
        )
    ok(f.a.post(f.base + "/withdraw", json=op(id=p["id"])))
    denied = run(f, script, [], inherit_inputs_from_run_id=done.id)
    assert denied.status == "stopped" and not denied.started_at and not denied.stdout


def test_revocation_while_queued_prevents_read_and_publication(study, monkeypatch):
    p, _ = lend(study)
    f = new_study(study)
    waiting, release = Event(), Event()
    invoke = code._invoke

    def delayed(*args, **kwargs):
        waiting.set()
        assert release.wait(15)
        return invoke(*args, **kwargs)

    monkeypatch.setattr(code, "_invoke", delayed)
    try:
        job = run(f, "print(42)", [read(f, p)["table"]["complete_file"]], background=True)
        assert job.background and waiting.wait(15)
        ok(f.a.post(f.base + "/withdraw", json=op(id=p["id"])))
    finally:
        release.set()
    done = wait_for_code((f.service, f.owner, f.id), job)
    assert done.status == "stopped" and not done.stdout and not done.artifacts
    inspect_storage(f, done)


@pytest.mark.parametrize("registration", ["live", "recover", "stopped", "retry", "cleanup"])
@pytest.mark.parametrize("exit_code", [0, 1], ids=["success", "failure"])
def test_withdrawal_after_exit_retires_unpublished_output(
    study, monkeypatch, exit_code, registration
):
    personal, _ = lend(study)
    f = new_study(study)
    executor = ManualExecutor()
    f.service.numerical_executor = executor
    f.service.code_completed = lambda *_: pytest.fail("Withdrawn work cannot notify")
    mount = read(f, personal)["table"]["complete_file"]
    script = """import json, sys
from pathlib import Path
data = Path(json.load(open("files.json"))[0]["path"]).read_text()
print(data)
print(data, file=sys.stderr)
Path("outputs/data.csv").write_text(data)
Path("scratch.txt").write_text(data)
raise SystemExit(EXIT_CODE)
""".replace("EXIT_CODE", str(exit_code))
    job = run(f, script, [mount], background=True)
    publish = code._publish

    def after_exit(*args, **kwargs):
        with f.service.database.session() as session:
            proof = session.get(CodeExitRow, job.id).payload
            assert proof["exit_code"] == exit_code
            assert set(proof["outputs"]["streams"]) == {"stdout", "stderr"}
            assert "data.csv" in proof["outputs"]["recovery" if exit_code else "files"]
        if registration not in {"live", "cleanup"}:
            raise RuntimeError("lost after sealing")
        ok(f.a.post(f.base + "/withdraw", json=op(id=personal["id"])))
        return publish(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(code, "_publish", after_exit)
        if registration == "cleanup":
            def crash(*args):
                raise RuntimeError("lost before cleanup")

            patch.setattr(code, "discard_unpublished_files", crash)
            with pytest.raises(RuntimeError, match="lost before cleanup"):
                executor.run()
        elif registration != "live":
            with pytest.raises(RuntimeError, match="lost after sealing"):
                executor.run()
        else:
            executor.run()
    if registration == "cleanup":
        with f.service.database.session() as session:
            assert session.get(CodeRunRow, job.id).payload["status"] == "stopped"
            assert session.get(CodeExitRow, job.id) is not None
        code.recover(f.service)
    elif registration != "live":
        if registration in {"stopped", "retry"}:
            code.stop(f.service, f.owner, f.id, job.id)
        ok(f.a.post(f.base + "/withdraw", json=op(id=personal["id"])))
        monkeypatch.setattr(code, "_invoke", lambda *_: pytest.fail("Unexpected replay"))
        if registration == "retry":
            with f.service.database.session() as session:
                proof = session.get(CodeExitRow, job.id).payload
            code.code_completion.retry_registration(f.service, job.id, proof)
            inspect_storage(f, code.read_run(f.service, f.owner, f.id, job.id))
        code.recover(f.service)
    done = code.read_run(f.service, f.owner, f.id, job.id)
    assert done.status == "stopped"
    with f.service.database.session() as session:
        assert session.get(CodeExitRow, job.id) is None
        assert SECRET not in json.dumps(session.get(CodeRunRow, job.id).payload)
    assert not done.stdout and not done.stderr and not done.artifacts and not done.recovery_files
    inspect_storage(f, done)


@pytest.mark.parametrize("mismatch", [None, "owner", "operation_id", "task_context", "contents"])
def test_stopped_recovery_discards_only_verified_files(study, monkeypatch, mismatch):
    f = study
    executor = ManualExecutor()
    f.service.numerical_executor = executor
    job = run(f, "print('unregistered')", [], background=True)

    def crash(*args, **kwargs):
        raise RuntimeError("lost after sealing")

    with monkeypatch.context() as patch:
        patch.setattr(code, "_publish", crash)
        with pytest.raises(RuntimeError, match="lost after sealing"):
            executor.run()
    code.stop(f.service, f.owner, f.id, job.id)
    stream = code._root(f.service, f.id, job.id) / "stdout.txt"
    if mismatch == "contents":
        stream.write_text("unverified replacement")
    elif mismatch:
        with f.service.database.session() as session:
            receipt = session.get(CodeExitRow, job.id)
            receipt.payload = {**receipt.payload, mismatch: "unverified"}
            session.commit()
    expected = stream.read_bytes()
    code.recover(f.service)
    if mismatch:
        assert stream.read_bytes() == expected
    else:
        assert not stream.exists()
        with f.service.database.session() as session:
            assert session.get(CodeExitRow, job.id) is None
    assert code.read_run(f.service, f.owner, f.id, job.id).status == "stopped"


def test_reply_during_input_freeze_keeps_exact_loan_and_checks_revocation(study, monkeypatch):
    from sqlalchemy import select, text

    from grammosaic.research import background_work
    from grammosaic.storage.workspace import KnowledgeUseRow, TaskRow
    from tests.fixtures.assistant.report_author import writing_task

    original, _ = lend(study)
    f = new_study(study)
    mount = read(f, original)["table"]["complete_file"]
    _, ctx, _ = writing_task(f.a, f.config, ok(f.a.get(f.root)))
    issuer = {"task_id": ctx.task_id, "generation": ctx.task_generation}
    executor = f.service.numerical_executor = ManualExecutor()
    resolve = code.resolve_files

    def transfer_during_freeze(*args, **kwargs):
        files = resolve(*args, **kwargs)
        with f.service.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            task = session.get(TaskRow, ctx.task_id)
            runs = background_work.pending_handoff(session, task)
            assert len(runs) == 1
            task.generation += 1
            task.status = "queued"
            background_work.handoff(runs, task)
            session.commit()
        return files

    monkeypatch.setattr(code, "resolve_files", transfer_during_freeze)
    admitted = code.execute(
        f.service, f.owner, f.id,
        code.CodeCommand(**op(title="Count categories", language="python",
                              code="print(2)", files=[mount], background=True)),
        issuer,
    )
    assert admitted.status == "queued", admitted.error
    with f.service.database.session() as session:
        use = session.scalars(select(KnowledgeUseRow).filter_by(
            task_id=ctx.task_id, edition_id=original["id"],
        )).one()
        assert use.generation == ctx.task_generation
    ok(study.a.post(study.base + "/withdraw", json=op(id=original["id"])))
    result = executor.run()
    assert result.status == "stopped" and not result.started_at
    inspect_storage(f, result)
