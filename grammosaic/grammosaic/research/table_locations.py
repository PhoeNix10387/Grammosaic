"""Translate positions in a displayed table to immutable original record numbers."""

import re

from grammosaic.research.objects import RecordTarget

_INDEX = r"(0|[1-9][0-9]*)"
_ROWS = re.compile(rf"/(rows|row_indices)(?:/{_INDEX}(?:/{_INDEX})?)?")


def upload_table(value):
    """Filtered uploads supply logical record numbers counting the header as row 1."""
    rows = value.get("rows") or []
    citation = (value.get("source") or {}).get("row_citation") or {}
    numbers = value.get("row_numbers", citation.get("rows"))
    offset = value.get("offset") or 0
    if numbers is not None:
        if numbers != citation.get("rows", numbers) or any(type(n) is not int for n in numbers):
            return {}
        indices = [n - 2 for n in numbers]
    else:
        if type(offset) is not int or citation.get("first_row", offset + 2) != offset + 2:
            return {}
        indices = list(range(offset, offset + len(rows)))
    return {"rows": rows, "row_indices": indices, "columns": value.get("columns") or []}


def unique_column(columns, name):
    return isinstance(name, str) and bool(name.strip()) and columns.count(name) == 1


def table_target(target: RecordTarget, table: dict, path: str) -> RecordTarget | None:
    """Resolve a page, row or cell. An ambiguous cell must never widen to a row."""
    indices = table.get("row_indices") or []
    rows = table.get("rows") or []
    if (
        not indices
        or len(indices) != len(rows)
        or any(type(i) is not int or i < 0 for i in indices)
        or len(set(indices)) != len(indices)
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
