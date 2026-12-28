"""Scientific display units and partitions supported by the original rows of one figure."""

import re
from collections import defaultdict
from decimal import Decimal, DecimalException
from typing import Literal

from pydantic import Field, model_validator

from grammosaic.platform.contracts import Model
from grammosaic.research.chart_records import member_dimensions
from grammosaic.research.key_comparisons import ResolvedComparisonGroup


class PosteriorSeries(Model):
    """All rows of one saved CSV column make up the draws for one plotted interval."""

    row_index: int = Field(ge=0, description="Zero-based row of the plotted aggregate CSV.")
    run_id: str | None = Field(None, description="Defaults to the run that owns this figure.")
    artifact_name: str = Field(min_length=1)
    value_column: str = Field(min_length=1, description="Stored draw in the plotted unit.")
    draw_column: str | None = None
    focal_column: str | None = None
    reference_column: str | None = None

    @model_validator(mode="after")
    def check_pair(self):
        if bool(self.focal_column) != bool(self.reference_column):
            raise ValueError("Supply both within-draw predictions or neither.")
        return self


class ChartMeasure(Model):
    """Meaning of the stored numbers, independent of column names and edited titles."""

    unit: Literal[
        "fraction", "percent", "percentage_points", "count", "difference", "ratio", "value"
    ]
    decimals: int | None = Field(
        default=None, ge=0, le=12,
        description="Display decimal places in the stored unit. Use 3 for 0.934, 1 for 93.4%.",
    )
    focal: str | None = None
    reference: str | None = Field(
        default=None, description="The side subtracted from focal, or its divisor for a ratio."
    )
    interval: (
        Literal["credible", "confidence", "prediction", "resampling", "standard_error", "range"]
        | None
    ) = None
    level: float | None = Field(default=None, gt=0, le=1, description="Probability as a fraction.")
    scope: str | None = Field(
        default=None, description="Population over which this quantity was summarized."
    )
    weighting: str | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="Contribution rule of the displayed estimate, distinct from its unit.",
    )
    estimate: str | None = Field(
        default=None,
        description="Point statistic, e.g. posterior median of within-draw differences.",
    )
    fit_count_column: str | None = Field(
        default=None, description="Source column with the number of units in the fitted model."
    )
    average_count_column: str | None = Field(
        default=None,
        description="Source column with the number of units over which predictions were averaged.",
    )
    count_unit: str | None = Field(
        default=None, description="Unit of the fitted and averaging counts."
    )
    posterior_draws: list[PosteriorSeries] | None = Field(default=None, exclude_if=lambda v: not v)

    @model_validator(mode="after")
    def comparison(self):
        if bool(self.focal) != bool(self.reference):
            raise ValueError("Describe both sides of the comparison or omit both.")
        if self.level is not None and self.interval in (None, "range", "standard_error"):
            raise ValueError("Specify the type of interval for a level.")
        return self


def value_axis(chart):
    label = chart.y_label or chart.y
    sides = ()
    divisor = False
    suffix = None
    if (allocation := chart.contributions) is not None:
        if len(allocation.groups) == 2 and allocation.focal:
            other = next(g for g in allocation.groups if g != allocation.focal)
            sides = allocation.groups[allocation.focal], allocation.groups[other]
        if allocation.scale == "percent":
            suffix = "百分点" if sides else "%"
    elif (measure := chart.measure) is not None:
        suffix = {"percentage_points": "百分点", "percent": "%"}.get(measure.unit)
        divisor = measure.unit == "ratio"
        if measure.focal and measure.reference:
            sides = measure.focal, measure.reference
    if suffix:
        name = label.replace("％", "%").strip()
        if name != suffix and not re.search(
            rf"[（(](?:[^()（）]*[,，、])?\s*{suffix}\s*[)）]$", name
        ):
            label += f"（{suffix}）"
    if sides and not all(side in label for side in sides):
        label = (" ÷ " if divisor else " − ").join(sides) + "　" + label
    return label


class IntervalRow(Model):
    estimate: str
    endpoints: str
    population: str


class IntervalGuide(Model):
    statistic: str
    interval: str
    equality: Literal[0, 1] | None
    rows: list[IntervalRow]


