import json

from grammosaic.assistant.tools.handlers.code import table_access
from grammosaic.assistant.tools.handlers.files import upload_reading
from grammosaic.assistant.workflows.tool_feedback import compact


def saved(tool, value):
    if tool == "research.files":
        value = upload_reading(value)
    if tool == "code.artifact" and value.get("run_id") and value["name"].endswith(".csv"):
        rows = (value.get("selection") or {}).get("row_indices")
        value = {**value, **table_access(value["run_id"], value["name"], rows)}
    return {"tool": tool, "status": "ok", "result_ref": "R1", "data": {"value": value}}


def reread(original, path):
    value = original
    for piece in path.strip("/").split("/") if path else []:
        value = value[int(piece)] if isinstance(value, list) else value[piece]
    ref = "R1" + ("#" + path if path else "")
    receipt = {**saved("evidence.result", value), "result_ref": "R2", "input": {"result_ref": ref}}
    return compact(receipt, result_lookup=lambda _: original)["data"]["value"]


def test_review_includes_dissent_and_direct_access_to_the_separate_execution():
    assessment = {"counterexamples": [{"text": "opposite", "sources": ["S1"]}]}
    source = {"id": "S1", "result_ref": "R0", "truncated": True, "scope": {"kind": "text"}}
    run = {"status": "failed", "returncode": 42, "script": "secret code", "stdout": "x" * 5000}
    r = saved("research.review", {
        "sources": [{**source, "selection_sha256": "hash"}], "assessment": assessment,
        "scope": "opinion", "mode": "challenge", "calculation": run,
    })
    r["input"] = {"argument": "original argument"}
    for view in (compact(r), reread(r, "")):
        assert "input" not in view and "secret code" not in json.dumps(view)
        assert view["input_read"]["arguments"]["result_ref"] == "R1#/input"
        value = view["data"]["value"]
        assert value["scope"] == "opinion" and value["sources"] == [source]
        assert value["assessment"] == assessment
        assert value["calculation"]["status"] == "failed"
        ref = value["calculation"]["read"]["arguments"]["result_ref"]
        assert ref == "R1#/data/value/calculation"
        assert reread(r, ref.partition("#")[2]) == run
    assert value == reread(r, "/data/value")


def test_uploaded_page_keeps_identity_and_every_row_and_cell_addressable():
    table = {
        "file": {"id": "u"},
        "format": "csv",
        "columns": ["id", "value"],
        "offset": 30,
        "next_offset": 60,
        "total_rows": 90,
        "rows": [[str(i), "x" * 20000] for i in range(30)],
    }
    r = saved("research.files", table)
    for view in (
        compact(r)["data"]["value"],
        reread(r, "")["data"]["value"],
        reread(r, "/data/value"),
    ):
        assert view["page_rows"] == 30 and view["columns"] == table["columns"]
        assert view["offset"] == 30 and view["total_rows"] == 90
        assert view["complete_file"]["kind"] == "upload"
        assert view["complete_file"]["file_id"] == "u"
        assert len(json.dumps(view)) < 2000
    assert reread(r, "/data/value/rows/29/1") == table["rows"][29][1]
    directory = reread(r, "/data/value/rows")
    assert directory["row_numbers"] == list(range(32, 62))
    assert directory["page_rows"] == 30 and "rows" not in directory
    assert reread(r, "/data/value/rows/29") == table["rows"][29]
    pdf = saved("research.files", {"text": "unabridged source", "format": "pdf"})
    assert compact(pdf)["data"] == pdf["data"]


def test_source_hint_is_conditional_and_does_not_convert_uploaded_values():
    rows = [["a", "w[4];w[8]"], ["b", ""]]
    table = {"file": {"id": "u"}, "columns": ["id", "feature_Source"], "rows": rows}
    r = saved("research.files", table)
    value = compact(r)["data"]["value"]
    assert "For CLDF" in value["source_note"] and "cited_works" in value["source_note"]
    assert "source_note" not in r["data"]["value"]
    assert reread(r, "/data/value/rows") == rows
    ordinary = saved("research.files", {**table, "columns": ["id", "resource"]})
    assert "source_note" not in compact(ordinary)["data"]["value"]


def test_upload_overview_shows_observed_flag_encodings_without_reinterpreting_values():
    table = {
        "file": {"id": "u"},
        "columns": ["id", "sample", "native", "mixed", "empty"],
        "rows": [["a", "false", False, "true", None], ["b", "true", True, "unknown", ""]],
    }
    r = saved("research.files", table)
    assert compact(r)["data"]["value"]["page_boolean_literals"] == {
        "sample": ["false", "true"],
        "native": [False, True],
    }
    assert reread(r, "/data/value/rows") == table["rows"]


