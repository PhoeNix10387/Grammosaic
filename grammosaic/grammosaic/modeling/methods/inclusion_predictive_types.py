"""Language-level predictive facts for the inclusion model, shared by A/U."""

from typing import Literal

from pydantic import Field, model_validator
from research_methods.models.binary.predictive_types import (
    PredictiveDistribution,
    ProbabilityHistogram,
)

from grammosaic.data.samples.frozen_review_types import ReviewModel

from .inclusion_types import InclusionInputView, InclusionLocation, InclusionPosterior
from .relationship_types import LocatedFact

VERSION = "language-inclusion-predictive-review-v1"


class InclusionPredictiveGroup(ReviewModel):
    dimension: Literal["overall", "y", "family", "language_area"]
    key: str | None
    languages: int = Field(ge=0)
    observed_included: int = Field(ge=0)
    observed_rate: float | None = Field(ge=0, le=1)
    included_count: PredictiveDistribution
    inclusion_rate: InclusionPosterior | None

    @model_validator(mode="after")
    def count_and_rate(self):
        if self.observed_included > self.languages or any(
            not 0 <= value <= self.languages or value != int(value)
            for value in self.included_count.draws
        ):
            raise ValueError("Simulated inclusion counts must use the group's language denominator")
        if self.languages == 0:
            if self.observed_rate is not None or self.inclusion_rate is not None:
                raise ValueError("Empty known groups have zero counts and unknown rates")
        elif self.observed_rate is None or self.inclusion_rate is None:
            raise ValueError("Populated predictive groups require their rate summaries")
        return self


class InclusionPredictiveMember(ReviewModel):
    language_key: str
    language_id: str
    y_code: str
    family_root: str | None
    language_area: str | None
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    observed_included: bool
    probability: InclusionPosterior


class InclusionSpatialCheck(ReviewModel):
    statistic: Literal["Moran_I"] = "Moran_I"
    neighbors: int = Field(ge=0)
    neighbor_rule: Literal["nearest_language_adopted_points_great_circle"] = (
        "nearest_language_adopted_points_great_circle"
    )
    weights: Literal["directed_row_standardized_equal_neighbors"] = (
        "directed_row_standardized_equal_neighbors"
    )
    ties: Literal["sorted_original_language_key"] = "sorted_original_language_key"
    distribution: PredictiveDistribution | None
    defined_draws: int = Field(ge=0)
    undefined_draws: int = Field(ge=0)
    observed: float | None
    unavailable_reason: str | None


class InclusionPredictiveReview(ReviewModel):
    version: Literal["language-inclusion-predictive-review-v1"] = VERSION
    kind: Literal["prior", "posterior"]
    input: InclusionInputView
    result_id: str | None
    draw_count: int = Field(ge=1)
    seed: int = Field(gt=0)
    model_scope: Literal["full_model"] = "full_model"
    components: tuple[Literal["fixed", "phylogeny", "spatial"], ...] = (
        "fixed",
        "phylogeny",
        "spatial",
    )
    replication_law: Literal["one_bernoulli_inclusion_per_original_language"] = (
        "one_bernoulli_inclusion_per_original_language"
    )
    observation_unit: Literal["original_language_record"] = "original_language_record"
    groups: list[InclusionPredictiveGroup]
    members: list[InclusionPredictiveMember]
    probability_histogram: ProbabilityHistogram
    extreme_probability_share: PredictiveDistribution
    geographic_clustering: InclusionSpatialCheck
    area_catalog_id: str
    area_options: list[str]
    sampling: dict
    provenance: dict
    limitations: list[str]
    facts: list[LocatedFact]
    source: InclusionLocation

    @model_validator(mode="after")
    def original_population(self):
        if (self.kind == "posterior") != (self.result_id is not None):
            raise ValueError("Only posterior checks bind the original inclusion result")
        if (
            len({m.language_key for m in self.members}) != len(self.members)
            or len(self.members) != self.input.language_observations
            or sum(m.observed_included for m in self.members) != self.input.included_languages
            or self.area_catalog_id != self.input.catalog_context_id
        ):
            raise ValueError("Predictive check changed the original inclusion population")
        for dimension in ("overall", "y", "family", "language_area"):
            groups = [g for g in self.groups if g.dimension == dimension]
            if (
                sum(g.languages for g in groups) != len(self.members)
                or sum(g.observed_included for g in groups) != self.input.included_languages
                or len({g.key for g in groups}) != len(groups)
            ):
                raise ValueError("Predictive grouping must partition the original languages")
        if any(len(g.included_count.draws) != self.draw_count for g in self.groups) or (
            len(self.probability_histogram.counts_by_draw) != self.draw_count
            or self.probability_histogram.denominator != len(self.members)
            or any(
                sum(counts) != len(self.members)
                for counts in self.probability_histogram.counts_by_draw
            )
            or self.geographic_clustering.defined_draws + self.geographic_clustering.undefined_draws
            != self.draw_count
        ):
            raise ValueError("Predictive plot draws changed the language or draw denominator")
        if (
            self.source.input_id != self.input.input_id
            or self.source.result_id != self.result_id
            or self.source.kind != self.kind
        ):
            raise ValueError("Predictive source changed input/result identity")
        return self