def interval_guide(chart, columns, rows):
    """Project declared scales, never infer a comparison or interval from its title."""
    measure = chart.measure
    if chart.kind != "point_interval" or not measure:
        return None

    def present(cell):
        if measure.decimals is None:
            return cell
        original = Decimal(cell)
        rounded = f"{original:.{measure.decimals}f}"
        # Do not turn a small but non-zero contrast into an apparent exact tie.
        if original != Decimal(rounded) and Decimal(rounded) in limits:
            return cell
        return rounded

    equality = None
    if measure.unit == "ratio":
        equality = 1
    elif measure.unit in ("difference", "percentage_points"):
        equality = 0
    limits = (
        {0, 1}
        if measure.unit in {"ratio", "fraction"}
        else {0, 100}
        if measure.unit == "percent"
        else {0}
    )
    label = {
        "confidence": "置信区间",
        "credible": "可信区间",
        "prediction": "预测区间",
        "resampling": "重抽样区间",
        "range": "方案范围",
        "standard_error": "正负一个标准误",
        None: "原表区间",
    }[measure.interval]
    if measure.level is not None:
        label = f"{measure.level * 100:g}% " + label
    fields = dict(zip(columns, range(len(columns)), strict=True))
    readings = []
    for row in rows:
        population = []
        for verb, column in (
            ("拟合", measure.fit_count_column),
            ("取平均", measure.average_count_column),
        ):
            if column:
                n = row[fields[column]].strip()
                number = n + (" " + measure.count_unit if measure.count_unit else "")
                if not n:
                    population.append(verb + "范围未提供")
                elif verb == "拟合":
                    population.append("用 " + number + "拟合")
                else:
                    population.append("在 " + number + "上取平均")
        low, high = (present(row[fields[k]]) for k in (chart.lower, chart.upper))
        readings.append(
            IntervalRow(
                estimate=present(row[fields[chart.y]]),
                endpoints=f"{low} 至 {high}",
                population="，".join(population),
            )
        )
    return IntervalGuide(
        statistic=measure.estimate or "估计值",
        interval=label,
        equality=equality,
        rows=readings,
    )


class GroupCount(Model):
    count: int
    total: int


class GroupRates(Model):
    unit: str | None
    scale: Literal[1, 100]
    cells: list[GroupCount]
    partition: bool


def _comparison_counts(chart, comparisons):
    """Read only unweighted counts bound to the plotted table and denominator column."""
    source = (chart.source.run_id, chart.source.artifact_name)
    denominator = chart.denominator_columns[0]
    counts = {}
    for comparison in comparisons:
        if comparison.weighting:
            continue
        for group in (comparison.reference, comparison.focal):
            if not isinstance(group, ResolvedComparisonGroup):
                continue
            if not all(
                isinstance(term, list) and len(term) == 1
                for term in (group.numerator, group.denominator)
            ):
                continue
            num, den = group.numerator[0], group.denominator[0]
            index = den.row_index
            if den.identity() != (*source, index, denominator) or num.identity()[:3] != (
                *source,
                index,
            ):
                continue
            if chart.numerator_columns and chart.numerator_columns != [num.column]:
                continue
            pair = GroupCount(count=group.numerator_count, total=group.denominator_count)
            if index in counts and counts[index] != pair:
                return {}
            counts[index] = pair
    return counts


def same_rate(stored, scale, numerator, denominator):
    """Check both the rate and its complement, without a floor near either endpoint."""
    if not stored.is_finite() or not 0 <= stored <= scale:
        return False
    if stored == 0 or numerator == 0:
        return stored == numerator == 0
    if stored == scale or numerator == denominator:
        return stored == scale and numerator == denominator
    # The plotted CSV can round at floating-point precision. A tiny absolute
    # difference must still be small compared to the rarer outcome.
    error = abs(stored * denominator - scale * numerator)
    return error <= Decimal("1e-10") * scale * min(numerator, denominator - numerator)


def _declared_counts_match(chart, columns, rows, counts):
    """Check explicit columns against independently linked counts, without pairing lists."""
    for declared, attribute in (
        (chart.numerator_columns, "count"), (chart.denominator_columns, "total")
    ):
        if not declared:
            continue
        if len(declared) != 1:
            return False
        try:
            column = columns.index(declared[0])
            if any(
                Decimal(rows[index][column]) != getattr(cell, attribute)
                for index, cell in counts.items()
            ):
                return False
        except (DecimalException, ValueError):
            return False
    return True


