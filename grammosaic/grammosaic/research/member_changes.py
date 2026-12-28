"""Compare chart denominators through uniquely identified original observations."""

from collections import Counter
from dataclasses import dataclass
from functools import cache

from grammosaic.data.sources.record_files import delimited_format, delimited_rows
from grammosaic.errors import GrammosaicError
from grammosaic.platform.contracts import Model
from grammosaic.research.code import artifact_rows, read_run_fields
from grammosaic.research.code_views import chart_source_rows, read_view
from grammosaic.research.evidence_parts import ChartUpload
from grammosaic.research.files import verified_original
from grammosaic.research.source_excerpts import CitedRow


class MembershipChange(Model):
    group: str
    entered: bool
    row: CitedRow


class Unlinked(ValueError):
    """The saved information does not identify comparable individual records."""


def singleton(values):
    unique = set(values)
    if len(unique) != 1:
        raise Unlinked()
    return unique.pop()


@dataclass(frozen=True)
class Members:
    unit: str
    table: ChartUpload | tuple[str, str]
    rows: tuple[int, ...]


def group_members(chart, group):
    # Rate cells must come from the very same plotted row. No inference from a
    # mark label, bar ordering, CSV name, or a numerical coincidence.
    if not (isinstance(group.denominator, list) and isinstance(group.numerator, list)):
        raise Unlinked()
    run_id, name, index = singleton(
        (c.run_id, c.artifact_name, c.row_index) for c in group.denominator + group.numerator
    )
    source = chart.chart.source
    if (run_id, name) != (source.run_id, source.artifact_name):
        raise Unlinked()
    marks = [obj for obj in chart.selections if chart_source_rows(chart.chart, obj) == [index]]
    if len(marks) != 1:
        raise Unlinked()
    sources = [s for s in marks[0].sources if s.sample_members and s.member_role == "denominator"]
    if len(sources) != 1:
        raise Unlinked()
    selected = sources[0]
    if not selected.member_unit:
        raise Unlinked()
    rows = tuple(selected.row_indices)
    if len(rows) != group.denominator_count or len(set(rows)) != len(rows):
        raise Unlinked()
    return Members(selected.member_unit, selected.table_key(), rows)


def original_members(headers, records, table, selected):
    """Project every original column and require an exact one-to-one match.

    The indices of generated tables are independent. Scripts can filter, sort
    or rename the file. A duplicated observation cannot be resolved by order.
    """
    if not headers or not all(headers) or len(set(headers)) != len(headers):
        raise Unlinked()
    if any(table.columns.count(name) != 1 for name in headers):
        raise Unlinked()
    positions = [table.columns.index(name) for name in headers]
    keys = [tuple(row[i] for i in positions) for row in table.rows]
    occurrences = Counter(keys)
    result = set()
    for index in selected:
        key = keys[index]
        if occurrences[key] != 1 or not records.get(key):
            raise Unlinked()
        result.add(records[key])
    return result


def compare_members(service, owner, rid, before, after, old_chart, new_chart):
    """Only called on demand. Never attach the table to report previews or task state."""

    @cache
    def table(run, name):
        return artifact_rows(service, owner, rid, run, name, None)

    @cache
    def uploads(origin):
        if isinstance(origin, ChartUpload):
            return {(origin.file_id, origin.sha256)}
        run, _ = origin
        mounted = read_run_fields(service, owner, rid, run, "resolved_files")["resolved_files"]
        return {
            (f["provenance"]["upload"]["id"], f["sha256"])
            for f in mounted
            if f["kind"] == "upload" and (f.get("provenance") or {}).get("upload")
        }

    def sources(chart, value):
        view = read_view(service, owner, rid, chart.run_id, chart.artifact_name)
        return [
            (group.label, group_members(view, group))
            for group in (value.focal, value.reference)
            if group
        ]

    try:
        old, new = sources(old_chart, before), sources(new_chart, after)
        file_id, digest = singleton(set.intersection(*(uploads(m.table) for _, m in old + new)))
        item, raw = verified_original(service, owner, rid, file_id)
        fmt = delimited_format(item["filename"], item["media_type"])
        if digest != item["sha256"] or not fmt:
            return None
        source = delimited_rows(raw, fmt)
        headers = next(source, [])
        original, lookup = {}, {}
        for number, row in enumerate(source, 2):
            original[number] = row
            key = tuple(row)
            lookup[key] = number if key not in lookup else None

        def positions(members):
            # Verified upload positions survive repeated identifiers and identical records.
            if isinstance(members.table, ChartUpload):
                return {i + 2 for i in members.rows}
            return original_members(headers, lookup, table(*members.table), members.rows)

        result = []
        for (label, left), (other, right) in zip(old, new, strict=True):
            if label != other or left.unit != right.unit:
                return None
            a, b = positions(left), positions(right)
            for number in sorted(a ^ b):
                row = CitedRow(
                    file_id=file_id,
                    filename=item["filename"],
                    sha256=digest,
                    path=(item.get("archive") or {}).get("path"),
                    number=number,
                    columns=headers,
                    cells=original[number],
                )
                result.append(MembershipChange(group=label, entered=number in b, row=row))
        return result
    except (GrammosaicError, ValueError, KeyError, IndexError, OSError):
        # A missing artifact does not invalidate the two saved comparisons.
        return None
