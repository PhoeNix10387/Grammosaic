"""Follow a plotted row through its declared calculation inputs.

Use the same verified positions as evidence tracing. A positional dependency
alone says nothing about membership, a denominator or an observation unit.
"""

from collections import defaultdict

from grammosaic.errors import InvalidInputError
from grammosaic.research.code_basis import sibling_csv
from grammosaic.research.evidence_parts import ChartUpload


def table_fields(table, *, serialized=False):
    if isinstance(table, ChartUpload):
        return {"upload": table.model_dump() if serialized else table}
    return {"run_id": table[0], "artifact_name": table[1]}


def file_name(table):
    return table.filename if isinstance(table, ChartUpload) else table[1]


def uploaded_records(service, owner, study, table, indices):
    from grammosaic.research.code_inputs import path_format
    from grammosaic.research.files import selected_records, verified_original

    original, data = verified_original(service, owner, study, table.file_id)
    if original["sha256"] != table.sha256 or original["filename"] != table.filename:
        from grammosaic.errors import ConflictError

        raise ConflictError("图中成员所用的上传原件与当前版本不一致。")
    fmt = path_format(original["filename"], original["media_type"])
    return selected_records(data, fmt, indices)


def member_dimensions(source):
    """The unit and the columns that identify one member within a table."""
    return (
        source.member_unit, source.glottocode_column,
        source.language_key_column, source.society_key_column,
    )


def member_overlap(mark_id, filename):
    return InvalidInputError(
        f"Mark {mark_id} in the plot both uses and excludes records from {filename}. "
        "Use excluded only for records omitted from the entire mark. For sets that "
        "both enter a comparison, label each with member_group and omit member_role."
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

    from grammosaic.research.code import read_run
    from grammosaic.storage.workspace import CodeRecordLinks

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
        elif item and item.kind == "upload" and item.format in {"csv", "tsv"}:
            original = item.provenance["upload"]
            if original["sha256"] == item.sha256:
                target = ChartUpload(file_id=original["id"], sha256=item.sha256,
                                     filename=original["filename"])
        # Keep unknown declarations in the ambiguity check. A second, broken
        # link must not turn an ambiguous column into a unique member source.
        yield column, use.name, target, saved.get((use.name, column))


def _members(spec, table, links, selections, headers, empty):
    from grammosaic.research.code_views import EmptyMemberLink, UploadSource, ViewSource

    if spec.glottocode_column is None and "glottocode" in headers:
        spec = spec.model_copy(update={"glottocode_column": "glottocode"})
    for key in (spec.language_key_column, spec.society_key_column, spec.glottocode_column):
        if key and headers.count(key) != 1:
            raise InvalidInputError(f"Expected one member column {key!r} in {file_name(table)}.")
    for mark, rows in zip(selections, links, strict=True):
        if not rows:
            empty[mark.id].append(EmptyMemberLink(
                **table_fields(table), **spec.model_dump(),
            ))
            continue
        fields = spec.model_dump(exclude={"source_rows_column"})
        if isinstance(table, ChartUpload):
            binding = UploadSource(upload=table, row_indices=rows, sample_members=True,
                                   derived_from=spec.source_rows_column, **fields)
        else:
            binding = ViewSource(
                **table_fields(table), row_indices=rows, sample_members=True, **fields,
            ).resolved(table[0], headers)
            binding._linked_column = spec.source_rows_column
        mark.sources.append(binding)


def _bind(service, owner, study, run, chart, selections, collecting, staged):
    from grammosaic.research.code import calculation_input, open_table_records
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
                f"member_links requires one verified CSV source or uploaded TSV for {column!r}. "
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
                if isinstance(table, ChartUpload) and table not in headers:
                    headers[table] = uploaded_records(service, owner, study, table, []).columns
                if table not in headers:
                    if collecting and table[0] == run.id:
                        path, data = _current_file(service, run, table[1]), None
                    else:
                        path = table[1]
                        data, _ = calculation_input(service, owner, study, *table)
                    with open_table_records(path, data=data) as (columns, _):
                        headers[table] = columns
                _members(declared[column], table, links, selections, headers[table], empty)
                continue
            # Keep other position columns distinct even when they happen to
            # use the same rows, a different ordering, or another empty set.
            for mark, rows in zip(selections, links, strict=True):
                result[mark.id].append(ChartRecordLink(
                    **table_fields(table), source_rows_column=column,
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
            key = spec.table_key(), member_dimensions(spec)
            populations.setdefault(key, {}).setdefault(spec.member_role, set())
        for source in mark.sources:
            if not source.sample_members:
                continue
            key = source.table_key(), member_dimensions(source)
            roles = populations.setdefault(key, {})
            roles.setdefault(source.member_role, set()).update(source.row_indices)
        for (table, _), roles in populations.items():
            excluded = roles.get("excluded", set())
            if any(excluded & rows for role, rows in roles.items() if role != "excluded"):
                raise member_overlap(mark.id, file_name(table))
            if "denominator" in roles and not roles.get("numerator", set()) <= roles["denominator"]:
                raise InvalidInputError(
                    "The complete denominator must include every numerator record "
                    "in the same member table and unit."
                )
    return linked, empty
