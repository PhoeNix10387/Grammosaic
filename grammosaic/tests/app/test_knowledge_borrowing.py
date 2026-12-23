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
from tests.fixtures.analysis_runs import wait_for_code
from tests.fixtures.knowledge import coding, new_study, ok, read, run, save
from tests.fixtures.knowledge import study as study
from tests.fixtures.workspace import op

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
