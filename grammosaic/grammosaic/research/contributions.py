"""Trace a plotted proportion or two-group difference to its actual language rows."""

import math
from decimal import Decimal
from typing import Literal

from pydantic import Field

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.chart_reading import same_rate

GROUP_INSTRUCTION = (
    "Exact group codes and labels. For separate proportions, chart.group must carry these "
    "codes on the plotted rows. For a difference use one row per scenario and set focal."
)


class LanguageContributions(Model):
    """One row per language within a group, keyed to the exact plotted scenario."""

    run_id: str | None = None
    artifact_name: str = Field(pattern=r"(?i:\.csv)$")
    scenario: str = Field(description="Member column matching chart.x values exactly.")
    key: str = Field(description="Stable language key, shared across groups and scenarios.")
    label: str
    group: str
    groups: dict[str, str] = Field(
        min_length=1,
        max_length=2,
        description=GROUP_INSTRUCTION,
    )
    focal: str | None = Field(
        default=None, description="Exact group code to put first in the subtraction."
    )
    category: str
    target: str = Field(description="The original category value whose proportion is plotted.")
    category_labels: dict[str, str] = Field(default_factory=dict)
    scale: Literal["fraction", "percent"]
    weight: str | None = Field(
        default=None, description="Nonnegative member weight column. Omit for equal weight."
    )
    stratum: str | None = None
    partners: str | None = Field(
        default=None, description="Column naming the linked records or societies."
    )
    glottocode_column: str | None = None
    language_key_column: str | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None,
        description="Explicit namespaced object key. The within-group key need not be one.",
    )


class GroupShare(Model):
    group: str
    row_indices: list[int]
    positive: int
    weight_sum: float
    positive_weight: float
    rate: float


class ContributionReading(Model):
    plot_row: int
    distinct: int
    groups: list[GroupShare]


def resolve_contributions(spec, chart, columns, rows, table):
    """Accept only exact joins. Do not invent allocations for aggregate-only scenarios."""
    group_order = list(spec.groups)
    grouped_rates = len(group_order) == 2 and spec.focal is None
    if grouped_rates and not chart.group:
        raise InvalidInputError(
            "For a difference, set focal to the first group in the subtraction. "
            "For separate proportions, set chart.group to the column of original group codes."
        )
    difference = len(group_order) == 2 and spec.focal is not None
    unit = spec.scale
    if difference:
        unit = "percentage_points" if spec.scale == "percent" else "difference"
    if chart.measure and chart.measure.unit != unit:
        raise InvalidInputError(f"Use the declared contribution scale and direction: {unit}.")
    if spec.focal is not None and spec.focal not in spec.groups:
        raise InvalidInputError("Identify the focal group by its original group code.")
    if spec.focal is not None:
        group_order.sort(key=lambda code: code != spec.focal)
    required = (
        spec.scenario,
        spec.key,
        spec.label,
        spec.group,
        spec.category,
        spec.stratum,
        spec.partners,
        spec.glottocode_column,
        spec.language_key_column,
        spec.weight,
    )
    if missing := [
        field for field in required if field is not None and table.columns.count(field) != 1
    ]:
        raise InvalidInputError(f"Identify distinct saved member columns for {missing}.")
    x, y = columns.index(chart.x), columns.index(chart.y)
    group_column = columns.index(chart.group) if grouped_rates else None
    scenarios = {}
    for i, row in enumerate(rows):
        side = row[group_column] if grouped_rates else None
        if grouped_rates and (not side.strip() or side not in spec.groups):
            raise InvalidInputError(f"Unknown plotted group code at row_indices [{i}].")
        key = (row[x], side)
        if key in scenarios or not row[x].strip():
            raise InvalidInputError(
                "Use one plotted row per scenario and group for separate proportions, "
                "or one row per scenario for a difference."
            )
        scenarios[key] = i
    grouped = {}
    target_rows = set()
    for index, row in zip(table.row_indices, table.rows, strict=True):
        if len(row) != len(table.columns):
            raise InvalidInputError(f"Incomplete member record at row_indices [{index}].")
        item = dict(zip(table.columns, row, strict=True))
        scenario, side = item[spec.scenario], item[spec.group]
        scenario_key = (scenario, side if grouped_rates else None)
        if scenario_key not in scenarios or side not in spec.groups:
            continue
        members = grouped.setdefault(scenario_key, {}).setdefault(side, {})
        key = item[spec.key]
        if not key.strip() or key in members or not item[spec.category].strip():
            raise InvalidInputError(
                f"Require a category and one record per language within each group and scenario. "
                f"Check member row_indices [{index}]."
            )
        try:
            weight = 1.0 if spec.weight is None else float(item[spec.weight])
            if not math.isfinite(weight) or weight < 0:
                raise ValueError
        except ValueError as error:
            raise InvalidInputError(f"Check the weight at member row_indices [{index}].") from error
        matches = item[spec.category] == spec.target
        if matches:
            target_rows.add(index)
        members[key] = (index, weight, matches)

    results = []
    for scenario_key, position in scenarios.items():
        scenario, side = scenario_key
        if not grouped_rates and scenario_key not in grouped:
            continue
        groups = []
        keys = set()
        for code in ([side] if grouped_rates else group_order):
            members = grouped.get(scenario_key, {}).get(code, {})
            keys.update(members)
            positives = [w for _, w, hit in members.values() if hit]
            try:
                total = math.fsum(w for _, w, _ in members.values())
                numerator = math.fsum(positives)
            except OverflowError as error:
                raise InvalidInputError("Rescale the member weights to a finite sum.") from error
            if not total:
                raise InvalidInputError(f"No positive weight in {scenario!r}, group {code!r}.")
            groups.append(
                GroupShare(
                    group=code,
                    row_indices=[i for i, _, _ in members.values()],
                    positive=len(positives),
                    weight_sum=total,
                    positive_weight=numerator,
                    rate=numerator / total,
                )
            )
        plotted = groups[0].rate - (groups[1].rate if len(groups) == 2 else 0)
        if spec.scale == "percent":
            plotted *= 100
        value = Decimal(rows[position][y])
        if difference:
            agrees = math.isclose(plotted, float(value), abs_tol=1e-9, rel_tol=1e-9)
        else:
            agrees = same_rate(
                value, 100 if spec.scale == "percent" else 1,
                Decimal(str(groups[0].positive_weight)), Decimal(str(groups[0].weight_sum)),
            )
        if not agrees:
            raise InvalidInputError(
                f"Member records yield {plotted!r} at plot row_indices [{position}]. Check the "
                "scope, scale, weights and direction against the unrounded plotted value."
            )
        results.append(ContributionReading(plot_row=position, distinct=len(keys), groups=groups))
    if not results:
        raise InvalidInputError("No exact scenario and group matched the member table.")
    return results, target_rows
