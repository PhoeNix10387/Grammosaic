"""Read and project a frozen table using the source's original record numbers."""

import csv
import io
import re
import unicodedata
from contextlib import closing, contextmanager
from decimal import Decimal, InvalidOperation
from functools import partial
from typing import Annotated, Literal

from pydantic import Field, StrictInt, field_validator, model_validator

from grammosaic.data.sources.record_files import delimited_format
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research import code, files
from grammosaic.research.objects import CodeTableSelection, RowIndices

ColumnIndex = Annotated[StrictInt, Field(ge=0)]


class TableScope(Model):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    row_indices: RowIndices | None = Field(default=None, min_length=1)

    @field_validator("row_indices")
    @classmethod
    def original_indices(cls, indices):
        if indices is not None and len(set(indices)) != len(indices):
            raise ValueError("所选原行不能重复。")
        return indices


class TableOrdering(Model):
    column: ColumnIndex
    direction: Literal["ascending", "descending"]


class ReadTablePage(TableScope):
    offset: int = Field(default=0, ge=0, strict=True)
    limit: int = Field(default=60, ge=1, le=250, strict=True)
    order: TableOrdering | None = None
    search: str = ""
    pairing_status: str | None = None
    # A chart may choose the same reading columns for a numerator and its denominator.
    column_basis: RowIndices | None = Field(default=None, min_length=1)
    exact: bool = False

    @model_validator(mode="after")
    def exact_record(self):
        if self.exact and (
            len(self.row_indices or []) != 1 or self.offset or self.search or self.pairing_status
        ):
            raise ValueError("完整原值需指定一条原行。")
        return self


class ProjectTable(TableScope):
    columns: list[ColumnIndex] = Field(min_length=1)

    @field_validator("columns")
    @classmethod
    def distinct_columns(cls, columns):
        if len(columns) != len(set(columns)):
            raise ValueError("所选字段不能重复。")
        return columns


class DeferredCell(Model):
    row_index: int
    column: int
    characters: int


class CodeTablePage(CodeTableSelection):
    sha256: str
    total_rows: int
    count: int
    offset: int
    # Only a filtered scope needs another list of original positions for citation.
    matches: list[int] | None = None
    deferred: list[DeferredCell]
    varying_columns: list[int] | None = None
    nonempty_columns: list[int] | None = None


def _verified(service, owner, research_id, run_id, name, scope):
    data, item = code.calculation_input(service, owner, research_id, run_id, name)
    if item.sha256 != scope.sha256:
        raise ConflictError("数表与打开时的版本不同，请重新打开后再操作。")
    return partial(code.open_table_records, name, data=data)


@contextmanager
def _uploaded_records(data, fmt):
    with closing(files.upload_records(data, fmt)) as records:
        yield next(records, []), enumerate(records)


def _uploaded(service, owner, research_id, file_id, scope):
    item, data = files.verified_original(service, owner, research_id, file_id)
    if item["sha256"] != scope.sha256:
        raise ConflictError("上传原件与打开时的版本不同，请重新打开后再操作。")
    fmt = delimited_format(item["filename"], item["media_type"])
    if not fmt:
        raise InvalidInputError("仅支持按行读取 CSV、TSV 上传原表。")
    return partial(_uploaded_records, data, fmt)


def _check_positions(indices, size):
    if indices and max(indices) >= size:
        raise ConflictError("所选记录不属于这份原数表，请重新选择。")


def _normalized(value):
    return unicodedata.normalize("NFC", value).casefold()


def _text_key(value):
    # Preserve precision and compare embedded numbers naturally even in long identifiers.
    parts = re.split(r"([0-9]+)", _normalized(value))
    for i in range(1, len(parts), 2):
        digits = parts[i].lstrip("0")
        parts[i] = (len(digits), digits)
    return parts


def _ordered(indices, keys, order):
    populated = [i for i in indices if keys[i]]
    missing = [i for i in indices if not keys[i]]
    try:
        # Do not round large identifiers to floating point before sorting.
        values = {i: Decimal(keys[i]) for i in populated if "_" not in keys[i]}
        if len(values) != len(populated) or any(not x.is_finite() for x in values.values()):
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        values = {i: _text_key(keys[i]) for i in populated}
    populated.sort(key=values.__getitem__, reverse=order.direction == "descending")
    return populated + missing


