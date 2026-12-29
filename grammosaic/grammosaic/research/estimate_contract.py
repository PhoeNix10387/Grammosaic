"""A comparison specifies an estimand and a position, never a second source of rows."""

from typing import Literal

from pydantic import Field, StrictInt, model_validator

from grammosaic.platform.contracts import Model
from grammosaic.research.comparison_target import GroupContrast

Allocation = Literal["members", "equal_language", "equal_language_within_group"]


class EstimatePosition(Model):
    """Select a quantity, then optionally inspect a side or a contribution."""

    outcome_id: str = Field(min_length=1, description="Exact frozen outcome column.")
    category: str | None = Field(
        default=None, description="Original event code. Omit for a continuous mean."
    )
    contrast: GroupContrast
    allocation_scope: Literal["sample", "compared"] = Field(
        default="sample",
        description=(
            "For equal_language, allocate across the sample or only the two groups together. "
            "Shared entries split one share across sides. Other groups then have zero weight."
        ),
    )
    retain_parent_weights: bool = Field(
        default=False,
        description="For exact matches only, retain each weight assigned on the full parent.",
    )
    part: Literal[
        "compared",
        "shared_languages",
        "repeated_languages",
        "reference",
        "comparison",
        "reference_event",
        "comparison_event",
        "other_group",
        "removed",
        "reweighted",
    ] = Field(
        default="compared",
        description=(
            "Inspect denominators, events, other groups or restrictions. Shared entries occur on "
            "both sides. Repeated entries occur at least twice across the compared rows."
        ),
    )
    parent_index: StrictInt | None = Field(
        default=None,
        ge=0,
        exclude_if=lambda v: v is None,
        description="A contributor's zero-based parent_index on the unfiltered frozen table.",
    )
    search: str | None = Field(
        default=None,
        min_length=1,
        description="Find a contributing language or society by key or name without recalculating.",
    )

    @model_validator(mode="after")
    def distinct_axes(self):
        if self.contrast.column == self.outcome_id:
            raise ValueError("Use separate outcome and group columns.")
        if self.part.endswith("_event") and self.category is None:
            raise ValueError("Only proportions have event members.")
        return self


class EstimateSide(Model):
    side: Literal["reference", "comparison"]
    code: str
    label: str
    estimate: float | None
    rows: int
    languages: int
    event_rows: int | None
    weighted_numerator: float | None
    weight_denominator: float


class RestrictionEffect(Model):
    full: float | None
    retained: float | None
    redistributed: float | None
    removed: int
    reweighted: int


class LanguageShares(Model):
    name: str
    reference: str
    comparison: str


class SampleEstimate(Model):
    statistic: Literal["mean", "proportion"]
    event_label: str | None
    direction: Literal["comparison_minus_reference"]
    estimate: float | None
    groups: list[EstimateSide]
    allocation_rows: int
    compared_rows: int
    language_count: int
    shared_languages: int
    shared_observations: int
    other_group: int
    selected_rows: int
    selected_language: LanguageShares | None = Field(default=None, exclude_if=lambda v: v is None)
    restriction: RestrictionEffect | None
    method_references: list[dict[str, str]]
