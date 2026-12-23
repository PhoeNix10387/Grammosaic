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
    assert reread(r, "/data/value/rows") == table["rows"]
    pdf = saved("research.files", {"text": "unabridged source", "format": "pdf"})
    assert compact(pdf)["data"] == pdf["data"]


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
        assert reread(original, view["page_rows_ref"].split("#")[1]) == page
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
    assert reread(original, view["page_rows_ref"].split("#")[1]) == [["001", text]]
    assert reread(original, view["first_row_ref"].split("#")[1] + "/1") == text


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
