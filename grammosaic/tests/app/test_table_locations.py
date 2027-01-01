"""Receipt pointers, frozen citations and reverse links identify the same original cell."""

from io import BytesIO

import pytest

from grammosaic.app.reports import read_report
from grammosaic.errors import InvalidInputError
from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.objects import RecordTarget
from grammosaic.research.records import read as read_record
from tests.fixtures.assistant.report_author import draft, writing_task
from tests.fixtures.knowledge import coding, entry, ok, read, run, save, study, upload  # noqa: F401
from tests.fixtures.workspace import op


def test_reordered_neighbor_cell_round_trip(study):  # noqa: F811
    f = study
    body = "language,category,why\nA,Y,first\nB,Y,second\nC,N,third\nD,Y,last\n"
    uploaded = upload(f, body)
    (edition,) = save(f, coding(dict(kind="upload", file_id=uploaded["id"])))
    result = run(f, f"open('outputs/data.csv', 'w').write({body!r})", [])
    assert result.status == "succeeded", result.error
    tables = [
        edition["target"],
        dict(kind="upload", id=uploaded["id"], version=uploaded["sha256"]),
        dict(kind="code", id=result.id, artifact_name="data.csv"),
    ]
    tools, ctx, events = writing_task(f.a, f.config, ok(f.a.get(f.root)))

    def call(name, **args):
        response = tools.call(ctx, name, args)
        assert response.status == "ok", response.error
        if name != "workspace.report.generate":
            assert events.write(
                ctx.task_id,
                ctx.task_generation,
                "tool_completed",
                {},
                artifact=response.model_dump(mode="json"),
            )
        return response

    def trace(target):
        return ok(f.a.post(f.root + "/evidence/trace", json=target))

    refs = {}
    for table in tables:
        selected = dict(table, row_indices=[3, 1], column="category")
        response = call("workspace.read", part="evidence", target=selected)
        original = response.data["evidence"]["original"]["table"]
        assert original["row_indices"] == [3, 1]
        assert original["rows"] == [["D", "Y", "last"], ["B", "Y", "second"]]
        raw = response.model_dump(mode="json")
        base = "/data/evidence/original/table"
        assert cited_objects(raw) == [RecordTarget(**selected)]
        assert cited_objects(raw, base + "/columns/1") == [RecordTarget(**table)]
        assert cited_objects(raw, base + "/rows") == [RecordTarget(**table, row_indices=[3, 1])]
        if table["kind"] == "knowledge":
            assert cited_objects(raw, "/data/evidence/original/text") == [RecordTarget(**table)]
        assert cited_objects(raw, base + "/rows/1") == [RecordTarget(**table, row_indices=[1])]
        cell = RecordTarget(**table, row_indices=[1], column="why")
        pointer = base + "/rows/1/2"
        assert cited_objects(raw, pointer) == [cell]
        refs[response.result_ref + "#" + pointer] = cell

    note = call(
        "research.record.save",
        **op(
            title="判读出处",
            basis="inference",
            record_type="finding",
            judgment_kind="interpretation",
            summary="B 的出处为 second。",
            content="B 的出处为 second。",
            evidence_refs=list(refs),
        ),
    )
    record = read_record(f.service, f.owner, f.id, note.data["value"]["id"])
    assert record.evidence_objects == list(refs.values())
    doc = draft(next(iter(refs)))
    doc["blocks"][0]["claims"][0].update(text=record.content, evidence_refs=list(refs))
    generate = "workspace.report.generate"
    rid = call(generate, report=doc).data["value"]["report_id"]
    call("workspace.report.read", report_id=rid, reading="body")
    call(generate, report_id=rid, complete=True)
    report = read_report(f.service, f.owner, f.id, rid)
    assert {e.reference: e.workbench_objects for e in report.materials.evidence} == {
        ref: [target] for ref, target in refs.items()
    }

    def cited_by(reading):
        return {
            t["id"]
            for link in reading["uses"]
            if (t := link["target"])["kind"] in {"report", "record"}
        }

    for target in refs.values():
        cell = target.model_dump(exclude_none=True)
        reread = trace(cell)
        assert reread["original"]["table"]["rows"] == [["B", "Y", "second"]]
        assert cited_by(reread) == {record.id, rid}
        assert not cited_by(trace(dict(cell, column="category")))
        assert not cited_by(trace(dict(cell, row_indices=[3])))


