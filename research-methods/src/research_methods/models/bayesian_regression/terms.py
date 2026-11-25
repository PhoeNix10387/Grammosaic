"""Predictor-scale declarations for Bayesian regression."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class ScientificModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class GaussianPrior(ScientificModel):
    version: Literal["independent-gaussian-v1"] = "independent-gaussian-v1"
    center: float
    sd: float = Field(gt=0)


class CenteredIndexPrior(ScientificModel):
    version: Literal["symmetric-centered-index-gaussian-v1"] = (
        "symmetric-centered-index-gaussian-v1"
    )
    pairwise_sd: float = Field(gt=0)


class SourceLevel(ScientificModel):
    code_id: str
    label: str | None = None
    source: dict[str, JsonValue] | None = None


class TermBase(ScientificModel):
    variable_id: str
    label: str | None = None
    source_role: str | None = None
    source_declared_type: str | None = None
    source: dict[str, JsonValue] | None = None
    representation_reason: str | None = None


class IndexTerm(TermBase):
    kind: Literal["nominal", "ordinal"]
    # Only substantive source levels. Special codes retain their own cell status.
    levels: list[SourceLevel] = Field(min_length=2)
    prior: CenteredIndexPrior | None
    ordered_code_ids: list[str] | None = None
    order_source: dict[str, JsonValue] | None = None

    @model_validator(mode="after")
    def valid_order(self):
        codes = [level.code_id for level in self.levels]
        if len(set(codes)) != len(codes):
            raise ValueError("Duplicate original Code_ID")
        if self.kind == "nominal" and (
            self.ordered_code_ids is not None or self.order_source is not None
        ):
            raise ValueError("Nominal does not imply an ordinal order")
        if self.ordered_code_ids is not None and (
            len(set(self.ordered_code_ids)) != len(self.ordered_code_ids)
            or set(self.ordered_code_ids) != set(codes)
        ):
            raise ValueError("Order must contain every substantive original Code_ID once")
        return self


class WeightedSD(ScientificModel):
    kind: Literal["language_weighted_sd"] = "language_weighted_sd"


class NaturalScale(ScientificModel):
    kind: Literal["natural_unit"] = "natural_unit"
    reference: float
    amount: float = Field(gt=0)
    unit: str = Field(min_length=1)


class ContinuousTerm(TermBase):
    kind: Literal["continuous"] = "continuous"
    # The first candidate component handles identity only, not implicit log transforms.
    transform: Literal["identity"] = "identity"
    unit: str = Field(min_length=1)
    scale: Annotated[WeightedSD | NaturalScale, Field(discriminator="kind")]
    prior: GaussianPrior | None

    @model_validator(mode="after")
    def same_explicit_unit(self):
        if isinstance(self.scale, NaturalScale) and self.scale.unit != self.unit:
            raise ValueError("Natural-scale amount must use the stated measurement unit")
        return self


Term = Annotated[IndexTerm | ContinuousTerm, Field(discriminator="kind")]


class ConstructionIssue(ScientificModel):
    code: str
    message: str
    variable_id: str | None = None
    locations: list[dict[str, JsonValue] | None] = Field(default_factory=list)


class FamilyDecomposition(ScientificModel):
    focal_variable_id: str
    between_prior: GaussianPrior | CenteredIndexPrior
