"""Shared scientific views for language inclusion; no account or HTTP handles."""

from typing import Literal

from pydantic import Field, model_validator

from grammosaic.data.samples.frozen_review_types import FrozenLocation, ReviewModel

from .additive_contracts import DependenceParameters
from .model_construction import GaussianPrior
from .relationship_types import Interval, LocatedFact

METHOD = "language-inclusion-logit-bm-spde-v1"
INPUT_VERSION = "language-inclusion-input-v1"
RESULT_VERSION = "language-inclusion-result-v1"


class InclusionLocation(ReviewModel):
    input_id: str
    result_id: str | None = None
    artifact: Literal["input", "result", "members", "predictive"]
    kind: Literal["prior", "posterior"] | None = None
    pointer: str = Field(pattern=r"^/")

    @model_validator(mode="after")
    def binding(self):
        if self.artifact == "predictive":
            if self.kind is None or (self.kind == "posterior") != (self.result_id is not None):
                raise ValueError("Predictive locations require their phase and original binding")
        elif self.kind is not None or (self.artifact != "input") != (self.result_id is not None):
            raise ValueError("Result and member locations require the original result identity")
        return self


class InclusionPredictiveCheck(ReviewModel):
    kind: Literal["prior", "posterior"]
    status: Literal["not_performed", "running", "complete", "failed", "stopped"]
    check_id: str | None = None
    draw_count: int | None = None
    seed: int | None = None
    source: InclusionLocation | None = None
    reason: str | None = None


class InclusionPosterior(ReviewModel):
    mean: float
    median: float
    q025: float
    q975: float

    @model_validator(mode="after")
    def ordered(self):
        if not self.q025 <= self.median <= self.q975:
            raise ValueError("Unordered inclusion posterior quantiles")
        return self


class InclusionEstimate(ReviewModel):
    posterior: InclusionPosterior
    unit: Literal["log_odds", "odds_ratio", "km"]
    meaning: str
    source: InclusionLocation


class InclusionDerivedX(ReviewModel):
    kind: Literal["saved_pca"] = "saved_pca"
    predictor: Literal["PC1"] = "PC1"
    source_variable_ids: list[str]
    explained_variance_ratio: float = Field(gt=0, le=1)
    component_coefficients: list[float]
    transforms: str


class InclusionInputView(ReviewModel):
    version: Literal["language-inclusion-input-view-v1"] = "language-inclusion-input-view-v1"
    method: Literal["language-inclusion-logit-bm-spde-v1"] = METHOD
    input_id: str
    relationship_input_id: str
    source_preparation_id: str
    catalog_context_id: str
    society_collection_id: str
    population_id: str | None = None
    matching_id: str | None = None
    tree_sha256: str
    y_id: str
    y_codes: dict[str, int]
    x_ids: list[str]
    derived_x: InclusionDerivedX | None = None
    reference: str
    language_observations: int = Field(gt=0)
    included_languages: int = Field(ge=0)
    model: str
    intercept_prior: GaussianPrior
    y_prior: GaussianPrior
    dependence_parameters: DependenceParameters
    point_role: Literal["language_adopted_point"] = "language_adopted_point"
    observation_unit: Literal["original_language_record"] = "original_language_record"
    source: InclusionLocation

    @model_validator(mode="after")
    def counts_and_codes(self):
        if self.included_languages > self.language_observations or set(self.y_codes.values()) != {
            0,
            1,
        }:
            raise ValueError("Invalid language inclusion population or binary Y mapping")
        return self


class InclusionGroup(ReviewModel):
    key: str
    languages: int = Field(gt=0)
    included: int = Field(ge=0)
    observed_rate: float = Field(ge=0, le=1)
    posterior_mean_probability: float = Field(ge=0, le=1)
    mean_phylogeny_logit: float
    mean_spatial_logit: float


class InclusionAreaGroup(ReviewModel):
    area: str | None
    languages: int = Field(ge=0)
    included: int = Field(ge=0)
    not_included: int = Field(ge=0)
    observed_rate: float | None = Field(ge=0, le=1)
    posterior_mean_probability: float | None = Field(ge=0, le=1)
    mean_phylogeny_logit: float | None
    mean_spatial_logit: float | None

    @model_validator(mode="after")
    def denominator(self):
        if self.included + self.not_included != self.languages:
            raise ValueError("Area counts must partition its effective-Y language denominator")
        values = (
            self.observed_rate,
            self.posterior_mean_probability,
            self.mean_phylogeny_logit,
            self.mean_spatial_logit,
        )
        if self.languages == 0 and any(v is not None for v in values):
            raise ValueError("An empty known Area has zero count, not an estimated zero rate")
        if self.languages > 0 and any(v is None for v in values):
            raise ValueError("A populated Area needs its descriptive summaries")
        return self