def test_quote_from_a_reread_retains_one_cell_and_not_the_enclosing_statement(study):  # noqa: F811
    f = study
    uploaded = upload(f, "language,category,why\nA,Y,first\nB,N,second\nC,Y,third\n")
    (edition,) = save(f, coding(dict(kind="upload", file_id=uploaded["id"])))
    tools, ctx, events = writing_task(f.a, f.config, ok(f.a.get(f.root)))

    def call(name, **args):
        response = tools.call(ctx, name, args)
        assert response.status == "ok", response.error
        assert events.write(
            ctx.task_id, ctx.task_generation, "tool_completed", {},
            artifact=response.model_dump(mode="json"),
        )
        return response

    table = call(
        "workspace.read", part="evidence",
        target=dict(edition["target"], row_indices=[2, 0], column="category"),
    )
    ref = table.result_ref + "#/data/evidence/original/table/rows/1/2"
    reread = call("evidence.result", result_ref=ref)
    assert reread.data["value"] == "first"
    selected = dict(kind="passage", id=reread.result_ref, pointer="/data/value")

    def note(quote):
        return entry(selected, sources=[dict(target=selected, quote=quote)])

    for word in ("Y", "third", "无依据记为 ?"):
        assert f.a.post(f.base, json=op(entries=[note(word)])).status_code == 400
    (saved,) = save(f, note("first"))
    (source,) = read(f, saved)["sources"]
    assert source["excerpt"] == "first"
    assert source["target"] == dict(edition["target"], row_indices=[0], column="why")
    assert source["address"]["rows"] == [0] and source["address"]["field"] == "why"


def test_workbook_cell_keeps_the_sheet_and_original_offset(study):  # noqa: F811
    from openpyxl import Workbook

    f = study
    book = Workbook()
    book.active.title = "A"
    for sheet in (book.active, book.create_sheet("B")):
        sheet.append(["language", "form"])
        sheet.append(["first", "other"])
        sheet.append(["second", "same"])
    body = BytesIO()
    book.save(body)
    uploaded = upload(f, body.getvalue(), "forms.xlsx")
    tools, ctx, events = writing_task(f.a, f.config, ok(f.a.get(f.root)))
    sources = []
    for sheet, offset in [("A", 0), ("B", 0), ("B", 1)]:
        response = tools.call(ctx, "research.files", {
            "file_id": uploaded["id"], "offset": offset, "sheet": sheet,
        })
        assert response.status == "ok", response.error
        assert events.write(
            ctx.task_id, ctx.task_generation, "tool_completed", {},
            artifact=response.model_dump(mode="json"),
        )
        pointer = f"/data/value/rows/{1 - offset}/1"
        target = dict(kind="passage", id=response.result_ref, pointer=pointer)
        (note,) = save(f, entry(target, sources=[dict(target=target, quote="same")]))
        (source,) = read(f, note)["sources"]
        assert source["address"]["sheet"] == sheet
        assert source["address"]["rows"] == [1]
        assert source["address"]["field"] == "form"
        sources.append(source["key"])
    assert sources[0] != sources[1] == sources[2]


