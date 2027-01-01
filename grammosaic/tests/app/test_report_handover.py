"""Exercise an immutable report edition via the workbench's real delivery endpoints."""

import hashlib
import json
from copy import deepcopy
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest

from grammosaic.app.report_science import _calculation
from grammosaic.research import code
from grammosaic.research.report_content import ReportDraft
from grammosaic.research.report_contracts import ProgressReport
from grammosaic.storage.workspace import ReportRow
from tests.fixtures.knowledge import new_study, ok, run, upload
from tests.fixtures.knowledge import study as study  # noqa: F401
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import op


def _save(f, *sources, publication="published", number=1):
    ctx = f.service, f.owner, f.id
    calculations = [_calculation(ctx, item.id, {name}) for item, name in sources]
    report = ProgressReport(
        id=str(uuid4()), research_id=f.id, title="标记的分布", created_at="2026",
        publication=publication, html="private reading",
        edition=dict(number=number, work_id=str(uuid4())),
        materials={
            "research": dict(
                id=f.id, title="研究", notes="private", question="", bag=[], version=1
            ),
            "records": [], "delegations": [],
            "narrative": ReportDraft(title="标记的分布", blocks=[{
                "kind": "table", "text": "逐站核对", "basis": "unknown",
                "columns": ["编号", "值"], "rows": [["002", "<script>bad()</script>"]],
            }]),
            "science": dict(results=[], calculations=calculations),
        },
    )
    with f.service.database.session() as session:
        session.add(ReportRow(
            id=report.id, research_id=f.id, payload=report.model_dump(mode="json"),
        ))
        session.commit()
    return f"{f.root}/reports/{report.id}/handover"


def _package(f, path, spec):
    response = f.a.post(path, json=spec)
    assert response.status_code == 200, response.text[:240]
    assert response.headers["content-type"] == "application/zip"
    assert "no-store" in response.headers["cache-control"]
    with ZipFile(BytesIO(response.content)) as src:
        return {key: src.read(key) for key in src.namelist()}


def _spec(plan, *, kind="project", keys=()):
    return dict(
        fingerprint=plan["fingerprint"], kind=kind, selected=list(keys), confirmation=bool(keys)
    )


def test_owner_edition_identity_and_offline_tables(study):
    f = study
    for pub in ("draft", "snapshot"):
        assert f.a.get(_save(f, publication=pub)).status_code == 404
    path = _save(f)
    another = _save(f)
    assert f.b.get(path).status_code == 404
    assert f.a.get(path.replace(f.id, new_study(f).id)).status_code == 404
    plan = ok(f.a.get(path))
    assert plan["edition_sha256"] != ok(f.a.get(another))["edition_sha256"]
    request = _spec(plan, kind="supplement")
    assert f.a.post(another, json=request).status_code == 409
    assert f.b.post(path, json=request).status_code == 404
    assert f.a.post(path, json=dict(request, confirmation=True)).status_code == 400
    contents = _package(f, path, request)
    assert set(contents) == {"index.html", "tables.json", "SHA256SUMS"}
    table = json.loads(contents["tables.json"])
    assert table["edition"]["sha256"] == plan["edition_sha256"]
    assert table["sections"][0]["rows"][0][0] == "002"
    assert b"<script" not in contents["index.html"]
    assert "请勿直接转交" in contents["index.html"].decode()
    assert b"private reading" not in b"".join(contents.values())
    assert not plan["runs"] and plan["limitations"]


