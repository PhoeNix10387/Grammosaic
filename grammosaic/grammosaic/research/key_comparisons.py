"""Opt-in proportions and contrasts backed by exact saved CSV records."""

import re
from decimal import ROUND_HALF_UP, Decimal, DecimalException, localcontext
from typing import Annotated, Literal

from pydantic import Field, StrictInt, StringConstraints, model_validator

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.comparison_members import check_total, read_members, sum_weights

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ComparisonCell(Model):
    run_id: str = Field(min_length=1)
    artifact_name: str = Field(min_length=1, pattern=r"(?i:\.csv)$")
    row_index: StrictInt = Field(ge=0, description="Zero-based data row, excluding the header.")
    column: str = Field(min_length=1, description="Exact saved CSV header.")

    def identity(self):
        return self.run_id, self.artifact_name, self.row_index, self.column

    def location(self):
        return f"{self.run_id}/{self.artifact_name}, row {self.row_index}, column {self.column!r}"


class ComparisonCondition(Model):
    column: str = Field(min_length=1, description="Exact saved CSV header.")
    value: str = Field(description="Exact saved CSV value.")


class _RowFilters(Model):
    where: list[ComparisonCondition] = Field(
        default_factory=list,
        description=(
            "Select rows matching every exact equality before applying either group filter."
        ),
    )

    @model_validator(mode="after")
    def distinct_columns(self):
        if len({condition.column for condition in self.where}) != len(self.where):
            raise ValueError("Row filters must use distinct columns")
        return self


class ComparisonRowCount(_RowFilters):
    run_id: str = Field(min_length=1)
    artifact_name: str = Field(min_length=1, pattern=r"(?i:\.csv)$")


ComparisonCount = Annotated[list[ComparisonCell], Field(min_length=1)] | ComparisonRowCount


class ComparisonGroup(Model):
    label: Label = Field(description="Name the group or population covered by this denominator.")
    numerator: ComparisonCount = Field(
        description="Saved cells to sum, or matching rows to count for an unweighted rate."
    )
    denominator: ComparisonCount = Field(
        description="Saved cells to sum, or matching rows to count for an unweighted rate."
    )

    @model_validator(mode="after")
    def distinct_cells(self):
        for cells in (self.numerator, self.denominator):
            if isinstance(cells, list) and len({cell.identity() for cell in cells}) != len(cells):
                raise ValueError("The same cell cannot be added twice to a sum")
        return self


class ComparisonMemberSource(_RowFilters):
    """One row per eligible unit. For two groups, unrelated rows stay outside the contrast."""

    run_id: Label
    artifact_name: str = Field(pattern=r"(?i:.+\.csv)$")
    target: Label = Field(
        description=(
            "Stable estimand definition: population, measurement versions, coding and reference "
            "direction. Retain only while those are unchanged, independent of the chart title."
        )
    )
    unit: Label = Field(
        description="Observation unit and identifier namespace, across both editions."
    )
    keys: list[Label] = Field(
        min_length=1,
        description=(
            "Original columns jointly identifying one stable unit. Include both IDs for pair units."
        ),
    )
    event: ComparisonCondition = Field(description="Exact code counted in the numerator.")
    focal: ComparisonCondition | None = Field(
        default=None, description="Filter defining the focal subset."
    )
    reference: ComparisonCondition | None = Field(
        default=None,
        description=(
            "Other disjoint subset. Rows matching neither group are out of scope. Omit for an "
            "overall baseline."
        ),
    )
    weight_column: Label | None = Field(default=None, description="Original contribution per unit.")
    assignment_column: Label | None = Field(
        default=None, description="Optional assignment for a stable unit, independent of identity."
    )

    def definition(self):
        return (
            self.target,
            self.unit,
            tuple(self.keys),
            tuple(sorted((term.column, term.value) for term in self.where)),
            self.assignment_column,
            *(
                (term.column, term.value) if term else None
                for term in (self.event, self.focal, self.reference)
            ),
        )


