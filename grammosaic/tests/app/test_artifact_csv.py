"""Reading a CSV selection, its summary, and the calculation use the same cells."""

import csv
import io
import json

import pytest

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.errors import InvalidInputError
from grammosaic.research.code import read_table_selection
from grammosaic.research.code_results import select_bytes
from grammosaic.research.evidence_readings import resolve


def _data(rows):
    buffer = io.StringIO(newline="")
    csv.writer(buffer).writerows(rows)
    return buffer.getvalue().encode("utf-8-sig")


def test_saved_array_larger_than_the_csv_default_survives_every_read(tmp_path):
    limit = csv.field_size_limit()
    members = json.dumps(list(range(31_000)))
    rows = [
        ["group", "n", "members"],
        ["two\r\nlines", "1", "[4]"],
        ['quoted, "A"', "31000", members],
        ["B", "0", ""],
    ]
    data = _data(rows)
    path = tmp_path / "derived.csv"
    path.write_bytes(data)
    selected = read_table_selection(path, [2, 1, 0])
    assert selected.rows == rows[:0:-1]
    payload, count = select_bytes(data, path.name, row_indices=[1, 0])
    assert count == 2
    assert read_table_selection(path, None, data=payload).rows == [rows[2], rows[1]]
    value = {"run_id": "r", "name": path.name, "content": data.decode("utf-8-sig")}
    record = {
        "tool": "code.artifact",
        "status": "ok",
        "result_ref": "result:csv",
        "data": {"value": value},
    }
    view = compact(record)["data"]["value"]
    assert view["row_count"] == 3 and "content" not in view
    value.pop("content")
    value["selection"] = selected.model_dump(mode="json")
    cell = compact(record)["data"]["value"]["selection"]["rows"][1][2]
    assert cell["json_array_items"] == 31_000
    pointer = cell["original_read"]["arguments"]["result_ref"]
    assert resolve({"result:csv": record}, pointer) == members
    assert csv.field_size_limit() == limit


def test_long_cells_keep_quoted_newlines_empty_records_and_end_of_file(tmp_path):
    limit = csv.field_size_limit()
    transcription = 'x, "语言"\n\r\n' * (limit // 6 + 5)
    rows = [["x", "y"], ["1", transcription], [], ["2", "a"], ["3", ""]]
    path = tmp_path / "raw.csv"
    data = _data(rows).rstrip(b"\r\n")
    result = read_table_selection(path, None, data=data)
    assert result.rows == [["1", transcription], [""], ["2", "a"], ["3", ""]]
    for ending in (b'\r\n4,"unclosed', b'\n"a"x,invalid'):
        with pytest.raises(InvalidInputError):
            read_table_selection(path, [0], data=data + ending)
    assert csv.field_size_limit() == limit