def _page(open_records, query):
    wanted = set(query.row_indices) if query.row_indices else None
    basis = set(query.column_basis) if query.column_basis else wanted or set()
    search = _normalized(query.search.strip())
    status = query.pairing_status
    matches = [] if search or status else None
    order = query.order
    offset = query.offset
    stop = offset + query.limit
    # Ordinary pages retain only the requested window. A sort needs one column,
    # never the table. A second pass uses the same verified bytes.
    page = {}
    keys = {}
    total = 0
    first = None
    varying, nonempty = set(), set()
    with open_records() as (columns, records):
        if not columns:
            raise InvalidInputError("原表缺少列名。")
        if order and order.column >= len(columns):
            raise InvalidInputError("排序字段不在原表中。")
        if status and columns.count("pairing_status") != 1:
            raise InvalidInputError("原表没有唯一的配对状态列。")
        field = columns.index("pairing_status") if status else None
        for index, row in records:
            total += 1
            if index in basis:
                if first is None:
                    first = row
                if len(row) < len(first):
                    varying.update(range(len(row), len(first)))
                for j, cell in enumerate(row):
                    if j >= len(first) or cell != first[j]:
                        varying.add(j)
                    if cell.strip():
                        nonempty.add(j)
            if wanted is not None and index not in wanted:
                continue
            if field is not None and (field >= len(row) or row[field] != status):
                continue
            if search and not any(search in _normalized(cell) for cell in row):
                continue
            if matches is not None:
                matches.append(index)
            if order:
                keys[index] = row[order.column].strip() if order.column < len(row) else ""
            elif wanted is None:
                position = index if matches is None else len(matches) - 1
                if offset <= position < stop:
                    page[index] = row
    _check_positions(query.row_indices, total)
    _check_positions(basis, total)
    if matches is not None and wanted is not None:
        found = set(matches)
        matches = [i for i in query.row_indices if i in found]
    positions = matches if matches is not None else query.row_indices or range(total)
    if order:
        positions = _ordered(positions, keys, order)
    indices = list(positions[offset:stop])
    if (order or wanted is not None) and indices:
        need = set(indices)
        with open_records() as (_, records):
            for index, row in records:
                if index in need:
                    page[index] = row
                    if len(page) == len(need):
                        break
    deferred = []
    if not query.exact:
        for index, row in page.items():
            for j, cell in enumerate(row):
                if len(cell) > 512:
                    deferred.append(DeferredCell(row_index=index, column=j, characters=len(cell)))
                    row[j] = cell[:44]
    return CodeTablePage(
        sha256=query.sha256, total_rows=total, columns=columns,
        count=len(positions), offset=offset, matches=matches,
        row_indices=indices, rows=[page[i] for i in indices], deferred=deferred,
        varying_columns=sorted(varying) if basis else None,
        nonempty_columns=sorted(nonempty) if basis else None,
    )


def read_page(service, owner, research_id, run_id, name, query):
    return _page(_verified(service, owner, research_id, run_id, name, query), query)


def read_upload_page(service, owner, research_id, file_id, query):
    return _page(_uploaded(service, owner, research_id, file_id, query), query)


def export_columns(service, owner, research_id, run_id, name, query):
    return _project(_verified(service, owner, research_id, run_id, name, query), query)


def export_upload_columns(service, owner, research_id, file_id, query):
    return _project(_uploaded(service, owner, research_id, file_id, query), query)


def _project(open_records, query):
    """Keep literal values and chosen order. A projection is not a new scientific artifact."""
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    last = max(query.columns)

    def project(row):
        if last >= len(row):
            raise InvalidInputError("此行没有所选字段。请下载原表核对。")
        return [row[column] for column in query.columns]

    with open_records() as (columns, records):
        writer.writerow(project(columns))
        if query.row_indices is None:
            for _, row in records:
                writer.writerow(project(row))
        else:
            selected = set(query.row_indices)
            found = {i: project(row) for i, row in records if i in selected}
            if len(found) != len(selected):
                raise ConflictError("所选记录不属于这份原数表，请重新选择。")
            writer.writerows(found[i] for i in query.row_indices)
    return out.getvalue().encode("utf-8-sig")