def test_duplicate_header_remains_readable_but_cannot_support_a_unique_citation(study):  # noqa: F811
    f = study
    uploaded = upload(f, "language,code,code\nA,Y,N\n")
    tools, ctx, events = writing_task(f.a, f.config, ok(f.a.get(f.root)))
    response = tools.call(ctx, "research.files", {"file_id": uploaded["id"]})
    assert response.status == "ok" and response.data["value"]["rows"] == [["A", "Y", "N"]]
    assert events.write(
        ctx.task_id, ctx.task_generation, "tool_completed", {},
        artifact=response.model_dump(mode="json"),
    )
    pointer = "/data/value/rows/0/2"
    ref = response.result_ref + "#" + pointer
    selected = dict(kind="passage", id=response.result_ref, pointer=pointer)
    result = f.a.post(f.base, json=op(entries=[entry(selected)]))
    assert result.status_code == 400
    for tool, args in (
        ("research.record.save", op(
            title="原文", basis="inference", record_type="finding", judgment_kind="interpretation",
            summary="编码值 N", content="编码值 N", evidence_refs=[ref],
        )),
        ("workspace.report.generate", {"report": draft(ref)}),
    ):
        rejected = tools.call(ctx, tool, args)
        assert rejected.status == "error", rejected
        assert "唯一" in str(rejected.error), rejected.error
    assert tools.call(ctx, "evidence.result", {"result_ref": ref}).data["value"] == "N"


def test_json_field_pointer_and_trace_preserve_escaped_keys(study):  # noqa: F811
    f = study
    body = '{"a/~":[{"value~1/b":7}],"unused":8}'
    result = run(f, f"open('outputs/data.json', 'w').write({body!r})", [])
    assert result.status == "succeeded", result.error
    tools, ctx, _ = writing_task(f.a, f.config, ok(f.a.get(f.root)))
    artifact = dict(run_id=result.id, name="data.json")
    base = dict(kind="code", id=result.id, artifact_name="data.json")
    parent = "/a~1~0"
    suffix = "/0/value~01~1b"
    expected = RecordTarget(**base, pointer=parent + suffix)
    for name, args, path in [
        ("code.artifact", dict(artifact, json_fields=["a/~"]), "/data/value/fields" + parent),
        ("code.artifact", dict(artifact, pointer=parent), "/data/value/part"),
        ("code.artifact", dict(artifact, pointer=""), "/data/value/part" + parent),
        (
            "workspace.read",
            dict(part="evidence", target=dict(base, pointer=parent)),
            "/data/evidence/original/value",
        ),
    ]:
        response = tools.call(ctx, name, args)
        assert response.status == "ok", response.error
        raw = response.model_dump(mode="json")
        assert cited_objects(raw, path + suffix) == [expected]
        assert not cited_objects(raw, path + "/1")
        assert not cited_objects(raw, path + "/0/value~1~1b")
    trace = ok(f.a.post(f.root + "/evidence/trace", json=expected.model_dump()))
    assert trace["original"]["value"] == 7


@pytest.mark.parametrize("source", ["trace", "selection", "saved", "chart", "upload"])
def test_invalid_positions_never_widen_or_fall_back_to_a_receipt(source):
    table = dict(
        columns=["k", "k", " ", "v"], row_indices=[5, 2], rows=[["a", "b", "", "x"], ["a", "b"]]
    )
    code = dict(kind="code", id="run", artifact_name="data.csv")
    path = "/data/value"
    raw = dict(result_ref="result:owned", tool="code.artifact")
    if source == "trace":
        target = dict(kind="knowledge", id="edition", row_indices=[5, 2])
        evidence = dict(target=target, original=dict(table=table))
        raw.update(tool="workspace.read", data=dict(evidence=evidence))
        path = "/data/evidence/original/table"
    elif source == "selection":
        value = dict(run_id="run", name="data.csv", selection=table)
        raw.update(data=dict(value=value))
        path += "/selection"
    elif source == "saved":
        value = dict(id="run", saved_tables=[dict(table, name="data.csv")])
        raw.update(tool="code.read", data=dict(value=value))
        path += "/saved_tables/0"
    elif source == "chart":
        origin = dict(run_id="run", artifact_name="data.csv", row_indices=[5, 2])
        mark = dict(id="m", sources=[dict(reference=origin, selection=table)])
        value = dict(run_id="chart", name="a.view.json", visual_selection=dict(items=[mark]))
        raw.update(data=dict(value=value))
        path += "/visual_selection/items/0/sources/0/selection"
    else:
        value = dict(
            format="csv",
            file={"id": "upload", "sha256": "a" * 64},
            row_numbers=[7, 4],
            columns=table["columns"],
            rows=table["rows"],
        )
        raw.update(tool="research.files", data=dict(value=value))
    for ambiguous in ("0/0", "0/1", "0/2"):
        with pytest.raises(InvalidInputError):
            cited_objects(raw, path + "/rows/" + ambiguous, for_write=True)
    for invalid in ["0/0", "0/1", "0/2", "0/4", "1/3", "2", "-1", "01", "0/-1", "0/3/0"]:
        assert not cited_objects(raw, path + "/rows/" + invalid), invalid
    (cell,) = cited_objects(raw, path + "/rows/0/3")
    assert cell.row_indices == [5] and cell.column == "v"
    if source in {"selection", "saved", "chart"}:
        assert cell == RecordTarget(**code, row_indices=[5], column="v")


