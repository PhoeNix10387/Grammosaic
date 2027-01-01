"""Test the full path to a frozen draft, and portable bytes without an origin account."""
# ruff: noqa: F401,F811

import csv
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from jsonschema import Draft202012Validator

from grammosaic.app.reports import read_report
from grammosaic.assistant.tools.knowledge_bindings import unbind
from grammosaic.assistant.tools.native_schema import function_parameters
from grammosaic.research.quantity_readings import cited_quantities, quantity_text
from tests.fixtures.assistant.advice import driver
from tests.fixtures.assistant.report_author import draft, writing_task
from tests.fixtures.knowledge import (
    SCRIPT,
    command,
    make_run,
    new_study,
    ok,
    question,
    save,
    study,
    upload,
)
from tests.fixtures.workspace import create, op


def test_all_assistant_parameters_and_open_column_names():
    d = driver()
    for name in d.tools.tools:
        if name.startswith("knowledge."):
            for strict in [True, False]:
                Draft202012Validator.check_schema(
                    function_parameters(d.tool_schema(name), strict=strict)
                )
    data = {
        "entries": [
            {
                "kind": "coding",
                "title": "早表",
                "statement": "按原列保留。",
                "table": {
                    "unit": "variety",
                    "key": ["id"],
                    "fields": [{"column": col, "meaning": col} for col in ["id", "#x/ø"]],
                    "unknown": [{"column": "#x/ø", "codes": ["?"]}],
                    "origin": {"kind": "manual", "records": [["01", "?"], ["02", 0]]},
                },
            }
        ]
    }
    schema = function_parameters(d.tool_schema("knowledge.save"), strict=False)
    Draft202012Validator(schema).validate(data)
    tbl = unbind("knowledge.save", data)["entries"][0]["table"]
    assert tbl["origin"]["records"] == [{"id": "01", "#x/ø": "?"}, {"id": "02", "#x/ø": 0}]
    assert tbl["unknown"] == {"#x/ø": ["?"]}
    assert unbind("knowledge.rows", {"match": [dict(column="id", value="01")]}) == {
        "match": {"id": "01"}
    }
    with pytest.raises(ValueError):
        unbind(
            "knowledge.contrast",
            {"left": {"where": [dict(column="x", value=i) for i in ("a", "b")]}},
        )
    data["entries"][0]["table"]["origin"]["records"][0].append("unidentified")
    with pytest.raises(ValueError):
        unbind("knowledge.save", data)


def table(rows):
    return dict(
        kind="coding",
        title="两组对应",
        statement="区分与同称",
        scope="有明确记录的社会",
        unresolved="是否同一变体",
        table=dict(
            unit="社会",
            key=["key"],
            fields=dict(key="社会标识", lang="语言标识", g="判读", value="记录", w="权重"),
            unknown={"value": ["?"]},
            origin=dict(
                kind="manual",
                records=[
                    dict(zip(["key", "lang", "g", "value", "w"], r, strict=True)) for r in rows
                ],
            ),
        ),
    )


def example(f):
    rows = [
        ("01", "a", "A", "1", 1),
        ("02", "a", "B", "0", 3),
        ("03", "b", "B", "2", 1),
        ("04", "c", "B", "?", 3),
    ]
    a, b = save(
        f,
        table(rows),
        table([rows[2], ("02", "a", "A", "0", 1), rows[0], ("04", "c", "B", "1", 2)]),
    )

    def spec(i, label):
        return dict(
            id=i["id"],
            label=label,
            outcome="value",
            language="lang",
            group=dict(column="g", reference="B", comparison="A"),
        )

    return (
        a,
        b,
        dict(
            question="所选两组的差别",
            event="1",
            key_alignment={"basis": "两次判读按同一份社会名录的编号登记。"},
            left=spec(a, "初读"),
            right=spec(b, "复读"),
            changed_conditions=["判据", "资料"],
        ),
    )