def test_large_csv_reopens_as_table_and_explicit_original_remains_exact():
    content = "id,value\r\n" + "".join(f'{i},"two\nlines"\r\n' for i in range(1000))
    r = saved("code.artifact", {"run_id": "run-a", "name": "result.csv", "content": content})
    for view in (
        compact(r)["data"]["value"],
        reread(r, "")["data"]["value"],
        reread(r, "/data/value"),
    ):
        assert view["row_count"] == 1000 and view["columns"] == ["id", "value"]
        assert view["content_ref"] == "R1#/data/value/content"
        assert view["complete_file"]["artifact_name"] == "result.csv"
        assert "content" not in view
    assert reread(r, "/data/value/content") == content
    small = saved(
        "code.artifact", {"run_id": "run-a", "name": "summary.csv", "content": "measure,n\nA,199\n"}
    )
    for view in (compact(small)["data"]["value"], reread(small, "/data/value")):
        assert view["content"] == small["data"]["value"]["content"]
        assert reread(small, view["content_ref"].split("#")[1]) == view["content"]
        mount = view["complete_file"]
        assert mount["kind"] == "artifact" and mount["run_id"] == "run-a"
        assert mount["artifact_name"] == "summary.csv" and mount["name"].endswith(".csv")


def test_small_complete_upload_returns_literal_definitions_only_when_read():
    rows = [["001", "not coded"], ["002", "absent"]]
    table = {"file": {"id": "u"}, "rows": rows, "total_rows": 2, "offset": 0}
    for data in (table, {**table, "total_rows": 3, "next_offset": 2},
                 {**table, "rows": [["k", "a" * 20000], ["k", "v"]]}):
        view = compact(saved("research.files", data))["data"]["value"]
        assert view.get("rows") == (rows if data is table else None)
        assert view["complete_file"]["file_id"] == "u"
        assert "interpretation_note" not in view


def test_narrow_positioned_upload_read_delivers_literal_rows_once_without_expanding_browsing():
    rows = [["001", "NA", "多行\n备注"], ["002", "", "a;b"]]
    for offset, limit, page, direct in (
        (193, 2, rows, True),
        (0, 2, rows, False),
        (193, 30, rows, False),
        (193, 2, [rows[0], ["003", "", "x" * 17_000]], False),
    ):
        original = saved("research.files", {
            "file": {"id": "u"}, "columns": ["key", "value", "note"],
            "rows": page, "offset": offset, "next_offset": offset + 2, "total_rows": 300,
        })
        original["input"] = {"file_id": "u", "limit": limit, "offset": offset}
        view = compact(original)["data"]["value"]
        assert view.get("rows") == (page if direct else None)
        assert view["offset"] == offset and view["total_rows"] == 300
        expanded = reread(original, view["page_rows_ref"].split("#")[1])
        if page == rows:
            assert expanded == page
        else:
            assert expanded["page_rows"] == len(page)
            assert reread(original, "/data/value/rows/1") == page[1]
        assert view["complete_file"]["file_id"] == "u"


def test_one_long_transcription_stays_on_demand_even_if_it_is_the_entire_table():
    text = "a" * 150_000 + "\n尾行"
    original = saved("research.files", {
        "file": {"id": "u"}, "columns": ["id", "transcription"], "total_rows": 1,
        "rows": [["001", text]], "format": "csv", "offset": 0,
    })
    view = compact(original)["data"]["value"]
    assert "rows" not in view and view["page_rows"] == 1
    assert len(json.dumps(view)) < 1024
    assert reread(original, view["page_rows_ref"].split("#")[1])["page_rows"] == 1
    assert reread(original, "/data/value/rows/0") == ["001", text]
    assert reread(original, view["first_row_ref"].split("#")[1] + "/1") == text


