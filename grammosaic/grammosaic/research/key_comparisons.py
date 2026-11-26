"""Opt-in proportions and contrasts backed by exact saved CSV records."""

from typing import Annotated, Literal

from pydantic import Field, StrictInt, StringConstraints, model_validator

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ComparisonCell(Model):
    run_id: str = Field(min_length=1)
    artifact_name: str = Field(min_length=1, pattern=r"(?i:\.csv)$")
    row_index: StrictInt = Field(ge=0, description="Zero-based data row, excluding the header.")
    column: str = Field(min_length=1, description="Exact saved CSV header.")

    def identity(self):
        return self.run_id, self.artifact_name, self.row_index, self.column


class ComparisonCondition(Model):
    column: str = Field(min_length=1, description="Exact saved CSV header.")
    value: str = Field(description="Exact saved CSV value.")


class ComparisonRowCount(Model):
    run_id: str = Field(min_length=1)
    artifact_name: str = Field(min_length=1, pattern=r"(?i:\.csv)$")
    where: list[ComparisonCondition] = Field(
        default_factory=list,
        description="Count rows matching every exact equality. An empty list counts all data rows.",
    )

    @model_validator(mode="after")
    def distinct_columns(self):
        if len({condition.column for condition in self.where}) != len(self.where):
            raise ValueError("Count conditions must use distinct columns")
        return self


ComparisonCount = Annotated[list[ComparisonCell], Field(min_length=1)] | ComparisonRowCount


class ComparisonGroup(Model):
    label: Label = Field(description="Name the group or population covered by this denominator.")
    numerator: ComparisonCount = Field(
        description="Saved count cells to sum, or matching rows to count."
    )
    denominator: ComparisonCount = Field(
        description="Saved count cells to sum, or matching rows to count."
    )

    @model_validator(mode="after")
    def distinct_cells(self):
        for cells in (self.numerator, self.denominator):
            if isinstance(cells, list) and len({cell.identity() for cell in cells}) != len(cells):
                raise ValueError("The same count cell cannot be added twice to a sum")
        return self


class KeyComparison(Model):
    kind: Literal["proportion", "baseline_shift", "group_contrast"] = Field(
        description="A single proportion, a focal group versus the overall baseline, "
        "or a focal group versus another explicitly named reference group."
    )
    outcome: Label = Field(description="Outcome counted in the numerator.")
    scope: Label = Field(
        description="Sample definition shared by the rates, including important restrictions."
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
        return self


class ResolvedComparisonGroup(ComparisonGroup):
    numerator_count: int
    denominator_count: int
    rate: float


class ResolvedKeyComparison(KeyComparison):
    reference: ResolvedComparisonGroup | None = None
    focal: ResolvedComparisonGroup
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


def resolve_key_comparisons(comparisons, read_table):
    """Read each table once. A None row selection requests all original records."""
    comparisons = list(comparisons)
    requests = {}
    for comparison in comparisons:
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
    tables = {}
    for (run_id, name), indices in requests.items():
        selection = read_table(run_id, name, sorted(indices) if indices is not None else None)
        if len(set(selection.columns)) != len(selection.columns):
            raise InvalidInputError(f"Comparison CSV {name!r} must have distinct headers")
        tables[(run_id, name)] = (
            {column: index for index, column in enumerate(selection.columns)},
            dict(zip(selection.row_indices, selection.rows, strict=True)),
        )

    def cell_count(cell):
        columns, rows = tables[(cell.run_id, cell.artifact_name)]
        row = rows.get(cell.row_index, [])
        location = (
            f"{cell.run_id}/{cell.artifact_name}, row {cell.row_index}, column {cell.column!r}"
        )
        if len(row) != len(columns) or cell.column not in columns:
            raise InvalidInputError(f"Missing or malformed comparison count cell at {location}")
        raw = row[columns[cell.column]].strip()
        try:
            value = int(raw)
            if value < 0:
                raise ValueError
        except ValueError as error:
            raise InvalidInputError(
                f"Expected a nonnegative integer count at {location}"
            ) from error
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

    def count(source):
        return (
            sum(map(cell_count, source)) if isinstance(source, list) else len(matching_rows(source))
        )

    def resolve(group):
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
            numerator, denominator = count(numerator_source), count(denominator_source)
        if not 0 <= numerator <= denominator or denominator == 0:
            raise InvalidInputError(
                f"Comparison group {group.label!r} requires "
                "0 ≤ numerator ≤ denominator and denominator > 0"
            )
        return ResolvedComparisonGroup(
            **group.model_dump(),
            numerator_count=numerator,
            denominator_count=denominator,
            rate=numerator / denominator,
        )

    def rate_text(group):
        return f"{group.label} {group.numerator_count}/{group.denominator_count} ({group.rate:.1%})"

    resolved = []
    for comparison in comparisons:
        focal = resolve(comparison.focal)
        reference = resolve(comparison.reference) if comparison.reference is not None else None
        difference = None
        caption = f"{comparison.scope} · {comparison.outcome} · {rate_text(focal)}"
        if reference is not None:
            difference = focal.rate - reference.rate
            caption += f" − {rate_text(reference)} = {difference * 100:+.1f} pp"
        resolved.append(
            ResolvedKeyComparison(
                kind=comparison.kind,
                outcome=comparison.outcome,
                scope=comparison.scope,
                reference=reference,
                focal=focal,
                difference=difference,
                caption=caption,
            )
        )
    return resolved


def read_key_comparisons(service, owner, research_id, comparisons):
    from grammosaic.research.code import read_artifact, read_table_selection

    def read_table(run_id, name, indices):
        path, _ = read_artifact(service, owner, research_id, run_id, name)
        return read_table_selection(path, indices)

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