def test_named_fields_use_exact_pointer_tokens_and_require_an_unambiguous_name():
    page = dict(
        collection="study",
        id="edition",
        columns=["a/~", "b", "b", " "],
        records=[dict(index=9, values={"a/~": "x", "b": "y", " ": "z"})],
    )
    raw = {"tool": "knowledge.rows", "data": {"value": page}}
    path = "/data/value/records/0/values/"
    assert cited_objects(raw, path + "a~1~0") == [
        RecordTarget(kind="knowledge", id="edition", row_indices=[9], column="a/~")
    ]
    for token in ("b", " ", "a~1~", "other"):
        assert not cited_objects(raw, path + token)
    for ambiguous in ("b", " "):
        with pytest.raises(InvalidInputError):
            cited_objects(raw, path + ambiguous, for_write=True)
    page["collection"] = "personal"
    assert not cited_objects(raw, path + "b", for_write=True)


def test_unrelated_rows_and_empty_tables_do_not_require_original_coordinates():
    value = dict(rows=[["x"]], format="xlsx", sheet="Sheet", file=dict(id="u", sha256="a"))
    for tool in ("research.files", "knowledge.compare", "data.read", "code.artifact"):
        raw = {"tool": tool, "data": {"value": value}}
        path = "/data/value/rows/0/0"
        assert cited_objects(raw, path, for_write=True) == cited_objects(raw, path)
    value.update(format="csv", rows=[])
    raw = {"tool": "research.files", "data": {"value": value}}
    assert not cited_objects(raw, "/data/value/rows", for_write=True)


def test_original_readers_reject_a_missing_or_ambiguous_cell(study):  # noqa: F811
    f = study
    body = "lang,code,code, ,note\nA,a,b,c,d\nB,a,b,c\n"
    uploaded = upload(f, body)
    result = run(f, f"open('outputs/data.csv', 'w').write({body!r})", [])
    assert result.status == "succeeded", result.error
    for table in [
        dict(kind="upload", id=uploaded["id"], version=uploaded["sha256"]),
        dict(kind="code", id=result.id, artifact_name="data.csv"),
    ]:
        for column in ("code", " ", "note", "missing"):
            target = dict(table, row_indices=[1, 0], column=column)
            assert f.a.post(f.root + "/evidence/trace", json=target).status_code == 400
        valid = dict(table, row_indices=[0], column="note")
        reading = ok(f.a.post(f.root + "/evidence/trace", json=valid))
        assert reading["original"]["table"]["rows"][0][-1] == "d"


def test_upload_original_numbers_must_agree_even_when_only_saved_source_retains_them():
    value = dict(
        format="tsv",
        file=dict(id="upload", sha256="a" * 64),
        columns=["k", "v"],
        rows=[["A", "x"], ["A", "y"]],
        offset=1,
        source={"row_citation": {"rows": [4, 8]}},
    )
    raw = {"tool": "research.files", "data": {"value": value}}
    path = "/data/value/rows/1/1"
    (cell,) = cited_objects(raw, path, for_write=True)
    assert cell.row_indices == [6] and cell.column == "v"
    value["row_numbers"] = [4, 7]
    assert not cited_objects(raw, path)
    with pytest.raises(InvalidInputError):
        cited_objects(raw, path, for_write=True)