def test_large_exact_match_page_uses_issued_addresses_only_in_the_model_view():
    from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
    from grammosaic.research.evidence_readings import resolve

    rows = [["007", "x" * 70_200] for _ in range(21)]
    numbers = list(range(3, 45, 2))
    root = "result:long"
    original = {
        **saved("research.files", {
            "file": {"id": "u", "sha256": "e" * 64}, "format": "tsv", "offset": 0,
            "lookup": {"column": "code", "counts": {"007": 21, "7": 0}, "source_rows": 45},
            "columns": ["code", "text"], "rows": rows, "row_numbers": numbers,
            "source": {"row_citation": {"rows": numbers}}, "total_rows": len(rows),
        }),
        "result_ref": root,
    }
    results = {root: original}
    handles = EvidenceHandles()
    handles.register(original)
    reference = root + "#/data/value/rows"
    raw = {
        "tool": "evidence.result", "status": "ok", "result_ref": "result:large-reread",
        "object_ref": reference, "data": {"value": resolve(results, reference)},
    }
    handles.register(raw)
    view = handles.encode_receipt(compact(raw, result_lookup=results.get))
    assert len(json.dumps(view)) < 2500
    assert view["data"]["value"]["row_numbers"] == numbers
    assert view["data"]["value"]["lookup"]["counts"] == {"007": 21, "7": 0}
    assert view["row_refs"] == [f"E1#/data/value/rows/{i}" for i in range(21)]
    assert resolve(results, handles.decode(view["row_refs"][-1])) == rows[-1]
    assert raw["data"]["value"] == rows == resolve(results, reference)


def test_empty_and_single_uploaded_row_keep_distinct_page_and_whole_file():
    for rows in ([], [["a", 0]]):
        original = saved("research.files", {"file": {"id": "u"}, "rows": rows, "offset": 12})
        view = compact(original)["data"]["value"]
        assert view["rows"] == reread(original, view["page_rows_ref"].split("#")[1]) == rows
        assert view["complete_file"]["file_id"] == "u"
        assert view["complete_file"] == reread(original, "/data/value")["complete_file"]
        assert "first_row_ref" not in view


def test_selected_artifact_rows_can_be_reused_without_changing_their_order():
    selection = {"columns": ["code"], "rows": [[5], [2]], "row_indices": [7, 3]}
    original = saved("code.artifact", {"run_id": "r", "name": "x.csv", "selection": selection})
    view = compact(original)["data"]["value"]
    assert reread(original, view["selection_ref"].split("#")[1]) == selection
    assert reread(original, view["selection"]["rows_ref"].split("#")[1]) == [[5], [2]]
    assert "complete_file" not in view["selection"]
    assert view["selected_file"]["row_indices"] == [7, 3]
    assert "row_indices" not in view["complete_file"]
    assert view["selected_file"]["name"] != view["complete_file"]["name"]


def test_selected_rows_keep_scalar_results_and_locate_lists_by_position_in_this_read():
    members = json.dumps([i for i in range(960) if i % 7])
    other = json.dumps(list(range(150, 1110)))
    rows = [["7", "0.01", members], ["3", "0", other], ["1", "", "[0, 3]"]]
    selection = {"columns": ["group", "rate", "data"], "rows": rows, "row_indices": [6, 2, 0]}
    original = saved("code.artifact", {"run_id": "r", "name": "checks.csv", "selection": selection})
    before = json.dumps(original)
    for value in (
        compact(original)["data"]["value"],
        reread(original, "")["data"]["value"],
        reread(original, "/data/value"),
    ):
        assert value["selected_file"]["row_indices"] == [6, 2, 0]
        assert value["selection"]["rows_ref"] == "R1#/data/value/selection/rows"
        shown = value["selection"]["rows"]
        assert [row[:2] for row in shown] == [row[:2] for row in rows]
        assert shown[-1][-1] == "[0, 3]"
        for i in (0, 1):
            cell = shown[i][2]
            assert cell["json_array_items"] == len(json.loads(rows[i][2]))
            read = cell["original_read"]
            assert read["tool"] == "evidence.result"
            assert read["arguments"]["result_ref"] == f"R1#/data/value/selection/rows/{i}/2"
            assert reread(original, read["arguments"]["result_ref"].split("#")[1]) == rows[i][2]
    assert reread(original, "/data/value/selection") == selection
    assert reread(original, "/data/value/selection/rows") == rows
    assert json.dumps(original) == before


def test_only_json_arrays_are_folded_and_quoted_nonfinite_labels_are_valid():
    labels = ["NaN", "Infinity", "-Infinity"]
    raw = ["[" + "0," * 30 + '{"point":' + token + "}]" for token in labels]
    quoted = json.dumps(labels * 11)
    selection = {
        "columns": ["a", "b", "c", "labels"], "row_indices": [4], "rows": [[*raw, quoted]],
    }
    original = saved("code.artifact", {"run_id": "r", "name": "x.csv", "selection": selection})
    row, = compact(original)["data"]["value"]["selection"]["rows"]
    assert row[:-1] == raw
    assert row[-1]["json_array_items"] == 33
    assert reread(original, "/data/value/selection/rows/0") == [*raw, quoted]


