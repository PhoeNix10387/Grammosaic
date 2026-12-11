"""Tabular upload previews and saved CSV products in model messages."""

import csv
import io
from decimal import Decimal, InvalidOperation


# One display policy for complete small tables in the model-facing readings.
COMPLETE_TABLE_ROWS = 30
COMPLETE_TABLE_CHARACTERS = 16_384


def column_ranges(columns, rows):
    """Profile complete scalar numeric columns in a single pass, preserving exact cell text."""
    bounds = [None] * len(columns)
    numeric = set(range(len(columns)))
    count = 0
    for row in rows:
        count += 1
        if len(row) != len(columns):
            numeric.clear()
        for index in tuple(numeric):
            cell = row[index]
            if not cell.strip():
                continue
            try:
                value = Decimal(cell)
            except InvalidOperation:
                numeric.remove(index)
                continue
            if not value.is_finite():
                numeric.remove(index)
                continue
            entry = bounds[index]
            if entry is None:
                bounds[index] = [value, value, cell, cell, 1]
            else:
                entry[4] += 1
                if value < entry[0]:
                    entry[0], entry[2] = value, cell
                if value > entry[1]:
                    entry[1], entry[3] = value, cell
    if len(columns) != len(set(columns)):
        return count, {}
    return count, {
        columns[i]: {"min": bounds[i][2], "max": bounds[i][3], "nonblank_rows": bounds[i][4]}
        for i in sorted(numeric) if bounds[i] is not None
    }


def page_boolean_literals(columns, rows):
    """Expose literal flag encodings on this page without assigning a scientific meaning."""
    flags = {}
    for index, column in enumerate(columns):
        observed = {}
        for row in rows:
            if not isinstance(row, list) or index >= len(row):
                continue
            cell = row[index]
            if cell is None or cell == "":
                continue
            if isinstance(cell, bool) or (isinstance(cell, str) and cell.lower() in {"true", "false"}):
                observed[cell] = None
            else:
                break
        else:
            if observed:
                flags[column] = list(observed)
    return flags


def tabular_overview(receipt):
    """Return a table's reading directory; leave small saved results and exact selections intact."""
    value = (receipt.get("data") or {}).get("value")
    if not isinstance(value, dict):
        return None
    base = receipt["result_ref"] + "#/data/value"
    if receipt["tool"] == "research.files" and isinstance(value.get("rows"), list):
        rows = value["rows"]
        page_refs = {"page_rows_ref": base + "/rows"}
        if file_id := (value.get("file") or {}).get("id"):
            page_refs["complete_file"] = {"kind": "upload", "name": "source", "file_id": file_id}
        if len(rows) <= 1:
            return {**value, **page_refs}
        flags = page_boolean_literals(value.get("columns") or [], rows)
        return {
            **{k: v for k, v in value.items() if k != "rows"},
            **({"page_boolean_literals": flags} if flags else {}),
            "page_rows": len(rows),
            "first_row_ref": base + "/rows/0",
            "row_ref_template": base + "/rows/INDEX",
            **page_refs,
            "reading_note": (
                "INDEX is zero-based within this page. Use evidence.result for rows or cells. "
                "For calculations mount complete_file with code.execute."
            ),
        }
    selection = value.get("selection")
    if (
        receipt["tool"] == "code.artifact"
        and isinstance(selection, dict)
        and isinstance(selection.get("rows"), list)
    ):
        return {
            **value,
            "selection": {**selection, "rows_ref": base + "/selection/rows"},
            "selection_ref": base + "/selection",
        }
    if receipt["tool"] != "code.artifact" or not str(value.get("name", "")).lower().endswith(
        ".csv"
    ):
        return None
    content = value.get("content")
    if not isinstance(content, str):
        return None
    # Preserve small scientific result tables in one read. A larger file is browsed
    # by logical CSV record (including quoted multiline fields), never by text line.
    reader = csv.reader(io.StringIO(content, newline=""))
    try:
        columns = next(reader, [])
        count, ranges = column_ranges(columns, reader)
    except csv.Error:
        # Even an oversized or malformed CSV field can be read from the exact file.
        columns = count = None
        ranges = {}
    file_refs = {"content_ref": base + "/content"}
    if run_id := value.get("run_id"):
        file_refs["complete_file"] = {
            "kind": "artifact", "name": "source", "run_id": run_id, "artifact_name": value["name"]
        }
    if count is not None and count <= COMPLETE_TABLE_ROWS and len(content) <= COMPLETE_TABLE_CHARACTERS:
        return {**value, **file_refs}
    return {
        **{k: v for k, v in value.items() if k != "content"},
        "columns": columns,
        "row_count": count,
        "numeric_column_ranges": ranges,
        **file_refs,
        "reading_note": "Use code.artifact with zero-based row_indices to read selected records, "
        "or mount complete_file with code.execute to calculate across the whole table.",
    }
