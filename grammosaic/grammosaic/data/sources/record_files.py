"""Read original cells consistently in file previews and measurement inputs."""

import csv
import io
import json
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import PurePosixPath

DELIMITED_FORMATS = {".csv": "csv", ".tsv": "tsv", ".tab": "tsv"}


def delimited_format(filename, media_type=None):
    """Originals stored as line-oriented text have no confirmed table header."""
    if media_type != "text/plain":
        return DELIMITED_FORMATS.get(PurePosixPath(filename).suffix.lower())
    return None


def text_encoding(data: bytes) -> str:
    return "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"


def _reader(stream, fmt):
    return csv.reader(stream, delimiter="\t" if fmt == "tsv" else ",", strict=True)


def delimited_rows(data: bytes, fmt: str):
    return _reader(io.StringIO(data.decode(text_encoding(data)), newline=""), fmt)


def delimited_header(data: bytes, fmt: str):
    """Read only the logical header from the bytes already verified at attachment time."""
    with io.TextIOWrapper(io.BytesIO(data), encoding=text_encoding(data), newline="") as stream:
        return next(_reader(stream, fmt), [])


def delimited_start(data: bytes, fmt: str) -> tuple[list[str], bool]:
    """Distinguish leading prose from a one-column file, without guessing a header row."""
    with io.TextIOWrapper(io.BytesIO(data), encoding=text_encoding(data), newline="") as stream:
        rows = _reader(stream, fmt)
        first = next(rows, [])
        if len(first) <= 1:
            width = 0
            for row in rows:
                if len(row) > 1 and len(row) == width and any(field.strip() for field in row):
                    return first, True
                width = len(row) if any(field.strip() for field in row) else 0
        return first, False


@contextmanager
def worksheet_rows(data: bytes, sheet: str | None):
    """Stream actual cells even when the workbook cached a smaller used range."""
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    try:
        names = [ws.title for ws in workbook.worksheets]
        if not names or (sheet is not None and sheet not in names):
            raise ValueError("Selected XLSX sheet does not exist")
        selected = workbook[sheet or names[0]]
        selected.reset_dimensions()
        yield names, selected.title, _worksheet_records(selected.iter_rows(values_only=True))
    finally:
        workbook.close()


def _worksheet_records(rows):
    header = next(rows, ())
    yield header
    for row in rows:
        # Excel omits trailing nulls. Never truncate extra cells or renumber gaps.
        # With dimensions reset, openpyxl yields [] for a gap and () for a
        # stored empty row. Only the latter represents an actual observation.
        if row == []:
            yield ()
        else:
            yield row + (None,) * (len(header) - len(row))


def _unique_fields(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("JSON records require unique field names")
    return record


def read_record_json(data: bytes):
    return json.loads(data, object_pairs_hook=_unique_fields)


@dataclass(frozen=True)
class RecordTable:
    """File-local positions agree with preview offsets, even across blank CSV records."""

    rows: dict[int, dict]
    columns: frozenset[str]
    sheet: str | None = None


def _records(rows, label):
    headers = next(rows, ())
    if (
        not headers
        or any(not isinstance(h, str) or not h.strip() for h in headers)
        or len(headers) != len(set(headers))
    ):
        raise ValueError(f"{label} requires unique nonempty string field names")
    records = {}
    for index, row in enumerate(rows):
        if not row:
            continue
        if len(row) != len(headers):
            raise ValueError(f"Record {index + 1} has {len(row)} cells for {len(headers)} columns")
        records[index] = dict(zip(headers, row, strict=True))
    return records


def record_table(data: bytes, fmt: str, sheet: str | None = None) -> RecordTable:
    """Parse one mounted table without assigning subjects, values or scientific units."""
    if sheet is not None and fmt != "xlsx":
        raise ValueError("A sheet may only be selected for an XLSX input")
    if fmt in {"csv", "tsv"}:
        records = _records(delimited_rows(data, fmt), "Delimited input")
    elif fmt == "xlsx":
        with worksheet_rows(data, sheet) as (_, sheet, rows):
            records = _records(rows, "XLSX")
    elif fmt == "json":
        values = read_record_json(data)
        if not isinstance(values, list) or any(not isinstance(r, dict) for r in values):
            raise ValueError("Expected an array of JSON record objects")
        records = dict(enumerate(values))
    else:
        raise ValueError("External measurement inputs require CSV, TSV, XLSX or JSON records")
    if not records:
        raise ValueError("External measurement input requires nonempty record objects")
    # Delimited and workbook rows share a validated header. JSON rows may be sparse.
    columns = (
        frozenset(k for row in records.values() for k in row)
        if fmt == "json"
        else frozenset(next(iter(records.values())))
    )
    return RecordTable(records, columns, sheet)
