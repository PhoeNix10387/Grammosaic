"""Record positions behind saved calculation tables and chart marks.

The result file remains the original. Index only positions, never values or a
join guessed from equal column names. A bad column cannot discard a computation.
"""

import csv
import hashlib
import json
from dataclasses import dataclass
from functools import cache

from sqlalchemy import select

from grammosaic.data.sources.record_files import delimited_rows
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.code_basis import UnresolvedRowLink, sibling_csv
from grammosaic.research.evidence_parts import SampleReading
from grammosaic.research.objects import RecordTarget
from grammosaic.storage.workspace import CodeMarkLinks, CodeRecordLinks, CodeRunRow


def _verified_bytes(directory, item):
    from grammosaic.research.code import _safe_file

    raw = _safe_file(directory, item.name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != item.sha256:
        raise ValueError("File changed")
    return raw


def _records(directory, item, fmt):
    return delimited_rows(_verified_bytes(directory, item), fmt)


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
            if item.kind == "common_sample" and item.format == "json":
                sample = json.loads(_verified_bytes(root / "files", item))
                members = sample.get("members")
                if (
                    not isinstance(members, list)
                    or sample.get("sample_ref") != item.provenance["sample_ref"]
                    or len(members) != item.rows
                ):
                    raise ValueError("A frozen members array is required")
                return len(members)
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
            failure = UnresolvedRowLink(name=use.name, source_rows_column=field)
            product.unresolved_row_links = [*(product.unresolved_row_links or []), failure]
            continue
        links[key] = CodeRecordLinks(
            run_id=run.id, output=use.output, mount=use.name, column=field, positions=rows
        )
    return list(links.values())


class MountedMembers:
    """Translate a mount position to the parent row addressed by an estimate and back."""

    def __init__(self, session, study):
        from grammosaic.research.common_samples import mounted_coordinates

        self.coordinates = cache(lambda ref: mounted_coordinates(session, study, ref))

    def target(self, source, position):
        reading = source.sample_reading
        if reading and (estimate := reading.estimate):
            rows, _ = self.coordinates(source.id)
            if position >= len(rows):
                raise ConflictError("计算所指的成员超出了冻结样本。")
            parent, values = rows[position]
            axis = estimate.contrast
            group = str(values[axis.column])
            part = next(
                (side for side in ("reference", "comparison") if getattr(axis, side) == group),
                "other_group",
            )
            selected = estimate.model_copy(
                update={"part": part, "search": None, "parent_index": parent}
            )
            location = reading.model_copy(update={"estimate": selected})
        else:
            location = SampleReading(
                weighting=reading.weighting if reading else "members", member_index=position
            )
        return source.model_copy(update={"sample_reading": location})

    def locate(self, source, focus):
        """Filters on the displayed contribution do not change the mounted population."""
        reading = focus.sample_reading
        if focus.kind != "common_sample" or focus.id != source.id or not reading:
            return None
        mounted = source.sample_reading
        if mounted and mounted.estimate:
            selected = reading.estimate
            if selected is None or selected.parent_index is None:
                return None
            view = {"estimate": {"part", "search", "parent_index"}}
            if reading.model_dump(exclude=view) != mounted.model_dump(exclude=view):
                return None
            _, inverse = self.coordinates(source.id)
            if selected.parent_index in inverse:
                return inverse[selected.parent_index], focus
            return None
        index = reading.member_index
        if index is not None:
            member = self.target(source, index)
            if member.overlaps(focus):
                return index, member
        return None


def mapped_rows(saved, selected):
    """Original CSV positions in first-use order. None is unknown, [] is known empty."""
    if saved is None or any(i >= len(saved.positions) for i in selected or ()):
        return None
    indices = range(len(saved.positions)) if selected is None else selected
    return list(dict.fromkeys(i for row in indices for i in saved.positions[row]))


def fixed_records(index, rowwise):
    """One contributor today does not mean that a new member cannot change this result."""
    return (
        rowwise is True and index is not None and bool(index.positions)
        and all(len(row) == 1 for row in index.positions)
    )


@dataclass(frozen=True)
class RecordSelection:
    """Follow a citation to frozen input positions, never by matching data values.

    None means the whole table, an empty set means no contributing rows. Losing
    one positional link makes downstream uses uncertain even if later links exist.
    """

    rows: frozenset[int] | None = None
    marks: frozenset[str] | None = None
    uncertain: bool = False
    aggregate: bool = False

    @classmethod
    def cited(cls, location):
        rows, marks = location.get("row_indices"), location.get("selection_ids")
        return cls(frozenset(rows) if rows else None, frozenset(marks) if marks else None)

    def chart_sources(self, links, run_id, name, origin):
        if self.marks:
            found = set()
            for source in links.marks(run_id, name):
                marks = self.marks.intersection(source.positions)
                if not marks:
                    continue
                found.update(marks)
                rows = frozenset(i for mark in marks for i in source.positions[mark])
                if rows:
                    yield source.source_run, source.source_name, RecordSelection(
                        rows, uncertain=self.uncertain, aggregate=self.aggregate
                    )
            if self.marks == found:
                return
        yield origin.get("run_id") or run_id, origin["artifact_name"], RecordSelection(
            uncertain=self.uncertain or bool(self.marks), aggregate=self.aggregate
        )

    def on_input(self, links, run_id, item, use):
        """A validated index already addresses the original rows of a remounted selection."""
        if self.rows == frozenset():
            return self
        if column := use.get("source_rows_column"):
            key = run_id, use["output"], item["name"], column
            saved = links.rows(key)
            rows = mapped_rows(saved, self.rows)
            if rows is not None:
                # A summary can gain previously absent members. Keep that case
                # distinct from a cited individual with a fixed original position.
                summary = self.aggregate or self.rows is None or not fixed_records(
                    saved, use.get("rowwise")
                )
                return RecordSelection(
                    frozenset(rows), uncertain=self.uncertain, aggregate=summary
                )
        rows = use.get("row_indices")
        if original := (item.get("source_selection") or {}).get("row_indices"):
            rows = [original[i] for i in rows] if rows else original
        return RecordSelection(
            frozenset(rows) if rows else None,
            frozenset(item["selections"]) if item.get("selections") else None,
            self.uncertain or bool(column or self.rows or self.marks),
            self.aggregate,
        )


class SelectionIndex:
    """Read each declared index once per projection, without retaining it across studies."""

    def __init__(self, session):
        self.rows = cache(lambda key: session.get(CodeRecordLinks, key))
        self.marks = cache(
            lambda run, name: tuple(session.scalars(
                select(CodeMarkLinks).filter_by(run_id=run, output=name)
            ))
        )


def member_positions(session, product, source, key, focus):
    """Return selected member coordinates once per binding. None is unknown, [] is empty."""
    if (
        source.kind != "common_sample"
        or not key
        or not focus.row_indices
        or not product.overlaps(focus)
    ):
        return None
    return mapped_rows(session.get(CodeRecordLinks, key), focus.row_indices)


def at_selection(session, product, source, key, focus, members):
    """Restrict an edge to either an original selection or its corresponding output records."""
    if not key:
        return product, source
    if source.kind == "common_sample":
        location = members.locate(source, focus)
        if location is None:
            return product, source
        position, member = location
        saved = session.get(CodeRecordLinks, key)
        if not saved:
            return product, source
        outputs = [i for i, rows in enumerate(saved.positions) if position in rows]
        if not outputs:
            return None
        return product.model_copy(update={"row_indices": outputs}), member
    if not focus.row_indices:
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
            # An upload is reached through the plotted calculation's positional
            # index. Only actual output tables belong in the artifact index.
            if getattr(source, "upload", None):
                continue
            key = source.run_id or run_id, source.artifact_name
            rows = positions.setdefault(key, {}).setdefault(mark.id, {})
            rows.update(dict.fromkeys(source.row_indices))
    displayed = [
        column for column in (
            chart.x, chart.y, chart.group, chart.lower, chart.upper, chart.point_key,
            *chart.numerator_columns,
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
