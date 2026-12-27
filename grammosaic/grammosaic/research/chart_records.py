"""Follow a plotted row through its declared calculation inputs.

Use the same verified positions as evidence tracing. A positional dependency
alone says nothing about membership, a denominator or an observation unit.
"""

import csv
from collections import defaultdict

from grammosaic.errors import InvalidInputError
from grammosaic.research.code_basis import sibling_csv


def member_dimensions(source):
    """The unit and the columns that identify one member within a table."""
    return (
        source.member_unit, source.glottocode_column,
        source.language_key_column, source.society_key_column,
    )


def has_calculation_links(run, source):
    if source.run_id and source.run_id != run.id:
        return True  # The calculation belongs to the other run.
    choices = getattr(run, "science_choices", None)
    return bool(choices and any(
        use.output == source.artifact_name and use.source_rows_column
        for use in choices.calculation_inputs or ()
    ))


def _inputs(service, owner, study, run, source, staged):
    """Use staged indices only for this run, otherwise read committed links once."""
    from sqlalchemy import select

    from grammosaic.app.storage import CodeRecordLinks
    from grammosaic.research.code import read_run

    if source.run_id != run.id:
        run = read_run(service, owner, study, source.run_id)
        staged = None
    if not has_calculation_links(run, source):
        return
    name = source.artifact_name
    files = {item.name for item in run.artifacts}
    mounts = {item.name: item for item in run.resolved_files}
    if staged is None:
        with service.database.session() as session:
            staged = list(session.scalars(
                select(CodeRecordLinks).filter_by(run_id=run.id, output=name)
            ))
    saved = {
        (item.mount, item.column): item
        for item in staged if item.run_id == run.id and item.output == name
    }
    for use in run.science_choices.calculation_inputs:
        column = use.source_rows_column
        if not column or use.output != name:
            continue
        target = None
        if sibling := sibling_csv(use.name, name, files):
            target = run.id, sibling
        elif (
            (item := mounts.get(use.name)) and item.kind == "artifact" and item.format == "csv"
        ):
            origin = item.provenance
            target = origin["run_id"], origin["artifact"]["name"]
        # Keep unknown declarations in the ambiguity check. A second, broken
        # link must not turn an ambiguous column into a unique member source.
        yield column, use.name, target, saved.get((use.name, column))


def _headers(path, name):
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return next(csv.reader(stream, strict=True), [])
    except (csv.Error, UnicodeError) as error:
        raise InvalidInputError(f"Cannot read columns in {name}.") from error


def _members(spec, table, links, selections, headers, empty):
    from grammosaic.research.code_views import EmptyMemberLink, ViewSource

    if spec.glottocode_column is None and "glottocode" in headers:
        spec = spec.model_copy(update={"glottocode_column": "glottocode"})
    for key in (spec.language_key_column, spec.society_key_column, spec.glottocode_column):
        if key and headers.count(key) != 1:
            raise InvalidInputError(f"Expected one member column {key!r} in {table[1]}.")
    for mark, rows in zip(selections, links, strict=True):
        if not rows:
            empty[mark.id].append(EmptyMemberLink(
                run_id=table[0], artifact_name=table[1], **spec.model_dump(),
            ))
            continue
        binding = ViewSource(
            run_id=table[0], artifact_name=table[1], row_indices=rows, sample_members=True,
            **spec.model_dump(exclude={"source_rows_column"}),
        ).resolved(table[0], headers)
        binding._linked_column = spec.source_rows_column
        mark.sources.append(binding)


def _bind(service, owner, study, run, chart, selections, collecting, staged):
    from grammosaic.research.code import read_artifact
    from grammosaic.research.code_record_links import mapped_rows
    from grammosaic.research.code_views import ChartRecordLink, _current_file, chart_source_rows

    declared = {link.source_rows_column: link for link in chart.member_links}
    if not declared and not has_calculation_links(run, chart.source):
        return {}, {}
    inputs = defaultdict(dict)
    for column, mount, table, index in _inputs(service, owner, study, run, chart.source, staged):
        inputs[column][mount] = table, index
    for column in declared:
        values = list(inputs[column].values())
        if len(values) != 1 or values[0][0] is None or values[0][1] is None:
            raise InvalidInputError(
                f"member_links requires one verified CSV source for {column!r}. "
                "Use the exact calculation input column or supply explicit selections."
            )
    if not inputs:
        return {}, {}
    result = defaultdict(list)
    empty = defaultdict(list)
    headers = {}
    indices = [chart_source_rows(chart, mark) for mark in selections]
    for column, candidates in inputs.items():
        for table, index in candidates.values():
            if table is None or index is None:
                continue
            # The index already translates a selected mount back to original coordinates.
            links = [mapped_rows(index, rows) for rows in indices]
            if any(rows is None for rows in links):
                if column in declared:
                    raise InvalidInputError(f"Incomplete member positions for {column!r}.")
                continue
            if column in declared:
                if chart.contributions and table == (
                    chart.contributions.run_id, chart.contributions.artifact_name
                ):
                    raise InvalidInputError(
                        "Contributions already bind the member table. Omit its member_links."
                    )
                if table not in headers:
                    path = (
                        _current_file(service, run, table[1])
                        if collecting and table[0] == run.id
                        else read_artifact(service, owner, study, *table)[0]
                    )
                    headers[table] = _headers(path, table[1])
                _members(declared[column], table, links, selections, headers[table], empty)
                continue
            # Keep other position columns distinct even when they happen to
            # use the same rows, a different ordering, or another empty set.
            for mark, rows in zip(selections, links, strict=True):
                result[mark.id].append(ChartRecordLink(
                    run_id=table[0], artifact_name=table[1], source_rows_column=column,
                    row_indices=rows,
                ))
    return dict(result), dict(empty)


def bind_records(service, owner, study, run, chart, selections, *, collecting, staged):
    """Apply one membership check to authored, contribution and positional bindings."""
    linked, empty = _bind(
        service, owner, study, run, chart, selections, collecting, staged
    )
    for mark in selections:
        populations = {}
        for spec in empty.get(mark.id, ()):
            key = spec.run_id, spec.artifact_name, member_dimensions(spec)
            populations.setdefault(key, {}).setdefault(spec.member_role, set())
        for source in mark.sources:
            if not source.sample_members:
                continue
            key = source.run_id, source.artifact_name, member_dimensions(source)
            roles = populations.setdefault(key, {})
            roles.setdefault(source.member_role, set()).update(source.row_indices)
        for roles in populations.values():
            excluded = roles.get("excluded", set())
            if any(excluded & rows for role, rows in roles.items() if role != "excluded"):
                raise InvalidInputError("Excluded records cannot contribute to the same mark.")
            if "denominator" in roles and not roles.get("numerator", set()) <= roles["denominator"]:
                raise InvalidInputError(
                    "The complete denominator must include every numerator record "
                    "in the same member table and unit."
                )
    return linked, empty