@pytest.mark.parametrize(
    "damage", ["document", "position", "citation", "result", "book", "warning"]
)
def test_unverifiable_readings_never_produce_an_empty_or_partial_handover(study, damage):
    f = study
    path = _save(f)
    url = path.removesuffix("/handover")
    identity = url.split("/")[-1]
    plan = ok(f.a.get(path))
    with f.service.database.session() as session:
        row = session.get(ReportRow, identity)
        payload = deepcopy(row.payload)
        materials = payload["materials"]
        document = materials["narrative"]
        science = materials["science"]
        block = document["blocks"][0]
        if damage == "document":
            materials["narrative"] = {"title": document["title"], "answer": {"text": "0.2"}}
        elif damage == "position":
            del block["id"]
        elif damage == "citation":
            materials["judgment_citations"] = [dict(claim_path="lost", record_id="r")]
        elif damage == "result":
            science["results"] = [dict(
                uses=[block["id"], "lost"], run_id="r", manifest="rates.science.json",
                item=dict(
                    key="rate", position=0, label="比例", kind="rate", fields={"point": "x"},
                    values={"point": 0.2}, relations=[], references=[], diagnostics=[],
                    source=dict(run_id="r", artifact_name="rates.csv", sha256="s", role="data"),
                ),
            )]
        elif damage == "book":
            science["editions"] = [dict(
                id="coding", revision=1, title="编码", series="series", recorded_by="author",
                scope=None, unresolved=None, source_labels=[], row_count=None, table_sha256=None,
                criterion=None, review={}, choices=[], passages=["lost"],
            )]
        else:
            science["calculations"] = [dict(
                run_id="r", title="计算", language="python", script_sha256="s",
                scripts={}, environment={}, inputs=[], artifacts={},
                unassigned=[dict(affects="membership", severity="warning", message="检查成员")],
            )]
        row.payload = payload
        session.commit()
    assert f.b.get(path).status_code == 404
    assert ok(f.a.get(url))["html"] == "private reading"
    for response in (
        f.a.get(path),
        f.a.get(path + "/item", params={"fingerprint": plan["fingerprint"]}),
        f.a.post(path, json=_spec(plan, kind="supplement")),
        f.a.post(path, json=_spec(plan)),
        f.a.post(url + "/text", json=op(
            path="title", field="title", before="标记的分布", after="新版标题",
        )),
    ):
        assert response.status_code == 409, response.text[:200]
        assert "原版 HTML" in response.json()["detail"]
        assert "检查成员" not in response.text
    with f.service.database.session() as session:
        assert session.get(ReportRow, identity).payload == payload


def test_project_is_opt_in_frozen_and_step_specific(study):
    f = study
    raw = upload(f, "n\n11\n")
    mounted = dict(kind="upload", file_id=raw["id"], name="raw")
    first = run(f, """from pathlib import Path
stage = Path('stage')
stage.mkdir()
(stage / 'x.csv').write_text(Path('files/raw').read_text() + '19\\n')
Path('outputs/x.csv').write_bytes((stage / 'x.csv').read_bytes())
Path('outputs/omit.csv').write_text('no\\n')""", [mounted])
    assert first.status == "succeeded", first.stderr
    second = run(f, """from pathlib import Path
n = sum(map(int, Path('files/x').read_text().splitlines()[1:]))
Path('outputs/total.csv').write_text(f'sum\\n{n}\\n')""",
        [dict(name="x", kind="artifact", run_id=first.id, artifact_name="x.csv")])
    assert second.status == "succeeded", second.stderr
    unrelated = run(f, "print('SHOULD_NOT_APPEAR')", [])
    path = _save(f, (second, "total.csv"))
    plan = ok(f.a.get(path))
    assert len(plan["runs"]) == 2
    assert "SHOULD_NOT_APPEAR" not in str(plan)
    empty = _package(f, path, _spec(plan))
    notes = empty["README.txt"].decode()
    assert "逐步复核材料" in notes and "若助手答复另附独立复算包" in notes
    assert "受限或未选的文件列为缺口" in notes
    assert b"files/raw" not in b"".join(empty.values())
    assert not any(p.endswith(".csv") or p.endswith("script") for p in empty)
    assert all(r["missing"] and not r["outputs"]
               for r in json.loads(empty["manifest.json"])["runs"])
    keys = [i["key"] for i in plan["items"] if i["selectable"]]
    assert len(keys) == len(plan["items"]) == 8
    mounts = {i["label"]: i for i in plan["items"] if i["label"].startswith("work/files/")}
    assert mounts["work/files/raw"]["role"] == "挂载输入"
    derived = mounts["work/files/x"]
    assert "来自 step-01 的产物，可能保留原值" in derived["role"]
    partial = _package(f, path, _spec(plan, keys=[derived["key"]]))
    assert "step-01/work/files/raw" not in partial
    assert partial["step-02/work/files/x"].startswith(b"n\n11\n")
    for selection in [[keys[0]] * 2, ["unknown"]]:
        assert f.a.post(path, json=_spec(plan, keys=selection)).status_code == 400
    assert f.a.post(path, json=dict(_spec(plan, keys=keys), confirmation=False)).status_code == 400
    files = _package(f, path, _spec(plan, keys=keys))
    assert files["README.txt"] == empty["README.txt"]
    assert "允许在 /work 下新建临时文件和目录" in notes and "分别挂载为只读" in notes
    assert not any("/stage/" in name for name in files)
    assert files["step-01/work/files/raw"] == b"n\n11\n"
    assert files["step-02/work/files/x"] == b"n\n11\n19\n"
    assert files["step-02/work/script"] == second.code.encode()
    combined = b"".join(files.values())
    assert all(k.encode() not in combined for k in (raw["id"], f.id, first.id, unrelated.id))
    manifest = json.loads(files["manifest.json"])
    a, b = manifest["runs"]
    assert not a["missing"] and not b["missing"]
    assert [x["name"] for x in a["outputs"]] == ["x.csv"]
    assert b["sources"] == [dict(
        step="step-01", output="x.csv", subset=False, mount="x", sha256=a["outputs"][0]["sha256"]
    )]
    for item in plan["items"]:
        url = path + "/" + item["key"]
        assert f.a.get(url, params=dict(fingerprint="wrong")).status_code == 409
        query = dict(fingerprint=plan["fingerprint"])
        assert f.b.get(url, params=query).status_code == 404
        response = f.a.get(url, params=query)
        assert response.headers["content-type"].startswith("text/plain")
        assert hashlib.sha256(response.content).hexdigest() == item["sha256"]
    (code._root(f.service, f.id, first.id) / "script").write_bytes(b"changed")
    assert f.a.post(path, json=_spec(plan, keys=keys)).status_code == 409
    after = ok(f.a.get(path))
    assert all(s["limitations"] for s in after["runs"])
    assert any(i["selectable"] and i["label"] == "work/script" for i in after["items"])