class KeyComparison(Model):
    member_source: ComparisonMemberSource | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "Calculate from these eligible units when supplied. Saved summary cells are "
            "checked against the original counts or weights and retained for inspection."
        ),
    )
    kind: Literal["proportion", "baseline_shift", "group_contrast"] = Field(
        description="A single proportion, a focal group versus the overall baseline, "
        "or a focal group versus another explicitly named reference group."
    )
    outcome: Label = Field(description="Outcome counted in the numerator.")
    scope: Label = Field(
        description="Sample definition shared by the rates, including important restrictions."
    )
    weighting: Label | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="For a weighted rate, describe the weighting unit and allocation rule and "
        "bind numerator and denominator to exact CSV weight-sum cells. Null uses integer counts.",
    )
    reference: ComparisonGroup | None = None
    focal: ComparisonGroup

    @model_validator(mode="after")
    def comparison_requires_reference(self):
        if (self.kind == "proportion") != (self.reference is None):
            raise ValueError(
                "Baseline shifts and group contrasts require a reference. "
                "Proportions use only focal."
            )
        if self.reference is not None and self.reference.label == self.focal.label:
            raise ValueError("Reference and focal groups must have distinct labels")
        if self.weighting is not None:
            for group in (self.focal, self.reference):
                if group and any(
                    isinstance(s, ComparisonRowCount) for s in (group.numerator, group.denominator)
                ):
                    raise ValueError("Weighted comparisons require cells for both weight sums")
        return self


def percent_text(rate: float, *, signed=False) -> str:
    """Round only the reading. Keep a nonzero change or non-unanimous share visible."""
    points = Decimal(str(rate)) * 100
    rounded = points.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if points and not rounded:
        return f"{points.normalize():+.3g}" if signed else f"{points.normalize():.3g}"
    if abs(rounded) == 100 and abs(points) < 100:
        return "<-99.9" if points < 0 else ">99.9"
    return f"{rounded:+.1f}" if signed else f"{rounded:.1f}"


def weight_text(value: Decimal) -> str:
    """Round only the label. Rates and the cited cells retain the original precision."""
    compact = format(value, ".6g")
    if value == Decimal(compact):
        return compact
    mantissa, mark, exponent = compact.partition("e")
    if "." in mantissa:
        mantissa = mantissa.rstrip("0").rstrip(".")
    return "≈" + mantissa + mark + exponent


class ResolvedComparisonGroup(ComparisonGroup):
    numerator_count: int
    denominator_count: int
    rate: float

    def rate_text(self):
        counts = f"{self.numerator_count}/{self.denominator_count}"
        return f"{self.label} {counts} ({percent_text(self.rate)}%)"


class ResolvedWeightCell(ComparisonCell):
    value: str = Field(description="Original CSV text, including any display rounding.")


class ResolvedWeightedComparisonGroup(ComparisonGroup):
    numerator: list[ResolvedWeightCell]
    denominator: list[ResolvedWeightCell]
    numerator_weight: Decimal = Field(ge=0)
    denominator_weight: Decimal = Field(gt=0)
    rate: float

    def rate_text(self):
        sums = f"{weight_text(self.numerator_weight)}/{weight_text(self.denominator_weight)}"
        return f"{self.label}的加权比例为 {percent_text(self.rate)}%（权重和 {sums}）"


def _rate_difference(focal, reference) -> float:
    # Subtract before division, so close rates do not cancel as binary floats.
    def terms(group):
        if isinstance(group, ResolvedWeightedComparisonGroup):
            return group.numerator_weight, group.denominator_weight
        return Decimal(group.numerator_count), Decimal(group.denominator_count)

    a, b = terms(focal)
    c, d = terms(reference)
    with localcontext() as context:
        context.prec = max(context.prec, sum(len(x.as_tuple().digits) for x in (a, b, c, d)) + 1)
        return float((a * d - c * b) / (b * d))


class ResolvedKeyComparison(KeyComparison):
    reference: ResolvedComparisonGroup | ResolvedWeightedComparisonGroup | None = None
    focal: ResolvedComparisonGroup | ResolvedWeightedComparisonGroup
    difference: float | None = Field(default=None, description="Focal rate minus reference rate.")
    caption: str