class InclusionResultView(ReviewModel):
    version: Literal["language-inclusion-result-view-v1"] = "language-inclusion-result-view-v1"
    result_id: str
    input: InclusionInputView
    inclusion_rate: float = Field(ge=0, le=1)
    intercept: InclusionEstimate
    y_log_odds: InclusionEstimate
    y_odds_ratio: InclusionEstimate
    y_probability_positive: float = Field(ge=0, le=1)
    phylogeny_sigma: InclusionEstimate
    spatial_sigma: InclusionEstimate
    spatial_range: InclusionEstimate
    by_y: list[InclusionGroup]
    by_family: list[InclusionGroup]
    area_catalog_id: str
    area_method: Literal["paper_nearest"] = "paper_nearest"
    area_point_role: Literal["language_adopted_point"] = "language_adopted_point"
    area_options: list[str]
    area_unknown_languages: int = Field(ge=0)
    by_area: list[InclusionAreaGroup]
    interval: Interval
    fit_seconds: float = Field(ge=0)
    mode_status: Literal[0]
    warnings: list[str]
    limitations: list[str]
    facts: list[LocatedFact]
    posterior_predictive: Literal["not_performed", "running", "complete", "failed", "stopped"] = (
        "not_performed"
    )
    prior_predictive: Literal["not_performed", "running", "complete", "failed", "stopped"] = (
        "not_performed"
    )
    predictive_checks: list[InclusionPredictiveCheck] = Field(default_factory=list)
    prior_sensitivity: Literal["not_performed"] = "not_performed"
    changes_relationship_model: Literal[False] = False

    @model_validator(mode="after")
    def area_denominators(self):
        if self.area_catalog_id != self.input.catalog_context_id:
            raise ValueError("Language Area overview uses another frozen catalog")
        if (
            sum(g.languages for g in self.by_area) != self.input.language_observations
            or sum(g.included for g in self.by_area) != self.input.included_languages
            or sum(g.languages for g in self.by_area if g.area is None)
            != self.area_unknown_languages
        ):
            raise ValueError(
                "Language Area overview changed the original population or inclusion counts"
            )
        names = [g.area for g in self.by_area]
        if len(names) != len(set(names)) or {n for n in names if n is not None} != set(
            self.area_options
        ):
            raise ValueError(
                "Language Area overview must preserve legal zero-count groups and unknowns"
            )
        return self


class InclusionMember(ReviewModel):
    language_key: str
    language_id: str
    language_name: str | None
    family_root: str | None
    language_area: str | None
    language_area_state: Literal["assigned", "point_unknown", "no_reference_points"]
    area_source: FrozenLocation
    phylogeny_reference_id: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    y_code: str
    y: Literal[0, 1]
    included: bool
    paired_societies: int = Field(ge=0)
    usable_societies: int = Field(ge=0)
    probability: InclusionPosterior
    phylogeny_effect_mean: float
    spatial_effect_mean: float
    spatial_group: Literal["higher", "lower"]
    source: InclusionLocation

    @model_validator(mode="after")
    def probability_bounds(self):
        if (
            not 0 <= self.probability.q025 <= self.probability.median <= self.probability.q975 <= 1
            or not 0 <= self.probability.mean <= 1
        ):
            raise ValueError("Invalid inclusion probability summary")
        return self


class InclusionMemberQuery(ReviewModel):
    family_roots: list[str] | None = None
    language_areas: list[str] | None = None
    area_known: bool | None = None
    included: bool | None = None
    spatial_group: Literal["higher", "lower"] | None = None


class InclusionMemberPage(ReviewModel):
    area_catalog_id: str
    input_id: str
    result_id: str
    unit: Literal["original_language_record"] = "original_language_record"
    population_languages: int
    filtered_languages: int
    offset: int
    limit: int
    next_offset: int | None
    members: list[InclusionMember]