def test_derived_selections_keep_their_own_source_permissions(study):
    from tests.fixtures.knowledge import SECRET, lend, read

    table, _ = lend(study)
    f = new_study(study)
    borrowed = read(f, table)["table"]["complete_file"]
    first = run(f, """from pathlib import Path
Path('outputs/a.csv').write_bytes(next(Path('files').iterdir()).read_bytes())""", [borrowed])
    other = run(f, """open('outputs/a.csv','w').write('n\\n11\\n19\\n')""", [])
    second = run(f, "open('outputs/check.txt','w').write('1')", [
        dict(kind="artifact", name=name, run_id=run_id, artifact_name="a.csv", row_indices=[1])
        for name, run_id in (("from_loan", first.id), ("other", other.id))
    ])
    assert second.status == "succeeded", second.stderr
    path = _save(f, (second, "check.txt"))
    plan = ok(f.a.get(path))
    mounts = {i["label"]: i for i in plan["items"]}
    denied = mounts["work/files/from_loan"]
    assert not denied["selectable"] and not denied["preview"] and "上游" in denied["reason"]
    assert f.a.post(path, json=_spec(plan, keys=[denied["key"]])).status_code == 400
    allowed = mounts["work/files/other"]
    assert allowed["selectable"] and "产物选区" in allowed["role"]
    keys = [i["key"] for i in plan["items"] if i["selectable"]]
    files = _package(f, path, _spec(plan, keys=keys))
    assert SECRET not in str(plan) and SECRET.encode() not in b"".join(files.values())
    assert files[allowed["step"] + "/work/files/other"].splitlines() == [b"n", b"19"]


def test_literal_project_args_directory_and_sensitive_files(study):
    f = study
    text = b"from pathlib import Path\nPath('counts.csv').write_text('n\\n2\\n')"
    data = packed(("src/a.py", text), ("src/empty/", b""), ("other", b"unrelated"))
    project = ok(send(f.a, f.id, data))["project"]
    argv = ["python", "a.py", "one argument"]
    result = code.execute(
        f.service, f.owner, f.id, op(
            title="project", language="python",
            project=dict(project_id=project["id"], revision=project["revision"],
                         cwd="src", paths=["src"], argv=argv),
        ),
    )
    assert result.status == "succeeded", result.stderr
    blocked = run(f, "# api_key='sensitive'\nopen('outputs/x.txt','w').write('1')", [])
    path = _save(f, (result, "project/src/counts.csv"), (blocked, "x.txt"))
    plan = ok(f.a.get(path))
    secret, = [i for i in plan["items"] if not i["selectable"]]
    assert secret["role"] == "程序" and not secret["preview"]
    assert f.a.get(path + "/" + secret["key"],
                   params={"fingerprint": plan["fingerprint"]}).status_code == 404
    assert f.a.post(path, json=_spec(plan, keys=[secret["key"]])).status_code == 400
    all_keys = [i["key"] for i in plan["items"] if i["selectable"]]
    files = _package(f, path, _spec(plan, keys=all_keys))
    assert json.loads(files["step-01/command.json"])["argv"] == argv
    assert files["step-01/work/project/src/a.py"] == text
    assert "step-01/work/project/src/empty/" in files
    payload = b"".join(files.values())
    assert b"unrelated" not in payload and b"sensitive" not in payload
    assert b"one argument" not in b"".join(_package(f, path, _spec(plan)).values())


