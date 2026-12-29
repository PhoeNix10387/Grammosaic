"""Session-only citations in computed CSV previews reach the model once."""

import csv
import io
import json
from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.hosted_prompt import HostedPrompt
from grammosaic.assistant.workflows.tool_feedback import compact


def test_source_position_arrays_are_not_parsed_as_markdown(monkeypatch):
    from grammosaic.research import table_links

    def parse(text):
        pytest.fail(f"A plain link or JSON array should not require a Markdown parse: {text}")

    monkeypatch.setattr(table_links, "reply_citations", parse)
    raw = b'positions,link\n"[2, 3, 4]",[record](E2.row3)\n'
    assert table_links.csv_session_link_count(raw) == 1
    assert table_links.csv_session_link_count(b'positions\n"[1, 3, 4]"\n') is None


def test_long_transcription_does_not_change_csv_link_recognition():
    from grammosaic.research.table_links import csv_session_link_count

    limit = csv.field_size_limit()
    for transcription in ("short", 'x,"语言"\r\n' * (limit // 6 + 1)):
        text = io.StringIO(newline="")
        csv.writer(text).writerows([
            ["annotation", "transcription", "source"],
            ['[Gil, "§2"](E2.row2)', transcription, "E3#/data"],
            ["[Gil](E2.row2) [WALS](E3.row2)", "multi\nline", "E1"],
            ["文字, E2#/data/value, 说明", "E1.filename", "\x60[see](E1.row2)\x60"],
        ])
        data = text.getvalue().encode("utf-8-sig")
        assert csv_session_link_count(data) == 4
        assert csv_session_link_count(data + b"\xff") is None
        assert csv_session_link_count(data + b'"unclosed') is None
        assert csv.field_size_limit() == limit


def _receipt(tool, tables):
    return {
        "tool": tool, "status": "ok", "result_ref": "result:run",
        "data": {"value": {
            "id": "run", "status": "succeeded", "background": tool == "code.read",
            "saved_tables": tables,
        }},
    }


@pytest.mark.parametrize("tool", ["code.execute", "code.read"])
def test_preview_warns_once_across_tables_and_preserves_originals(tool):
    tables = [
        {"name": "scores.csv", "columns": ["id", "source"], "row_indices": [0, 1],
         "rows": [["a", "[§1](E2#/data/value/text/@10:29) [§2](E2#/data/value/text/@40:50)"],
                  ["b", "[original](E3.row2)"]]},
        {"name": "clean.csv", "columns": ["site"], "row_indices": [0], "rows": [["E3"]]},
        {"name": "audit.csv", "columns": ["source", "record"], "row_indices": [0],
         "rows": [["[earlier](H2)", "See [record](E9.table1.row8)"]]},
    ]
    receipt = _receipt(tool, tables)
    before = deepcopy(receipt)
    handles = EvidenceHandles()
    handles.register(receipt)
    prompt = HostedPrompt({}, [], None, {}, handles)
    prompt.render({}, "guidance", "Prepare a table", None)
    prompt.extend([{"type": "function_call", "call_id": "c", "name": tool, "arguments": "{}"}])
    prompt.append_output("c", handles.encode_receipt(compact(receipt)))
    message, = prompt.render({}, "guidance", "Prepare a table", None)
    output = message["output"]
    view = output["data"]["value"]
    assert output["status"] == "ok" and view["status"] == "succeeded"
    warning = view["table_link_warning"]
    assert warning["tables"] == [
        {"name": "scores.csv", "columns_1based": [2], "links": 3},
        {"name": "audit.csv", "columns_1based": [1, 2], "links": 2},
    ]
    assert "session aliases" in warning["message"] and "internal links" in warning["message"]
    assert json.dumps(message).count("self-contained workbook") == 1
    assert json.dumps(message).count("E2#/data/value/text/@10:29") == 1
    for projected, saved in zip(view["saved_tables"], tables, strict=True):
        assert projected["rows"] == saved["rows"]
        assert projected["reply_row_links"]
    assert receipt == before
    prompt.extend([])
    assert prompt.render({}, "guidance", "Prepare a table", None) == []


def test_ignore_ambiguous_codes_other_destinations_code_examples_and_inputs():
    cells = [
        "E3", "E3.row2", "E2#/appendix", "12", 23, None, "[1](12)",
        "[web](https://example.org/E3.row2)", "[file](E3.csv)", "[chapter](#E2)",
        "https://example.org/E3#/data/value", "note: E3#/data/value",
        "`[example](E2.row3)`", "[file](E2.mp3)", "[workbook](#Sources!A3)",
    ]
    receipt = _receipt("code.execute", [{"name": "ok.csv", "rows": [cells]}])
    receipt["data"]["value"]["resolved_files"] = [
        {"name": "original.csv", "preview": {"first_rows": [["[original](E1.row2)"]]}}
    ]
    receipt["data"]["value"]["stdout"] = "[printed](E2)"
    handles = EvidenceHandles()
    handles.register(receipt)
    assert "table_link_warning" not in handles.encode_receipt(compact(receipt))["data"]["value"]


@pytest.mark.parametrize("tool", ["code.execute", "code.read", "code.artifact"])
def test_issued_locations_are_not_portable_even_without_markdown(tool):
    handles = EvidenceHandles()
    handles.register({"tool": "research.files", "result_ref": "result:article", "status": "ok"})
    handles.register({
        "tool": "data.page", "result_ref": "result:rows", "status": "ok",
        "data": {"value": {"rows": [{"id": "record-1"}]}},
    })
    table = {
        "name": "judgments.csv",
        "columns": ["code", "passage", "record", "note"], "row_indices": [0, 1],
        "rows": [
            ["E1", " E1#/data/value/text/@10:17 ", "E2#/data/value/items", "[other](E2.row1)"],
            ["H2", "", "E2.row1", "`E2.row1`"],
        ],
    }
    receipt = _receipt(tool, [table])
    if tool == "code.artifact":
        receipt["data"]["value"] = {"name": table["name"], "selection": table}
    original = deepcopy(receipt)
    handles.register(receipt)
    output = handles.encode_receipt(compact(receipt))["data"]["value"]
    assert output["table_link_warning"]["tables"] == [
        {"name": "judgments.csv", "columns_1based": [2, 3, 4], "links": 4},
    ]
    assert receipt == original


def test_only_saved_csv_is_checked_on_file_read_and_text_is_unchanged():
    handles = EvidenceHandles()
    handles.register({"tool": "research.files", "result_ref": "result:src", "status": "ok"})
    # E87 belongs to an earlier turn and is not present in the new handle directory.
    content = 'id,source,comment\r\nE1,E87#/data/value/items,"a quoted,\nmultiline note"\r\n'
    for ext in ("csv", "txt"):
        receipt = _receipt("code.artifact", [])
        receipt["data"]["value"] = {"name": f"article.{ext}", "content": content}
        handles.register(receipt)
        output = handles.encode_receipt(compact(receipt))["data"]["value"]
        if ext == "csv":
            assert output["table_link_warning"]["tables"] == [
                {"name": "article.csv", "columns_1based": [2], "links": 1},
            ]
        else:
            assert "table_link_warning" not in output
        assert output["content"] == content


def test_upload_source_reuses_verified_identity_and_keeps_original_row_links():
    from grammosaic.research.evidence_readings import resolve

    source = {
        "source_type": "user_uploaded_file", "title": "file.csv", "upload_id": "u",
        "sha256": "hash", "url": "/file", "download_url": "/file#download",
        "row_citation": {"header_row": 1, "rows": [7], "url_template": "/file#row=N"},
    }
    table = {
        "file": {"id": "u", "filename": "file.csv", "sha256": "hash"},
        "source": source, "format": "csv", "rows": [["a"]], "row_numbers": [7],
        "columns": ["language"], "complete_file": {"kind": "upload", "file_id": "u"},
    }
    receipt = {"tool": "research.files", "status": "ok", "result_ref": "result:u",
               "data": {"value": table}}
    before = deepcopy(receipt)
    handles = EvidenceHandles()
    handles.register(receipt)
    projected = compact(receipt)
    ref = projected["data"]["value"]["source_ref"]
    assert resolve({"result:u": receipt}, ref) == source
    view = handles.encode_receipt(projected)["data"]["value"]
    assert view["source_ref"] == "E1#/data/value/source"
    assert view["source"] == {
        "source_type": "user_uploaded_file", "row_citation": source["row_citation"]
    }
    assert view["reply_row_links"] == ["[7](E1.row7)"]
    assert view["complete_file"] == table["complete_file"]
    assert view["attach_ref"] == "E1#/data/value/file"
    assert before == receipt
    source["sha256"] = "mismatch"
    assert compact(receipt)["data"]["value"]["source"] == source
    assert "reply_row_links" not in handles.encode_receipt(compact(receipt))["data"]["value"]
