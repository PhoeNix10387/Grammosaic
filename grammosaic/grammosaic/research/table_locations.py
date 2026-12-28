"""Translate positions in a displayed table to immutable original record numbers."""

import re

from grammosaic.research.objects import RecordTarget

_INDEX = r"(0|[1-9][0-9]*)"
_ROWS = re.compile(rf"/(rows|row_indices)(?:/{_INDEX}(?:/{_INDEX})?)?")


def _valid_indices(indices, count):
    return (
        len(indices) == count
        and all(type(i) is int and i >= 0 for i in indices)
        and len(set(indices)) == len(indices)
    )


def upload_row_indices(value, count):
    """Validate the same original positions with or without the page's cell contents."""
    file = value.get("file") or {}
    source = value.get("source") or {}
    if (
        ("upload_id" in source and source["upload_id"] != file.get("id"))
        or ("sha256" in source and source["sha256"] != file.get("sha256"))
        or source.get("count", count) != count
    ):
        return None
    citation = source.get("row_citation") or {}
    numbers = value.get("row_numbers", citation.get("rows"))
    if numbers is not None:
        if (
            not isinstance(numbers, list)
            or numbers != citation.get("rows", numbers)
            or any(type(n) is not int for n in numbers)
        ):
            return None
        # File citations count the header as row 1. RecordTarget counts data from 0.
        indices = [n - 2 for n in numbers]
    else:
        # In a filtered reading, offset counts matches, not original records.
        offset = value.get("offset")
        if (
            "lookup" in value or "differing_columns" in value
            or "row_numbers" in value or "rows" in citation or type(offset) is not int
        ):
            return None
        indices = list(range(offset, offset + count))
    if not _valid_indices(indices, count) or citation.get("header_row", 1) != 1:
        return None
    size = (value.get("lookup") or {}).get("source_rows")
    if size is not None and (type(size) is not int or any(i >= size for i in indices)):
        return None
    if indices and (
        citation.get("first_row", indices[0] + 2) != indices[0] + 2
        or citation.get("last_row", indices[-1] + 2) != indices[-1] + 2
    ):
        return None
    return indices


def upload_table(value):
    """Use one set of original coordinates for inline links, reports and calculations."""
    rows = value.get("rows") or []
    indices = upload_row_indices(value, len(rows))
    if indices is None:
        return {}
    return {"rows": rows, "row_indices": indices, "columns": value.get("columns") or []}


def unique_column(columns, name):
    return isinstance(name, str) and bool(name.strip()) and columns.count(name) == 1


def table_target(target: RecordTarget, table: dict, path: str) -> RecordTarget | None:
    """Resolve a page, row or cell. An ambiguous cell must never widen to a row."""
    indices = table.get("row_indices") or []
    rows = table.get("rows") or []
    if (
        not indices
        or not _valid_indices(indices, len(rows))
        or (target.row_indices and not set(indices).issubset(target.row_indices))
    ):
        return None
    column = None
    if path:
        match = _ROWS.fullmatch(path)
        if not match:
            return None
        if match[2]:
            i = int(match[2])
            if i >= len(indices):
                return None
            indices = [indices[i]]
            if match[3]:
                j = int(match[3])
                columns = table.get("columns") or []
                if match[1] != "rows" or j >= len(columns) or j >= len(rows[i]):
                    return None
                column = columns[j]
                if not unique_column(columns, column):
                    return None
    return target.model_copy(update={"row_indices": indices, "column": column})