def test_borrowed_table_cannot_be_released_via_a_recovery_file_or_printed_value(study):
    from grammosaic.assistant.tools.handlers.code import CodeExecute, CodeTools
    from grammosaic.assistant.tools.types import Invocation
    from tests.fixtures.knowledge import SECRET, lend, read

    table, _ = lend(study)
    f = new_study(study)
    mount = read(f, table)["table"]["complete_file"]
    original = run(
        f,
        "from pathlib import Path\n"
        "Path('outputs/entry.csv').write_bytes(next(Path('files').iterdir()).read_bytes())\n"
        "raise SystemExit(1)",
        [mount],
    )
    assert original.status == "failed" and original.recovery_files
    script = "open('outputs/count.txt','w').write('1')"
    retry = run(f, script, [
        dict(name="resume.csv", kind="recovery_file", run_id=original.id, filename="entry.csv")
    ])
    tools = CodeTools()
    tools.service = f.service
    tools._code_analysis = lambda *_: None
    tools.references = lambda *_: None
    tools.saved_result = lambda ctx, key: ctx.results[key]
    ctx = Invocation(f.owner, f.id, {}, results={})
    first = tools.code_execute(ctx, CodeExecute(
        title="原表", language="python", files=[mount],
        code="from pathlib import Path\nprint(next(Path('files').iterdir()).read_text())",
    ))
    assert SECRET in first["value"]["stdout"]
    ctx.results["E1"] = dict(tool="code.execute", data=first, result_ref="E1", status="ok")
    second = tools.code_execute(ctx, CodeExecute(
        title="读回", language="python", code=script,
        input_refs=[dict(name="selected", reference="E1#/data/value/stdout")],
    ))
    result = code.read_run(f.service, f.owner, f.id, second["value"]["id"])
    assert result.source_refs[0]["locations"][0]["id"] == first["value"]["id"]
    path = _save(f, (retry, "count.txt"), (result, "count.txt"))
    plan = ok(f.a.get(path))
    denied = [item for item in plan["items"] if not item["selectable"]]
    assert len(denied) == 2 and all("上游" in item["reason"] for item in denied)
    keys = [i["key"] for i in plan["items"] if i["selectable"]]
    project = _package(f, path, _spec(plan, keys=keys))
    assert SECRET not in str(plan)
    assert SECRET.encode() not in b"".join(project.values())
    assert all(r["missing"] for r in json.loads(project["manifest.json"])["runs"])


def test_runtime_versions_do_not_make_other_addresses_shareable():
    from grammosaic.research.report_project import Candidate

    content = b'{"packages":{"curand":"10.4.0.35"}}'
    for name in ("environment.json", "work/input.json"):
        entry = Candidate("step", name, "", content)
        entry.inspect(set(), [])
        assert bool(entry.reason) == (name == "work/input.json")
    for private in ["/run/secrets", "http://host.internal/path", "http://127.0.0.1:321/path"]:
        entry = Candidate("step", "work/script", "", private.encode())
        entry.inspect(set(), [])
        assert entry.reason and not entry.preview


def test_multiline_project_command_is_shareable_without_relaxing_path_checks(study):
    f = study
    project = ok(send(f.a, f.id, packed(("data.txt", b"2\n"))))["project"]
    argv = [
        "python", "-c",
        "from pathlib import Path\nval = Path('data.txt').read_text()\n"
        "if val:\n    Path('n.txt').write_text(val)",
    ]
    result = code.execute(
        f.service, f.owner, f.id, op(
            title="逐行核对", language="python",
            project=dict(project_id=project["id"], revision=project["revision"], argv=argv),
        ),
    )
    assert result.status == "succeeded", result.stderr
    path = _save(f, (result, "project/n.txt"))
    plan = ok(f.a.get(path))
    command, = [i for i in plan["items"] if i["label"] == "command.json"]
    assert command["selectable"]
    files = _package(f, path, _spec(plan, keys=[command["key"]]))
    assert json.loads(files["step-01/command.json"])["argv"] == argv


def test_export_checks_decoded_commands_but_preserves_literal_paths_in_user_files():
    from grammosaic.research.report_project import Candidate

    for text in [
        r"C:\notes", r"D:\temp", r"E:\records", "if ok:\napi_key='sensitive'",
        "Host:\n127.0.0.1", "Host:\n10.10.10.10", "Host:\t192.168.1.2",
    ]:
        for path in ("command.json", "work/input.json", "environment.json", "work/cases.json"):
            descriptor = {"argv": ["python", "-c", text]}
            if path == "environment.json":
                descriptor["packages"] = {"curand": "10.4.0.35"}
            data = json.dumps(descriptor).encode()
            item = Candidate("step", path, "", data)
            item.inspect(set(), [])
            assert item.reason and not item.preview
        for path in ("work/script", "work/project/command.json", "work/files/args.json"):
            item = Candidate("step", path, "", text.encode())
            item.inspect(set(), [])
            assert item.reason and not item.preview