class ComparisonRef(Model):
    record_id: str = Field(min_length=1, description="Exact saved finding record ID.")
    comparison_index: StrictInt = Field(
        ge=0, description="Zero-based index in that finding's key_comparisons."
    )


def select_key_comparison(reference, record):
    if reference.comparison_index >= len(record.key_comparisons):
        raise InvalidInputError(
            f"Finding {reference.record_id!r} has no comparison "
            f"at index {reference.comparison_index}"
        )
    return record.key_comparisons[reference.comparison_index]


def comparison_tables(comparisons):
    """Group the actual numerator, denominator and membership sources by table."""
    requests = {}
    for comparison in comparisons:
        if source := comparison.member_source:
            requests[(source.run_id, source.artifact_name)] = None
        for group in (comparison.focal, comparison.reference):
            if group is not None:
                for count_source in (group.numerator, group.denominator):
                    if isinstance(count_source, ComparisonRowCount):
                        requests[(count_source.run_id, count_source.artifact_name)] = None
                        continue
                    for cell in count_source:
                        indices = requests.setdefault((cell.run_id, cell.artifact_name), set())
                        if indices is not None:
                            indices.add(cell.row_index)
    return requests


def resolve_key_comparisons(comparisons, read_table):
    """Read each table once. A None row selection requests all original records."""
    comparisons = list(comparisons)
    requests = comparison_tables(comparisons)
    tables = {}
    for (run_id, name), indices in requests.items():
        selection = read_table(run_id, name, sorted(indices) if indices is not None else None)
        if len(set(selection.columns)) != len(selection.columns):
            raise InvalidInputError(f"Comparison CSV {name!r} must have distinct headers")
        tables[(run_id, name)] = (
            {column: index for index, column in enumerate(selection.columns)},
            dict(zip(selection.row_indices, selection.rows, strict=True)),
        )

    def cell_text(cell):
        columns, rows = tables[(cell.run_id, cell.artifact_name)]
        row = rows.get(cell.row_index, [])
        if len(row) != len(columns) or cell.column not in columns:
            raise InvalidInputError(f"Missing or malformed comparison cell at {cell.location()}")
        return row[columns[cell.column]]

    def cell_value(cell, *, weighted):
        raw = cell_text(cell).strip()
        try:
            # CSV writers often store counts as 24.0 in columns shared with weights.
            # Strip only an exact zero fraction. Never round via a binary float.
            value = Decimal(raw) if weighted else int(re.sub(r"(?<=\d)\.0+\Z", "", raw))
            if weighted and not value.is_finite():
                raise ValueError
            if value < 0:
                raise ValueError
        except (ValueError, DecimalException) as error:
            quantity = "finite nonnegative weight" if weighted else "nonnegative integer count"
            raise InvalidInputError(f"Expected a {quantity} at {cell.location()}") from error
        return value

    def matching_rows(query):
        run_id, name = query.run_id, query.artifact_name
        columns, rows = tables[(run_id, name)]
        missing = [condition.column for condition in query.where if condition.column not in columns]
        if missing or not columns or any(len(row) != len(columns) for row in rows.values()):
            raise InvalidInputError(
                f"Cannot count rows in {run_id}/{name}. Missing columns: {missing!r}. "
                "Row counts require distinct headers and rectangular CSV records."
            )
        equalities = [(columns[condition.column], condition.value) for condition in query.where]
        return {
            index
            for index, row in rows.items()
            if all(row[column] == value for column, value in equalities)
        }

    def total(source, weighted):
        if isinstance(source, ComparisonRowCount):
            return len(matching_rows(source))
        values = [cell_value(cell, weighted=weighted) for cell in source]
        return sum_weights(values) if weighted else sum(values)

    def resolve(comparison, side, totals):
        group = getattr(comparison, side)
        weighted = comparison.weighting is not None
        numerator_source, denominator_source = group.numerator, group.denominator
        if (
            isinstance(numerator_source, ComparisonRowCount)
            and isinstance(denominator_source, ComparisonRowCount)
            and (numerator_source.run_id, numerator_source.artifact_name)
            == (denominator_source.run_id, denominator_source.artifact_name)
        ):
            numerator_rows = matching_rows(numerator_source)
            denominator_rows = matching_rows(denominator_source)
            if not numerator_rows <= denominator_rows:
                raise InvalidInputError(
                    f"Numerator rows fall outside the denominator for {group.label!r}"
                )
            numerator, denominator = len(numerator_rows), len(denominator_rows)
        else:
            numerator, denominator = (
                total(numerator_source, weighted),
                total(denominator_source, weighted),
            )
        if source := comparison.member_source:
            operands = totals[side]
            for role, stated in (("numerator", numerator), ("denominator", denominator)):
                check_total(
                    source,
                    side,
                    role,
                    operands[role],
                    stated,
                    single_cell=weighted and len(getattr(group, role)) == 1,
                )
            numerator, denominator = operands["numerator"], operands["denominator"]
        if not 0 <= numerator <= denominator or denominator == 0:
            raise InvalidInputError(
                f"Comparison group {group.label!r} requires "
                "0 ≤ numerator ≤ denominator and denominator > 0"
            )
        if weighted:
            return ResolvedWeightedComparisonGroup(
                label=group.label,
                numerator=[
                    ResolvedWeightCell(**c.model_dump(), value=cell_text(c))
                    for c in numerator_source
                ],
                denominator=[
                    ResolvedWeightCell(**c.model_dump(), value=cell_text(c))
                    for c in denominator_source
                ],
                numerator_weight=numerator,
                denominator_weight=denominator,
                rate=float(numerator / denominator),
            )
        return ResolvedComparisonGroup(
            **group.model_dump(),
            numerator_count=numerator,
            denominator_count=denominator,
            rate=numerator / denominator,
        )

    resolved = []
    for comparison in comparisons:
        weighted = comparison.weighting is not None
        totals = {}
        if source := comparison.member_source:
            _, totals = read_members(
                source,
                comparison.kind,
                *tables[(source.run_id, source.artifact_name)],
                weighted=weighted,
            )
        focal = resolve(comparison, "focal", totals)
        reference = (
            resolve(comparison, "reference", totals) if comparison.reference is not None else None
        )
        difference = None
        scope = comparison.scope.rstrip()
        outcome = comparison.outcome.rstrip().rstrip("。，；：")
        if not scope.endswith(("。", "！", "？", "，", "；", "：")):
            scope += "。" if weighted else "，"
        if weighted:
            rule = comparison.weighting.rstrip().rstrip("。，；：")
            caption = f"{scope}加权规则为“{rule}”。{outcome}：{focal.rate_text()}"
        else:
            caption = f"{scope}{outcome}。{focal.rate_text()}"
        if reference is not None:
            difference = _rate_difference(focal, reference)
            change = percent_text(difference, signed=True)
            if weighted:
                caption += f"，{reference.rate_text()}，前者减后者为 {change} 个百分点。"
            else:
                op = "" if change.startswith(("<", ">")) else "= "
                caption += f" − {reference.rate_text()} {op}{change} 个百分点"
        resolved.append(
            ResolvedKeyComparison(
                member_source=comparison.member_source,
                kind=comparison.kind,
                outcome=comparison.outcome,
                scope=comparison.scope,
                weighting=comparison.weighting,
                reference=reference,
                focal=focal,
                difference=difference,
                caption=caption,
            )
        )
    return resolved


def read_key_comparisons(service, owner, research_id, comparisons):
    from grammosaic.research.code import artifact_rows

    def read_table(run_id, name, indices):
        return artifact_rows(service, owner, research_id, run_id, name, indices)

    return resolve_key_comparisons(comparisons, read_table)


def read_key_comparison_refs(service, owner, research_id, references):
    from grammosaic.errors import NotFoundError
    from grammosaic.research.records import read_records

    if not references:
        return []
    with service.database.session() as session:
        research = service.owned(session, owner, research_id)
        records = {record.id: record for record in read_records(session, research)}
    comparisons = []
    for reference in references:
        record = records.get(reference.record_id)
        if record is None:
            raise NotFoundError("研究记录不存在。")
        comparisons.append(select_key_comparison(reference, record))
    return comparisons