def _checked_rates(chart, columns, rows, counts, *, unit=None, partition=False):
    """Keep a single scale and the plotted row order, regardless of the count source."""
    if not rows or set(counts) != set(range(len(rows))):
        return None
    if chart.measure and chart.measure.weighting:
        # Member counts cannot verify a weighted rate, even when the numbers happen to agree.
        return None
    scales = {1, 100}
    if chart.measure:
        scales &= {"percent": {100}, "fraction": {1}}.get(chart.measure.unit, set())
    if spec := chart.contributions:
        scales &= {100 if spec.scale == "percent" else 1}
    cells = [counts[i] for i in range(len(rows))]
    y = columns.index(chart.y)
    if not _declared_counts_match(chart, columns, rows, counts):
        return None
    for values, cell in zip(rows, cells, strict=True):
        try:
            stored = Decimal(values[y])
            scales = {
                scale for scale in scales if same_rate(stored, scale, cell.count, cell.total)
            }
        except (DecimalException, ValueError):
            return None
        if not scales:
            return None
    if len(scales) != 1:
        return None
    return GroupRates(unit=unit, scale=scales.pop(), cells=cells, partition=partition)


def group_rates(
    chart, columns, rows, selections, *, comparisons=(), contributions=(), empty_members=None,
):
    """Show verified fractions even when bars have different denominators.

    A stack additionally requires the same original denominator within each
    category, with every member assigned to exactly one bar.
    """
    if chart.kind != "bar" or len(chart.denominator_columns) > 1:
        return None
    if spec := chart.contributions:
        if spec.weight or any(len(item.groups) != 1 for item in contributions):
            return None
        counts = {
            item.plot_row: GroupCount(count=group.positive, total=len(group.row_indices))
            for item in contributions
            for group in item.groups
        }
        return _checked_rates(chart, columns, rows, counts, unit="语言")
    if not any(
        src.member_role in {"numerator", "denominator"} for m in selections for src in m.sources
    ):
        if not (chart.measure and chart.denominator_columns and comparisons):
            return None
        return _checked_rates(chart, columns, rows, _comparison_counts(chart, comparisons))
    members = _member_counts(
        chart, columns, rows, selections, empty_members, allow_partition_zero=True
    )
    if members is None:
        return None
    counts, unit, partition = members
    return _checked_rates(chart, columns, rows, counts, unit=unit, partition=partition)


def _member_counts(chart, columns, rows, selections, empty_members, *, allow_partition_zero=False):
    """Verify which original rows belong to each mark independently of its numeric scale."""
    x = columns.index(chart.x)
    group = columns.index(chart.group) if chart.group else None
    groups = {r[group] for r in rows} if group is not None else set()
    if any(not g.strip() for g in groups) or any(not row[x].strip() for row in rows):
        return None
    by_row = {}
    verified_zeros = set()
    identity = None
    for mark in selections:
        plot, positive, denominator = [], set(), set()
        for src in mark.sources:
            if src.table_key() == (chart.source.run_id, chart.source.artifact_name):
                plot.extend(src.row_indices)
            if src.member_role not in {"numerator", "denominator"}:
                continue
            source = (src.table_key(), *member_dimensions(src))
            if identity is not None and identity != source:
                return None
            identity = source
            (denominator if src.member_role == "denominator" else positive).update(src.row_indices)
        if len(plot) != 1 or plot[0] in by_row or not denominator or not positive <= denominator:
            return None
        by_row[plot[0]] = (positive, denominator)
        if not positive and any(
            link.member_role == "numerator" and (
                link.table_key(), *member_dimensions(link),
            ) == identity
            for link in (empty_members or {}).get(mark.id, ())
        ):
            verified_zeros.add(plot[0])
    if identity is None or set(by_row) != set(range(len(rows))):
        return None
    strata = defaultdict(list)
    for index, row in enumerate(rows):
        strata[row[x]].append(index)
    partition = len(groups) >= 2 and chart.show_legend
    for indices in strata.values():
        if partition and (
            len(indices) != len(groups) or {rows[i][group] for i in indices} != groups
        ):
            partition = False
        population = by_row[indices[0]][1]
        seen = set()
        for i in indices:
            positive, denominator = by_row[i]
            if seen.intersection(positive) or denominator != population:
                partition = False
            seen.update(positive)
        if seen != population:
            partition = False
    # Inferring an empty class from the other classes also requires checking
    # every plotted rate. Row links alone can establish only explicit empties.
    if not (allow_partition_zero and partition) and any(
        not positive and i not in verified_zeros for i, (positive, _) in by_row.items()
    ):
        return None
    counts = {
        index: GroupCount(count=len(positive), total=len(denominator))
        for index, (positive, denominator) in by_row.items()
    }
    return counts, identity[1], partition


