"""Record positions behind saved calculation tables and chart marks.

The result file remains the original. Index only positions, never values or a
join guessed from equal column names. A bad column cannot discard a computation.
"""

import csv
import hashlib
import json
from functools import cache

from sqlalchemy import select

from grammosaic.app.storage import CodeMarkLinks, CodeRecordLinks, CodeRunRow
from grammosaic.data.sources.record_files import delimited_rows
from grammosaic.errors import NotFoundError
from grammosaic.research.code_basis import sibling_csv
from grammosaic.research.objects import RecordTarget


def _records(directory, item, fmt):
    from grammosaic.research.code import _safe_file

    raw = _safe_file(directory, item.name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != item.sha256:
        raise ValueError("File changed")
    return delimited_rows(raw, fmt)


def _positions(records, field, length, selection, subset):
    columns = next(records, [])
    if columns.count(field) != 1:
        raise ValueError("Missing or ambiguous link column")
    index = columns.index(field)
    result = []
    for row in records:
        if index >= len(row):
            raise ValueError("Missing link cell")
        values = json.loads(row[index])
        if type(values) is int:
            values = [values]
        if not isinstance(values, list) or any(
            type(i) is not int or not 0 <= i < length or (subset is not None and i not in subset)
            for i in values
        ):
            raise ValueError("Not a position in the declared mount")
        # Correspondence does not encode multiplicity or reassign weights.
        result.append(list(dict.fromkeys(selection[i] if selection else i for i in values)))
    return result


def index_links(root, run):
    """Build once, and only for explicitly linked output columns, before the write transaction."""
    uses = run.science_choices and run.science_choices.calculation_inputs
    if not uses:
        return []
    inputs = {item.name: item for item in run.resolved_files}
    products = {item.name: item for item in run.artifacts}
    links = {}

    @cache
    def length(name, sibling):
        if sibling:
            rows = _records(root / "work" / "outputs", products[sibling], "csv")
        else:
            item = inputs[name]
            if item.kind not in {"artifact", "upload", "knowledge"} or item.format not in {
                "csv",
                "tsv",
            }:
                raise ValueError("Unsupported record input")
            if item.kind == "artifact" and item.format != "csv":
                raise ValueError("The source must support exact row reads")
            if item.provenance.get("borrowed"):
                return item.rows
            rows = _records(root / "files", item, item.format)
        next(rows, None)
        return sum(1 for _ in rows)

    for use in uses:
        field = use.source_rows_column
        product = products.get(use.output)
        if not field or not product:
            continue
        key = (run.id, use.output, use.name, field)
        try:
            if not product.name.lower().endswith(".csv"):
                raise ValueError("An output CSV is required")
            sibling = sibling_csv(use.name, use.output, products)
            selection = None if sibling else (
                inputs[use.name].provenance.get("selection") or {}
            ).get("row_indices")
            rows = _positions(
                _records(root / "work" / "outputs", product, "csv"),
                field,
                length(use.name, sibling),
                selection,
                set(use.row_indices) if use.row_indices else None,
            )
        except (
            ValueError,
            KeyError,
            IndexError,
            RecursionError,
            csv.Error,
            OSError,
            NotFoundError,
        ):
            product.unresolved_row_links = [*(product.unresolved_row_links or []), use.name]
            continue
        links[key] = CodeRecordLinks(
            run_id=run.id, output=use.output, mount=use.name, column=field, positions=rows
        )
    return list(links.values())


def at_selection(session, product, source, key, focus):
    """Restrict an edge to either an original selection or its corresponding output records."""
    if not key or not focus.row_indices:
        return product, source
    forward = focus.overlaps(source)
    if not forward and not focus.overlaps(product):
        return product, source
    saved = session.get(CodeRecordLinks, key)
    if saved is None:
        return product, source
    if forward:
        selected = set(focus.row_indices)
        outputs = [i for i, rows in enumerate(saved.positions) if not selected.isdisjoint(rows)]
    else:
        outputs = focus.row_indices
    if any(i >= len(saved.positions) for i in outputs):
        return product, source
    inputs = list(dict.fromkeys(position for i in outputs for position in saved.positions[i]))
    if not inputs:
        return None
    return (
        product.model_copy(update={"row_indices": outputs}),
        source.model_copy(update={"row_indices": inputs}),
    )


def index_marks(run_id, name, view):
    """Use the resolved selections, including generated marks and separate member tables."""
    chart = view.chart
    primary = chart.source.run_id or run_id, chart.source.artifact_name
    positions = {}
    for mark in view.selections:
        for source in mark.sources:
            key = source.run_id or run_id, source.artifact_name
            rows = positions.setdefault(key, {}).setdefault(mark.id, {})
            rows.update(dict.fromkeys(source.row_indices))
    displayed = [
        column for column in (
            chart.x, chart.y, chart.group, chart.lower, chart.upper, chart.point_key,
            *chart.denominator_columns,
        ) if column
    ]
    return [
        CodeMarkLinks(
            source_run=source[0], source_name=source[1], run_id=run_id, output=name,
            positions={key: list(rows) for key, rows in marks.items()},
            columns=displayed if source == primary else [],
        )
        for source, marks in positions.items()
    ]


def referencing_marks(session, research_id, focus):
    """Look up only charts using this table. A member row alone cannot prove column use."""
    if focus.kind != "code" or focus.pointer or focus.selection_ids:
        return
    query = select(CodeMarkLinks).join(CodeRunRow, CodeRunRow.id == CodeMarkLinks.run_id).where(
        CodeRunRow.research_id == research_id, CodeMarkLinks.source_run == focus.id,
    )
    if focus.artifact_name:
        query = query.where(CodeMarkLinks.source_name == focus.artifact_name)
    selected = set(focus.row_indices or ())
    for binding in session.scalars(query):
        if focus.column and binding.columns and focus.column not in binding.columns:
            continue
        marks = [
            key for key, positions in binding.positions.items()
            if not selected or not selected.isdisjoint(positions)
        ]
        if marks:
            yield RecordTarget(
                kind="code", id=binding.run_id, artifact_name=binding.output,
                selection_ids=marks if selected or not binding.columns else None,
            ), not focus.column or focus.column in binding.columns