def test_unlabelled_extra_csv_cells_stay_readable_without_a_scientific_label(tmp_path):
    import csv

    from grammosaic.research.code import read_table_selection

    path = tmp_path / "unequal.csv"
    members = json.dumps(list(range(42)))
    with path.open("w", newline="") as file:
        csv.writer(file).writerows([["name"], ["A", members], ["B", "42"]])
    selection = read_table_selection(path, [0, 1]).model_dump(mode="json")
    record = saved("code.artifact", {"run_id": "r", "name": path.name, "selection": selection})
    first = compact(record)["data"]["value"]["selection"]["rows"][0][1]
    ref = first["original_read"]["arguments"]["result_ref"]
    assert reread(record, ref.split("#")[1]) == members
    assert reread(record, "/data/value/selection/rows/1/1") == "42"


def test_upload_directory_and_table_receipts_can_mount_together_without_renaming():
    from grammosaic.research.code import CodeSettings

    uploads = [
        {"id": "u1", "filename": "table.csv"},
        {"id": "u2", "filename": "table.csv"},
        {"id": "u3", "filename": "分组数据.xlsx"},
        {"id": "u4", "filename": "x" * 160 + ".tsv"},
    ]
    receipt = saved("research.files", {"files": uploads})
    directory = compact(receipt)["data"]["value"]
    mounts = [item["complete_file"] for item in directory["files"]]
    for item, mount in zip(uploads, mounts, strict=True):
        page = saved("research.files", {"file": item, "rows": [["A"], ["A"]]})
        assert mount == compact(page)["data"]["value"]["complete_file"]
        assert mount["file_id"] == item["id"]
        assert "complete_file" not in item
    for rid in ("a", "b"):
        run = saved(
            "code.execute", {"id": rid, "status": "succeeded", "artifacts": [{"name": "pairs.csv"}]}
        )
        [mount] = compact(run)["table_mounts"]
        table = saved("code.artifact", {"run_id": rid, "name": "pairs.csv", "content": "id\n1\n"})
        assert mount == reread(table, "/data/value")["complete_file"]
        mounts.append(mount)
    assert len({item["name"] for item in mounts}) == 6
    assert (
        len(
            CodeSettings(title="Reuse", operation_id="mount", language="python", files=mounts).files
        )
        == 6
    )


def test_record_and_discussion_point_to_the_same_exact_file_locations():
    from grammosaic.assistant.workflows.code_feedback import code_target_reads
    from grammosaic.research.cited_objects import original_reader

    base = {"kind": "code", "id": "run", "artifact_name": "table.csv"}
    targets = [
        {**base, "row_indices": [9, 4]},
        {**base, "row_indices": [4], "column": "numerator"},
        {**base, "artifact_name": "study.json", "pointer": "/effects/3"},
        {**base, "artifact_name": "figure.view.json", "selection_ids": ["b", "a"]},
        {**base, "version": "confirmed"},
        {"kind": "code", "id": "run", "pointer": "/stdout"},
    ]
    reads = code_target_reads(targets + targets)
    run = {"tool": "code.read", "arguments": {"run_id": "run"}}
    assert reads.count(run) == 1
    exact = [item for item in reads if item != run]
    assert exact == [original_reader(t) for t in targets]
    assert exact[0]["arguments"]["row_indices"] == [9, 4]
    assert exact[2]["arguments"]["pointer"] == "/effects/3"
    assert exact[3]["arguments"]["selection_ids"] == ["b", "a"]
    for index in (1, 4, 5):
        assert exact[index] == {
            "tool": "workspace.read",
            "arguments": {"part": "evidence", "target": targets[index]},
        }


def test_large_declarations_retain_complete_independent_rereads():
    schema = {"manifest_id": "m", "tables": [{"url": "source.csv", "columns": ["field"] * 5000}]}
    original = saved("research.files", {"files": [{"id": "m"}], "table_schemas": [schema]})
    for overview in [compact(original)["data"]["value"], reread(original, "/data/value")]:
        assert "table_schemas" not in overview and len(json.dumps(overview)) < 1500
        assert (
            overview["schema_directory"][0]["tables_ref"] == "R1#/data/value/table_schemas/0/tables"
        )
    assert reread(original, "/data/value/table_schemas/0/tables/0") == schema["tables"][0]
