"""Tabular upload previews and saved CSV products in model messages."""

import csv
import io
import json
from decimal import Decimal, InvalidOperation

from grammosaic.research.artifact_csv import csv_records
from grammosaic.research.table_links import table_session_links

from .analysis_evidence import evidence_read

# One display policy for complete small tables in the model-facing readings.
COMPLETE_TABLE_ROWS = 30
COMPLETE_TABLE_CHARACTERS = 16_384


def compact_table(rows):
    return (
        len(rows) <= COMPLETE_TABLE_ROWS
        and len(json.dumps(rows, ensure_ascii=False)) <= COMPLETE_TABLE_CHARACTERS
    )


def complete_upload_page(value):
    """The displayed rows cover the table or an explicit lookup within it."""
    rows = value.get("rows")
    return isinstance(rows, list) and ("lookup" in value or (
        not value.get("offset") and not value.get("next_offset")
        and value.get("total_rows") == len(rows)
    ))


def uploaded_page(receipt, reference):
    """Expand a small page. For a large one, locate individual records on the same page."""
    from grammosaic.research.table_locations import upload_row_indices

    table = receipt["data"]["value"]
    rows = table["rows"]
    if compact_table(rows):
        return rows, {}
    page = {key: table[key] for key in ("columns", "offset", "lookup", "total_rows", "next_offset")
            if key in table}
    page["page_rows"] = len(rows)
    if table.get("format") in {"csv", "tsv"}:
        indices = upload_row_indices(table, len(rows))
        if indices is not None:
            page["row_numbers"] = [i + 2 for i in indices]
    return page, {
        "row_refs": [f"{reference}/{i}" for i in range(len(rows))],
        "reading_note": (
            "Page directory only. row_refs follow page order. Read a row with evidence.result "
            "or attach this page unchanged to code.execute using input_refs."
        ),
    }


def _displayed_tables(tool, value):
    if tool in {"code.execute", "code.read"}:
        for table in value.get("saved_tables") or ():
            yield table["name"], table.get("rows") or ()
    elif tool == "code.artifact":
        name = value.get("name") or ""
        if rows := (value.get("selection") or {}).get("rows"):
            yield name, rows
        elif name.lower().endswith(".csv"):
            content = value.get("content")
            if isinstance(content, str) and len(content) <= COMPLETE_TABLE_CHARACTERS:
                records = csv.reader(io.StringIO(content, newline=""))
                try:
                    next(records, None)
                    yield name, list(records)
                except csv.Error:
                    return


def warn_table_links(tool, value, locations):
    """Flag visible session references. Never bind a cell to the current thread's target."""
    affected = []
    for name, rows in _displayed_tables(tool, value):
        columns, count = table_session_links(rows, locations)
        if count:
            affected.append({"name": name, "columns_1based": sorted(columns), "links": count})
    if affected:
        value["table_link_warning"] = {
            "tables": affected,
            "message": (
                "These cells contain session aliases. They are plain text in a CSV and can refer "
                "to different evidence in another turn. For portable files use source names with "
                "record IDs, original row numbers or publication sections. For clickable links, "
                "use a self-contained workbook with internal links to a source sheet."
            ),
        }


def _reject_nonfinite(token):
    # The stdlib decoder otherwise accepts NaN and signed infinities as JSON.
    raise ValueError(token)


def embedded_arrays(rows):
    """Locate detail lists inside an otherwise small saved CSV, without inferring their meaning."""
    for i, row in enumerate(rows):
        for j, cell in enumerate(row):
            if (
                not isinstance(cell, str)
                or not cell.lstrip().startswith("[")
                or cell.count(",") < COMPLETE_TABLE_ROWS
            ):
                continue
            try:
                values = json.loads(cell, parse_constant=_reject_nonfinite)
            except (ValueError, RecursionError):
                continue
            if isinstance(values, list) and len(values) > COMPLETE_TABLE_ROWS:
                yield i, j, len(values)


def positioned_table(table, location):
    """Keep results visible. Address long lists inside cells by local row and column."""
    if not isinstance(table.get("rows"), list):
        return table
    rows = [list(row) for row in table["rows"]]
    ref = location + "/rows"
    for i, j, count in embedded_arrays(rows):
        rows[i][j] = {
            "json_array_items": count,
            "original_read": evidence_read(f"{ref}/{i}/{j}"),
        }
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            if isinstance(value, str) and len(value) > COMPLETE_TABLE_CHARACTERS:
                row[j] = {
                    "characters": len(value),
                    "original_read": evidence_read(f"{ref}/{i}/{j}"),
                }
    return {**table, "rows": rows, "rows_ref": ref}


def selection_directory(table, location, *, upload=False):
    """Keep the two index spaces explicit. Row and cell offsets index the saved selection."""
    result = {
        "records": len(table["rows"]),
        "columns": table["columns"],
        "original_read": evidence_read(location),
        "rows_ref": location + "/rows",
    }
    if table.get("row_indices"):
        result.update(
            row_indices_ref=location + "/row_indices",
            first_row_read=evidence_read(location + "/rows/0"),
            reading_note=(
                "Rows and row_indices use the same zero-based selection offsets. "
                "row_indices gives the original data row at each offset. "
                + (
                    "For code, take original zero-based data positions from positions_for_code "
                    "and index complete_file in that order. Exclude the header."
                    if upload else "Use the issued selected_file unchanged for all selected rows."
                )
            ),
        )
    return result


