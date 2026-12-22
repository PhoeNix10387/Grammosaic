"""What was mounted is known; which mounts contributed to a free program is not inferred."""

from typing import Literal

from pydantic import Field, StrictInt
from sqlalchemy import JSON, func, select

from grammosaic.platform.contracts import Model


RunStatus = Literal["queued", "running", "succeeded", "failed", "stopped", "timed_out"]


class CalculationInput(Model):
    name: str = Field(
        min_length=1, description="Exact file mount used, including inherited mounts."
    )
    output: str = Field(min_length=1, description="One output file name or stdout.")
    row_indices: list[StrictInt] | None = Field(
        default=None,
        min_length=1,
        description=(
            "Zero-based positions in the mounted CSV after any file selection, excluding the "
            "header. Omit when using the whole mount or when exact use is unknown."
        ),
    )


def declarations(run):
    if run.get("status") != "succeeded" and not (
        run.get("status") == "failed" and run.get("case_results")
    ):
        return ()
    files = {item["name"] for item in run.get("artifacts") or ()}
    return [
        use
        for use in (run.get("science_choices") or {}).get("calculation_inputs") or ()
        if (use["output"] == "stdout" and run["status"] == "succeeded") or use["output"] in files
    ]


def used_files(files, declared, output=None):
    names = {d["name"] for d in declared if not output or output == d["output"]}
    return [f for f in files if f.get("name") in names]


def validate_inputs(choices, files):
    from grammosaic.errors import InvalidInputError

    if not choices or not choices.calculation_inputs:
        return
    mounts = {item.name for item in files}
    for entry in choices.calculation_inputs:
        if entry.name not in mounts:
            raise InvalidInputError("The declared calculation input must name a mounted file.")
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
            if item.kind != "artifact" or not item.provenance["artifact"]["name"].lower().endswith(
                ".csv"
            ):
                raise InvalidInputError("Selected records require a saved CSV artifact.")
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
        "sample_ref": "provenance.sample_ref",
        "sample_reading": "provenance.sample_reading",
        "weighting": "provenance.weighting",
    }
    if include_materials:
        fields["materials"] = "provenance.materials"
    else:
        fields.update(
            view="provenance.artifact_name",
            selections="provenance.selection_ids",
        )
    return array_fields(model, "resolved_files", fields)