def linked_group_sizes(view):
    """Counts of linked rows, never a reconstruction of a rounded or weighted estimate."""
    chart = view.chart
    if (
        chart.kind != "bar" or chart.contributions or len(chart.denominator_columns) != 1
        or not chart.measure or chart.measure.unit not in {"percent", "fraction"}
        or view.row_indices != list(range(len(view.rows)))
    ):
        return None
    members = _member_counts(chart, view.columns, view.rows, view.selections, view.empty_members)
    if members is None:
        return None
    counts, _, _ = members
    return counts if _declared_counts_match(chart, view.columns, view.rows, counts) else None


def plotted_support(view, index):
    """Carry a validated rate to the mark. Never attach other groups from the same chart."""
    chart = view.chart
    if spec := chart.contributions:
        prior = next((c for c in view.contribution_readings if c.plot_row == index), None)
        if prior is None:
            return {}
        delta = len(prior.groups) == 2
        if not delta and not spec.weight:
            share = prior.groups[0]
            counts = {index: GroupCount(count=share.positive, total=len(share.row_indices))}
            if not _declared_counts_match(chart, view.columns, view.rows, counts):
                return {}
        support = {
            "row_index": index,
            "count_unit": "语言",
            "weighting": spec.weight or "equal_language",
            "outcome": spec.target,
            "unit": (
                ("percentage_points" if spec.scale == "percent" else "difference")
                if delta
                else spec.scale
            ),
        }
        for side, group in zip(("focal", "reference"), prior.groups, strict=False):
            prefix = side + "_" if delta else ""
            if delta:
                support[side] = spec.groups[group.group]
            if spec.weight:
                support[prefix + "numerator_weight"] = str(group.positive_weight)
                support[prefix + "denominator_weight"] = str(group.weight_sum)
            else:
                support[prefix + "numerator"] = group.positive
                support[prefix + "denominator"] = len(group.row_indices)
        return support
    if rates := view.group_rates:
        cell = rates.cells[index]
        return {
            "row_index": index,
            "numerator": cell.count,
            "denominator": cell.total,
            "unit": "percent" if rates.scale == 100 else "fraction",
            **({"count_unit": rates.unit} if rates.unit else {}),
        }
    measure = chart.measure
    if (
        not measure
        or measure.unit not in {"fraction", "percent"}
        or len(chart.denominator_columns) != 1
    ):
        return {}
    # A displayed percentage and a member count do not identify a weight sum.
    # Require both original weight cells on this row, the exact denominator
    # column and agreement on the declared scale. Ambiguous bindings stay separate.
    source = (chart.source.run_id, chart.source.artifact_name, index)
    stored = Decimal(view.rows[index][view.columns.index(chart.y)])
    scale = 100 if measure.unit == "percent" else 1
    if not stored.is_finite() or not 0 <= stored <= scale:
        return {}
    matches = []
    for comparison in view.resolved_key_comparisons:
        if not comparison.weighting or (
            measure.weighting and measure.weighting != comparison.weighting
        ):
            continue
        for group in (comparison.focal, comparison.reference):
            if not group or len(group.numerator) != 1 or len(group.denominator) != 1:
                continue
            num, den = group.numerator[0], group.denominator[0]
            if num.identity()[:3] != source or den.identity() != (
                *source,
                chart.denominator_columns[0],
            ):
                continue
            if chart.numerator_columns and chart.numerator_columns != [num.column]:
                continue
            numerator, denominator = group.numerator_weight, group.denominator_weight
            exact = same_rate(stored, scale, numerator, denominator)
            if not exact:
                # A rounded display may be associated with a checked comparison
                # only at the precision actually stored, never a UI precision.
                quantum = stored.as_tuple().exponent
                if quantum >= 0 or abs(numerator * scale - stored * denominator) > (
                    Decimal(5).scaleb(quantum - 1) * denominator
                ):
                    continue
            matches.append(
                {
                    "rounded": not exact,
                    "row_index": index,
                    "weighting": comparison.weighting,
                    "unit": measure.unit,
                    "numerator_weight": str(group.numerator_weight),
                    "denominator_weight": str(group.denominator_weight),
                    "fields": {"numerator_weight": num.column, "denominator_weight": den.column},
                    "scope": comparison.scope,
                    "outcome": comparison.outcome,
                }
            )
    return matches[0] if matches and all(m == matches[0] for m in matches) else {}
