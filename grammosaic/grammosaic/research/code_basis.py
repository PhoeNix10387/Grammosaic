"""What was mounted is known; which mounts contributed to a free program is not inferred."""

from typing import Literal

from pydantic import Field, StrictBool, StrictInt
from sqlalchemy import JSON, func, select

from grammosaic.platform.contracts import Model

RunStatus = Literal["queued", "running", "succeeded", "failed", "stopped", "timed_out"]


class UnresolvedRowLink(Model):
    """One unverified position column on the containing output artifact."""

    name: str
    source_rows_column: str


class CalculationInput(Model):
    name: str = Field(
        min_length=1, description="Exact mount name, or outputs/<file.csv> with source_rows_column "
        "for detail rows saved alongside the summary in this run."
    )
    output: str = Field(min_length=1, description="One output file name or stdout.")
    source_rows_column: str | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="Column in the output CSV. Required for an outputs/ source, optional for "
        "a mount. Each cell holds the contributing row index or JSON array of indices in "
        "the source CSV or uploaded TSV, zero-based without the header. For a common_sample "
        "JSON mount use zero-based positions in the mounted members array, after any restriction. "
        "Never substitute parent_index, source_positions or native ordinals. Audit rows are a "
        "different population. Use [] for a known empty contribution. Omit the entire outputs/ "
        "link if correspondence is unknown.",
    )
    rowwise: StrictBool | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "With source_rows_column, set true only if each output record reads one fixed "
            "source record independently of population size. Omit for aggregates, even "
            "one-member groups, or if unsure."
        ),
    )
    pairing_side: Literal["baseline", "scenario", "both"] | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description=(
            "For a pairing_scenario file only. Identify which side informed this output. "
            "Omit when unknown."
        ),
    )
    row_indices: list[StrictInt] | None = Field(
        default=None,
        min_length=1,
        description=(
            "Zero-based positions in the mounted CSV (or uploaded TSV) after any selection, "
            "excluding the header. Omit when using the whole mount or when exact use is unknown."
        ),
    )


def declarations(run):
    if run.get("status") != "succeeded" and not (
        run.get("status") == "failed" and run.get("case_results")
    ):
        return ()
    files = {item["name"] for item in run.get("artifacts") or ()}
    declared = [
        use
        for use in (run.get("science_choices") or {}).get("calculation_inputs") or ()
        if (use["output"] == "stdout" and run["status"] == "succeeded") or use["output"] in files
    ]
    if run.get("assessment") and len(run.get("resolved_files") or ()) == 1:
        # A host-scored assessment has one sealed input. Its outputs cannot
        # come from another mount, even when the worker is silent about them.
        bound = run["resolved_files"][0]["name"]
        linked = {u["output"] for u in declared if u["name"] == bound}
        declared.extend(dict(name=bound, output=name) for name in sorted(files - linked))
    return declared


def sibling_csv(name, output, artifacts):
    """Resolve a declaration against published artifact names, never a supplied path."""
    prefix, _, table = name.partition("/")
    if (
        prefix == "outputs"
        and table != output
        and table.lower().endswith(".csv")
        and table in artifacts
    ):
        return table
    return None


def bound_inputs(run, output=None):
    """Resolve only explicit uses. A sibling CSV is not an additional mount."""
    mounted = {item["name"]: item for item in run.get("resolved_files") or ()}
    files = {item["name"] for item in run.get("artifacts") or ()}
    for use in declarations(run):
        if output and use["output"] != output:
            continue
        if item := mounted.get(use["name"]):
            yield item, use
        elif use.get("source_rows_column") and (
            table := sibling_csv(use["name"], use["output"], files)
        ):
            yield (
                dict(kind="artifact", name=use["name"], run_id=run["id"], artifact_name=table),
                use,
            )


def inputs_for(run, output=None):
    """One dependency per known use. Preserve the side of a paired comparison."""
    for item, use in bound_inputs(run, output):
        yield {**item, "pairing_side": use.get("pairing_side")}