def test_chart_and_report_follow_recorded_code_meanings(study):
    f = study
    data = table([("01", "a", "A", "1", 1), ("02", "b", "B", "0", 1)])
    labels = [
        dict(column="g", code="A", label="区分组"),
        dict(column="g", code="B", label="同称组"),
        dict(column="value", code="1", label="有偏好"),
    ]
    data["table"]["labels"] = labels
    (a,) = save(f, data)
    spec = dict(id=a["id"], outcome="value", group=dict(column="g", comparison="A", reference="B"))
    params = dict(
        question="两种判据下的比例差",
        event="1",
        left=dict(spec, label="前者"),
        right=dict(spec, label="后者"),
    )
    result = ok(f.a.post(f.base + "/contrast", json=params))
    assert result["left"]["group_labels"] == {"focal": "区分组", "reference": "同称组"}
    assert result["right"]["outcome_label"] == "有偏好"
    packet = dict(tool="knowledge.contrast", result_ref="k", data={"value": result})
    summary = quantity_text(cited_quantities("k", packet, "")[0])
    assert "有偏好（value=1）" in summary and "区分组 1/1 减 同称组 0/1" in summary
    labels.append(dict(column="value", code="1", label="相反含义"))
    assert f.a.post(f.base, json=op(entries=[data])).status_code in {400, 422}


def test_common_denominators_and_narrow_readings(study):
    f = study
    first, second, params = example(f)

    def result(**kw):
        return ok(f.a.post(f.base + "/contrast", json={**params, **kw}))

    value = result()
    assert "records" not in value
    from grammosaic.research.cited_objects import cited_objects

    packet = dict(tool="knowledge.contrast", result_ref="sample", data={"value": value})
    assert {t.column for t in cited_objects(packet) if t.kind == "knowledge"} == {
        "key",
        "value",
        "g",
        "lang",
    }
    assert {
        t.id for t in cited_objects(packet, "/data/value/stages/0") if t.kind == "knowledge"
    } == {first["id"]}
    detailed = result(view="members")
    position = "/data/value/records/0/left/group"
    (group,) = cited_objects({**packet, "data": {"value": detailed}}, position)
    assert group.column == "g" and group.row_indices == [0]
    assert value["membership"]["shared"] == 3 and value["membership"]["right_only"] == 1
    assert value["changes"]["group_changed"] == 1 and value["changes"]["value_changed"] == 0
    assert value["directions"] == [dict(count=1, **{"from": "reference", "to": "focal"})]
    assert [s["estimate"] for s in value["stages"] if s["show"]] == [1, 0.5, 0]
    assert value["left"]["language_ids"] == 2
    assert result(view="right_only")["records"][0]["left"]["excluded_by"] == [
        "undetermined_outcome"
    ]
    assert result(view="group_changed")["records"][0]["key"] == ["02"]
    for stage in value["stages"]:
        for g in stage["groups"]:
            part = dict(stage=stage["stage"], group=g["group"])
            assert result(contribution=part)["matched"] == g["observed_units"]
            assert (
                result(contribution={**part, "numerator": True})["matched"]
                == g["observed_event_count"]
            )
    assert result(view="members", limit=2)["next_offset"] == 2
    for side in ("left", "right"):
        params[side]["weight"] = "w"
    value = result()
    assert len([s for s in value["stages"] if s["show"]]) == 4
    ref = "evidence-x"
    packet = dict(tool="knowledge.contrast", result_ref=ref, data={"value": value})
    root = cited_quantities(ref, packet, "")
    assert len(root) == 4 and root[1].values["focal_denominator_weight"] == 4
    assert root[-1].values["reference_numerator_weight"] == 2
    assert root[-1].values["reference_denominator"] == 2
    assert "加权" in quantity_text(root[-1]) and "-16.67 个百分点" in quantity_text(root[-1])
    assert cited_quantities(ref, packet, "/data/value/stages/3/groups/1/estimate") == [root[2]]
    assert not cited_quantities(ref, packet, "/data/value/stages/99")
    assert not cited_quantities(ref, packet, "/data/value/left")
    for side in ("left", "right"):
        del params[side]["group"]
        del params[side]["weight"]
    simple = result()
    p = cited_quantities(ref, {**packet, "data": {"value": simple}}, "")[0]
    assert "1/3" in quantity_text(p) and "33.33%" in quantity_text(p)
    params["left"]["where"] = {"key": "01"}
    params["right"]["where"] = {"key": "04"}
    empty = result()
    assert empty["fixed_outcome"] is None and empty["membership"]["shared"] == 0
    assert [s["estimate"] for s in empty["stages"] if s["show"]] == [1, 1]


