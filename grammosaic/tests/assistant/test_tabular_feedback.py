import json

from grammosaic.assistant.workflows.tool_feedback import compact


def saved(tool, value):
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
        assert view["complete_file"] == {"kind": "upload", "name": "source", "file_id": "u"}
        assert len(json.dumps(view)) < 2000
    assert reread(r, "/data/value/rows/29/1") == table["rows"][29][1]
    assert reread(r, "/data/value/rows") == table["rows"]
    pdf = saved("research.files", {"text": "unabridged source", "format": "pdf"})
    assert compact(pdf)["data"] == pdf["data"]


def test_upload_overview_shows_observed_flag_encodings_without_reinterpreting_values():
    table = {
        "file": {"id": "u"}, "columns": ["id", "sample", "native", "mixed", "empty"],
        "rows": [["a", "false", False, "true", None], ["b", "true", True, "unknown", ""]],
    }
    r = saved("research.files", table)
    assert compact(r)["data"]["value"]["page_boolean_literals"] == {
        "sample": ["false", "true"], "native": [False, True],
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
        assert view["complete_file"] == {
            "kind": "artifact", "name": "source", "run_id": "run-a", "artifact_name": "summary.csv"
        }


def test_empty_and_single_uploaded_row_keep_distinct_page_and_whole_file():
    for rows in ([], [["a", 0]]):
        original = saved("research.files", {"file": {"id": "u"}, "rows": rows, "offset": 12})
        view = compact(original)["data"]["value"]
        assert view["rows"] == reread(original, view["page_rows_ref"].split("#")[1]) == rows
        assert view["complete_file"] == {"kind": "upload", "name": "source", "file_id": "u"}
        assert "first_row_ref" not in view


def test_selected_artifact_rows_can_be_reused_without_changing_their_order():
    selection = {"columns": ["code"], "rows": [[5], [2]], "row_indices": [7, 3]}
    original = saved("code.artifact", {"run_id": "r", "name": "x.csv", "selection": selection})
    view = compact(original)["data"]["value"]
    assert reread(original, view["selection_ref"].split("#")[1]) == selection
    assert reread(original, view["selection"]["rows_ref"].split("#")[1]) == [[5], [2]]
    assert "complete_file" not in view["selection"]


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