def validate_inputs(choices, files):
    from grammosaic.errors import InvalidInputError

    if not choices or not choices.calculation_inputs:
        return
    mounts = {item.name: item for item in files}
    for entry in choices.calculation_inputs:
        if entry.name.startswith("outputs/") and entry.name not in mounts:
            # The source only exists after execution. Index it with the other published CSVs.
            if not entry.source_rows_column or entry.pairing_side or entry.row_indices:
                raise InvalidInputError(
                    f"For {entry.name} → {entry.output}, specify source_rows_column in the "
                    "output, without pairing_side or row_indices. Omit this link if unknown."
                )
            continue
        if entry.name not in mounts:
            raise InvalidInputError(
                "Name a mounted file, or use outputs/<file.csv> with source_rows_column "
                "for a table in this run."
            )
        if entry.pairing_side is not None and mounts[entry.name].kind != "pairing_scenario":
            raise InvalidInputError("A pairing side refers only to a paired scenario file.")
        if entry.row_indices and (
            min(entry.row_indices) < 0 or len(set(entry.row_indices)) != len(entry.row_indices)
        ):
            raise InvalidInputError("CSV record numbers must be distinct and nonnegative.")


def validate_rows(choices, files, directory):
    from grammosaic.errors import InvalidInputError
    from grammosaic.research.code import read_table_selection

    if not choices or not choices.calculation_inputs:
        return
    mounts = {item.name: item for item in files}
    for entry in choices.calculation_inputs:
        if entry.row_indices:
            item = mounts[entry.name]
            if item.provenance.get("borrowed"):
                if any(i < 0 or i >= item.rows for i in entry.row_indices):
                    raise InvalidInputError("所选记录超出借用表的范围。")
                continue
            if item.kind in {"upload", "knowledge"}:
                from grammosaic.research.files import selected_records

                selected_records(
                    (directory / entry.name).read_bytes(), item.format, entry.row_indices
                )
                continue
            if item.kind != "artifact" or not item.provenance["artifact"]["name"].lower().endswith(
                ".csv"
            ):
                raise InvalidInputError(
                    "Selected records require a CSV artifact or CSV/TSV upload."
                )
            read_table_selection(directory / entry.name, entry.row_indices, mounted_csv=True)


def array_fields(model, path, fields):
    """Project each persisted object's relation fields without loading its source data."""
    entries = func.json_each(model.payload, "$." + path).table_valued("value")
    pairs = [
        part
        for name, field in fields.items()
        for part in (name, func.json_extract(entries.c.value, "$." + field))
    ]
    return (
        select(func.json_group_array(func.json_object(*pairs), type_=JSON))
        .select_from(entries)
        .correlate(model)
        .scalar_subquery()
        .label(path)
    )


def mount_fields(model, *, include_materials=False):
    fields = {
        "kind": "kind",
        "name": "name",
        "run_id": "provenance.run_id",
        "artifact_name": "provenance.artifact.name",
        "source_selection": "provenance.selection",
        "upload_id": "provenance.upload.id",
        "upload_sha256": "provenance.upload.sha256",
        "upload_name": "provenance.upload.filename",
        "edition_id": "provenance.edition_id",
        "knowledge_use": "provenance.knowledge_use",
        "borrowed": "provenance.borrowed",
        "edition_input": "provenance.input_name",
        "sample_ref": "provenance.sample_ref",
        "scenario_ref": "provenance.scenario_ref",
        "sample_reading": "provenance.sample_reading",
        "weighting": "provenance.weighting",
        "selections": "provenance.selection_ids",
        "view": "provenance.artifact_name",
    }
    if include_materials:
        fields.update(
            materials="provenance.materials",
            population="provenance.population",
            target_column="provenance.target_column",
            predictor_columns="provenance.predictor_columns",
            isolate_with="provenance.isolate_with",
        )
    return array_fields(model, "resolved_files", fields)
