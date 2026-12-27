"""Cross-tabulations and their positions in one weighted, frozen sample."""

from collections import Counter
from typing import Literal

from pydantic import Field, model_validator

from grammosaic.data.exploration.measurement_reading import display_codes
from grammosaic.data.exploration.types import DescriptiveCell
from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.comparison_target import DesignUse
from grammosaic.research.estimate_contract import Allocation, EstimatePosition
from grammosaic.research.evidence_parts import SampleCoordinates, SampleReading


def descriptive_table(sample):
    """A request preserves display axes. A sample reference alone does not."""
    pair = sample.get("pair") or {}
    axes = pair.get("column_ids")
    if (
        not sample.get("sample_ref") or pair.get("kind") != "category_category"
        or not axes or len(axes) != 2 or not set(axes) <= set(sample.get("sample_column_ids", ()))
    ):
        return None
    return {
        "sample_ref":sample["sample_ref"],"view":"table","column_ids":axes,
        "weighting":"equal_language" if sample.get("basis")=="language_equal_paired" else "members",
    }


class SampleSelection(Model):
    sample_ref: str = Field(
        min_length=1,
        description="Exact frozen sample from coverage, material exploration or an attachment.",
    )
    design: DesignUse | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="Pass the design from the returned selection to retain its comparison.",
    )
    estimate: EstimatePosition | None = Field(
        default=None, exclude_if=lambda v:v is None,
        description="Compare two groups on frozen members. View contributions without rounding.",
    )
    weighting: Allocation | None = Field(
        default=None, description="Defaults to the selected design's rule, otherwise row counts."
    )
    column_ids: list[str] | None = Field(
        default=None,
        min_length=2,
        max_length=2,
        description=(
            "Row then column IDs. Pass the ordered IDs of the source view to reproduce it. "
            "For two columns, omission uses canonical order."
        ),
    )
    cell: SampleCoordinates | None = Field(
        default=None,
        description="Row then column codes of the selected cell.",
    )
    metric: Literal["row_proportion", "column_proportion", "joint_proportion"] | None = Field(
        default=None,
        description="Condition on this row, this column, or the whole sample. Requires a cell.",
    )

    @model_validator(mode="after")
    def metric_has_cell(self):
        if self.weighting == "equal_language_within_group" and not self.estimate:
            raise ValueError("Use estimate to name the grouping for within-group weights.")
        if self.estimate and (self.cell or self.column_ids or self.metric):
            raise ValueError("Request either a comparison or a table position.")
        if self.metric and not self.cell:
            raise ValueError("Choose a cell for this proportion.")
        return self


class SampleCell(DescriptiveCell):
    members: int


class SelectedCell(SampleCell):
    row_label: str
    column_label: str
    row_total: float
    column_total: float
    total: float
    row_members: int
    column_members: int
    qualifications: dict[str, int]


class SampleTable(Model):
    axes: list[str]
    row_labels: dict[str, str]
    column_labels: dict[str, str]
    row_totals: dict[str, float]
    column_totals: dict[str, float]
    total: float
    cells: list[SampleCell]


def tabulate(columns, members, query: SampleSelection, *, expand):
    """Indices always address the full input, even when a denominator is paged."""
    from research_methods import WeightedContingency

    axes = query.column_ids or list(columns)
    if len(axes) != 2 or len(set(axes)) != 2 or any(axis not in columns for axis in axes):
        raise InvalidInputError("Choose two distinct column_ids from this sample for the table.")
    if any(columns[a]["kind"] == "continuous" for a in axes):
        raise InvalidInputError(
            "Cross-tabulations require categorical columns. Read members for continuous values."
        )
    row, column = axes
    for axis in axes:
        display_codes((member["values"][axis] for member in members), axis)
    grid = WeightedContingency(
        (str(m["values"][row]), str(m["values"][column]), m["weight"]) for m in members
    )

    def label(axis, key):
        return columns[axis]["categories"].get(key, key)

    value = {"sample_reading": SampleReading(
        weighting=query.weighting,
        design=query.design,
        axes=axes,
        cell=query.cell,
        metric=query.metric,
    ).model_dump(mode="json", exclude_none=True)}
    if expand:
        rows = {key: label(row, key) for key in sorted(grid.row_totals)}
        cols = {key: label(column, key) for key in sorted(grid.column_totals)}
        value["table"] = {
            "axes": axes,
            "row_labels": rows,
            "column_labels": cols,
            "row_totals": grid.row_totals,
            "column_totals": grid.column_totals,
            "total": grid.total,
            "cells": [
                {**grid.cell(x, y), "members": len(grid.indices(row=x, column=y))}
                for x in rows
                for y in cols
            ],
        }
    if not query.cell:
        return value, (), ()

    x, y = query.cell
    if x not in grid.row_totals or y not in grid.column_totals:
        raise InvalidInputError("The selected categories are outside this frozen table.")
    numerator = grid.indices(row=x, column=y)
    row_indices, column_indices = grid.indices(row=x), grid.indices(column=y)
    denominator = {
        "row_proportion": row_indices,
        "column_proportion": column_indices,
        "joint_proportion": grid.indices(),
    }.get(query.metric, ())
    value["selected_cell"] = {
        **grid.cell(x, y),
        "row_label": label(row, x),
        "column_label": label(column, y),
        "members": len(numerator),
        "row_members": len(row_indices),
        "column_members": len(column_indices),
        "row_total": grid.row_totals[x],
        "column_total": grid.column_totals[y],
        "total": grid.total,
        "qualifications": dict(
            Counter(
                members[i]["qualification"] for i in numerator if members[i].get("qualification")
            )
        ),
    }
    return value, numerator, denominator