def test_study_contrast_to_report_even_on_reread(study):
    f = study
    first, second, params = example(f)
    q = question(f, "亲属词分类与婚配偏好")
    prior = ok(f.a.post(f.base + "/adopt", json=command(q, first)))
    ok(
        f.a.post(
            f.base + "/review",
            json=op(entries=[dict(id=first["id"], row_indices=[1, 2], accept_rule=True)]),
        )
    )
    tools, ctx, events = writing_task(f.a, f.config, ok(f.a.get(f.root)))

    def call(name, **kw):
        result = tools.call(ctx, name, kw)
        assert result.status == "ok", result.error
        return result

    item = call("knowledge.contrast", **params)
    from grammosaic.research.evidence_readings import storable_selection

    assert events.write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {"tool": "knowledge.contrast", "status": "ok", "result_ref": item.result_ref},
        artifact=storable_selection(item.model_dump(), ctx.results),
    )
    reread = call("evidence.result", result_ref=item.result_ref + "#/data/value")
    report = draft(reread.result_ref)
    report["blocks"][0]["claims"][0]["basis"] = "program_fact"
    generated = call("workspace.report.generate", report=report)
    identity = generated.data["value"]["report_id"]
    before = read_report(f.service, f.owner, f.id, identity)
    assert "1/1 减 B 组 0/2" in before.html
    assert "1/2 减 B 组 0/1" in before.html
    assert "1/2 减 B 组 1/2" in before.html
    assert "3 个社会，2 个语言标识" in before.html
    assert "人工核读编码 2/4" in before.html
    reading = before.materials.evidence[0].quantities[0]
    traced = ok(f.a.post(f.root + "/evidence/trace", json=reading.context["target"]))
    assert traced["original"]["coding_contrast"]["stages"][0]["estimate"] == 1
    assert {link["target"]["id"] for link in traced["inputs"]} >= {first["id"], second["id"]}
    editions = before.materials.science.editions
    assert [i.id for i in editions] == [first["id"], second["id"]]
    assert editions[0].choices[0]["decision_id"] == prior["id"] and not editions[1].choices
    ok(f.a.post(f.base + "/adopt", json=command(q, second, prior)))
    ok(f.a.post(f.base + "/review", json=op(entries=[dict(id=first["id"], row_indices=[0])])))
    after = read_report(f.service, f.owner, f.id, identity)
    assert after.materials.science.editions == editions and after.html == before.html


def archive(f, item, **options):
    r = f.a.post(f.base + "/export", json=dict(id=item["id"], **options))
    assert r.status_code == 200, r.text[:400]
    assert (
        r.headers["content-type"] == "application/zip" and "no-store" in r.headers["cache-control"]
    )
    with ZipFile(io.BytesIO(r.content)) as z:
        data = {path: z.read(path) for path in z.namelist()}
    assert {
        line.split("  ")[1]: line.split("  ")[0]
        for line in data["SHA256SUMS"].decode().splitlines()
    } == {
        key: hashlib.sha256(content).hexdigest()
        for key, content in data.items()
        if key != "SHA256SUMS"
    }
    contents = b"".join(data.values())
    for secret in (f.owner, f.id, "DO_NOT_SEND", str(Path.home()), str(f.config.runtime_root)):
        assert secret.encode() not in contents
    return json.loads(data["edition.json"]), data