def selected_records(selection, location, *, upload=False):
    # A direct row read may deliberately ask for more than a preview. Keep
    # short records together while bounding the *serialized* response.
    if len(selection["rows"]) <= COMPLETE_TABLE_CHARACTERS // 3:
        shown = positioned_table(selection, location)
        if len(json.dumps(shown, ensure_ascii=False)) <= COMPLETE_TABLE_CHARACTERS:
            return shown
    return selection_directory(selection, location, upload=upload)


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
        for i in sorted(numeric)
        if bounds[i] is not None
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
            if isinstance(cell, bool) or (
                isinstance(cell, str) and cell.lower() in {"true", "false"}
            ):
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
    if receipt["tool"] == "research.files" and (schemas := value.get("table_schemas")):
        value = {**value, "schema_note": (
            "Declarations are source claims. A candidate_file_id matches a local path only."
        )}
        if len(json.dumps(schemas, ensure_ascii=False)) > COMPLETE_TABLE_CHARACTERS:
            value.pop("table_schemas")
            value["schema_directory"] = [
                {"manifest_id": schema["manifest_id"], "table_count": len(schema["tables"]),
                 "tables_ref": f"{base}/table_schemas/{i}/tables"}
                for i, schema in enumerate(schemas)
            ]
    if receipt["tool"] == "research.files" and (
        value.get("table_schemas") or value.get("schema_directory")
        or len(value.get("sheets") or ()) > 1
        or sum(f.get("purpose") == "data" for f in value.get("files") or ()) > 1
    ) and not value.get("offset"):
        value = {**value, "interpretation_note": (
            "Choose the unit that answers the question. When grouping, look for a case where "
            "keeping the links could change the answer. Use definitions or remarks to distinguish "
            "unrecorded, explicitly absent and conflicting evidence."
        )}
    if receipt["tool"] == "research.files" and isinstance(value.get("files"), list):
        return {
            **value,
            "files": [
                {**item, "attach_ref": f"{base}/files/{index}"} if item.get("sha256") else item
                for index, item in enumerate(value["files"])
            ],
        }
    if receipt["tool"] == "research.files" and isinstance(value.get("rows"), list):
        rows = value["rows"]
        page_refs = {"page_rows_ref": base + "/rows"}
        if any(
            isinstance(col, str) and col.casefold().rsplit("_", 1)[-1] in {"source", "sources"}
            for col in value.get("columns") or ()
        ):
            page_refs["source_note"] = (
                "Check what source fields identify. For CLDF Source cells within one "
                "bibliography, research_data.citations.cited_works(cell) groups page "
                "locators by work. Keep original citations. Blank leaves overlap unknown."
            )
        file = value.get("file") or {}
        if file.get("sha256"):
            page_refs["attach_ref"] = base + "/file"
        source = value.get("source") or {}
        if (
            receipt.get("status") == "ok" and value.get("format") in {"csv", "tsv"}
            and source.get("source_type") == "user_uploaded_file"
            and file.get("id") and source.get("upload_id") == file["id"]
            and file.get("sha256") and source.get("sha256") == file["sha256"]
        ):
            # Keep original row links and coordinates, including noncontiguous matches.
            repeated = {"upload_id", "sha256"}
            for key, field in (
                ("title", "filename"), ("purpose", "purpose"), ("archive", "archive")
            ):
                if field in file and source.get(key) == file[field]:
                    repeated.add(key)
            if source.get("url") and source.get("download_url") == source["url"] + "#download":
                repeated.update(("url", "download_url"))
            value = {
                **value, "source": {k: v for k, v in source.items() if k not in repeated},
                "source_ref": base + "/source",
            }
        # An initial multi-file preview often just discovers column names. A
        # narrow read at a chosen position is already a request for the values.
        limit = (receipt.get("input") or {}).get("limit")
        positioned = (
            bool(value.get("offset")) and isinstance(limit, int) and 0 < limit < COMPLETE_TABLE_ROWS
        )
        if (
            (len(rows) <= 1 or positioned or complete_upload_page(value))
            and compact_table(rows)
        ):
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
    if receipt["tool"] == "research.files" and (value.get("file") or {}).get("sha256"):
        return {**value, "attach_ref": base + "/file"}
    selection = value.get("selection")
    if (
        receipt["tool"] == "code.artifact"
        and isinstance(selection, dict)
        and isinstance(selection.get("rows"), list)
    ):
        return {
            **value,
            "selection": selected_records(selection, base + "/selection"),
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
    reader = csv_records(io.StringIO(content.removeprefix("\ufeff"), newline=""))
    try:
        columns = next(reader, [])
        count, ranges = column_ranges(columns, reader)
    except csv.Error:
        # A malformed CSV can still be read from the exact file.
        columns = count = None
        ranges = {}
    file_refs = {"content_ref": base + "/content"}
    if (
        count is not None
        and count <= COMPLETE_TABLE_ROWS
        and len(content) <= COMPLETE_TABLE_CHARACTERS
    ):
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