def test_authorised_download_without_origin(study, tmp_path):
    f = study
    item, original = make_run(f)
    upload(f, "secret\nDO_NOT_SEND\n", "other.csv")
    data, files = archive(f, item)
    assert set(files) == {"edition.json", "README.txt", "SHA256SUMS", "table.csv", "links.json"}
    assert sorted(data["reproduction"]["missing"]) == [
        "input/labels.csv",
        "input/links.csv",
        "program",
    ]
    assert set(json.loads(files["links.json"])) == {"labels.csv", "links.csv"}
    assert original.id not in str(data) and data["table"]["unknown"] == {"category": ["?"]}
    other = "/api/researches/" + create(f.b)["id"] + "/knowledge/export"
    assert f.b.post(other, json=dict(id=item["id"])).status_code == 404
    keep = dict(
        id=item["id"], include="note", scripts=True, input_files=["labels.csv", "links.csv"]
    )
    full, partial = ok(
        f.a.post(
            f.base + "/retain", json=op(entries=[keep, {**keep, "input_files": ["links.csv"]}])
        )
    )
    next_study = new_study(f)
    ok(f.a.request("DELETE", f.root, json=op(expected_version=ok(f.a.get(f.root))["version"])))
    f = next_study
    assert (
        f.a.post(
            f.base + "/export", json=dict(id=partial["id"], input_files=["labels.csv"])
        ).status_code
        == 404
    )
    edition, pack = archive(
        f,
        full,
        scripts=True,
        input_files=keep["input_files"],
        attribution="资料整理者",
        terms="限本地研究",
    )
    assert (
        edition["reproduction"]["status"] == "inputs_included" and edition["terms"] == "限本地研究"
    )
    assert pack["program/main.py"].decode() == SCRIPT
    # Only the literal test fixture above runs here, with no project imports,
    # environment inheritance, mounted study, stale files or account database.
    work = tmp_path / "empty"
    for sub in ("files", "outputs"):
        (work / sub).mkdir(parents=True)
    for name in keep["input_files"]:
        (work / "files" / name).write_bytes(pack["input/" + name])
    subprocess.run(
        [sys.executable, "-I", "-S", "-c", SCRIPT], cwd=work, env={}, check=True, timeout=30
    )
    raw = (work / "outputs" / "groups.csv").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == edition["table"]["original_sha256"]

    def rows(buf):
        return [
            (r["language"], r["category"], r["why"])
            for r in csv.DictReader(io.StringIO(buf.decode()))
        ]

    assert rows(raw) == rows(pack["table.csv"]) == [("M", "Y", "1"), ("X", "?", "2")]


def test_export_scope_attribution_and_no_ambient_permissions(study):
    f = study
    raw = upload(f, "key,form,hidden\n001,abc,DO_NOT_SEND\n")
    target = dict(kind="upload", id=raw["id"], row_indices=[0], column="form")
    (note,) = save(
        f,
        dict(
            kind="annotation",
            title="词例",
            statement="读作一例。",
            sources=[
                dict(
                    target=target,
                    role="reported",
                    citation="来源第 9 条",
                    described_by="记录人",
                    rights="仅供核读",
                )
            ],
        ),
    )
    result, files = archive(f, note, include="locations")
    assert result["sources"][0]["rights"] == "仅供核读" and not result["sources_without_rights"]
    assert "读作一例" not in str(result) and "excerpt" not in result["sources"][0]
    data, _ = archive(f, note, include="excerpts")
    assert "abc" in str(data["sources"][0]["excerpt"]) and "target" not in data["sources"][0]
    assert f.a.post(f.base + "/export", json=dict(id=note["id"], scripts=True)).status_code == 400
    (blocked,) = save(
        f,
        dict(
            kind="criterion", title="敏感", statement="temporary " + str(Path.home()) + "/private"
        ),
    )
    assert f.a.post(f.base + "/export", json={"id": blocked["id"]}).status_code == 400
