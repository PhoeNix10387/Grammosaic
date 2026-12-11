"""Strict v3 scientific contracts; accounts, HTTP and authorization belong to the host.

New single and multiple X specifications share this identity.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal, Protocol

from pydantic import Field, JsonValue, StrictInt, model_validator

from grammosaic.data.samples.frozen_review_types import (
    FrozenBinding,
    FrozenLocation,
    PublicIssue,
    ReviewModel,
)
from grammosaic.modeling.methods.model_construction import (
    CandidateCell,
    CenteredIndexPrior,
    ConstructionRequest,
    ContinuousTerm,
    GaussianPrior,
    IndexTerm,
)
from grammosaic.modeling.methods.relationship_types import (
    ArtifactLocation,
    BinaryOutcome,
    Bindings,
    CheckCoverage,
    ContrastDefinition,
    ContributionSources,
    Dependence,
    Interval,
    Limitation,
    LocatedFact,
    NumericalState,
)
from grammosaic.modeling.methods.relationship_types import (
    CategoryComparison as CategoryComparison,
)
from grammosaic.modeling.methods.relationship_types import (
    ContinuousIncrement as ContinuousIncrement,
)
from grammosaic.modeling.methods.relationship_types import (
    ContrastBase as ContrastBase,
)

from .local_ess_types import ConditionalLocalESS
from .loo import LOOAvailability
from .sample_formation import SampleFormationSummary

CONTRACT = "wide-additive-binary-relationship-v3"
INPUT_VERSION = "wide-relationship-numeric-input-v3"
RESULT_VERSION = "wide-relationship-result-v3"
OBSERVATION_MODEL = "language-mean-linear-predictor-v1"


class Scope(ReviewModel):
    family_roots: list[str] | None
    society_areas: list[str] | None
    excluded_family_roots: list[str] | None = None
    excluded_society_areas: list[str] | None = None
    glottocodes: list[str] | None = None

    @model_validator(mode="after")
    def unique_scope_keys(self):
        for name in type(self).model_fields:
            keys = getattr(self, name)
            if keys is not None and len(set(keys)) != len(keys):
                raise ValueError("Duplicate scope keys")
        return self


class PhylogenyParameters(ReviewModel):
    sigma: float = Field(gt=0)
    probability: float = Field(gt=0, lt=1)


class SpatialParameters(ReviewModel):
    range_km: float = Field(gt=0)
    range_probability: float = Field(gt=0, lt=1)
    sigma: float = Field(gt=0)
    sigma_probability: float = Field(gt=0, lt=1)
    mesh_globe: StrictInt = Field(ge=1)


class DependenceParameters(ReviewModel):
    phylogeny: PhylogenyParameters | None
    spatial: SpatialParameters | None


class IndexSpecificationTerm(IndexTerm):
    prior: CenteredIndexPrior


class ContinuousSpecificationTerm(ContinuousTerm):
    prior: GaussianPrior


SpecificationTerm = Annotated[
    IndexSpecificationTerm | ContinuousSpecificationTerm, Field(discriminator="kind")
]


class PCScalePrior(ReviewModel):
    sigma: float = Field(gt=0)
    probability: float = Field(gt=0, lt=1)


class FamilyCoefficient(ReviewModel):
    focal_variable_id: str
    prior: PCScalePrior


class FamilyHeterogeneity(ReviewModel):
    intercept_prior: PCScalePrior | None
    coefficient: FamilyCoefficient | None

    @model_validator(mode="after")
    def nonempty(self):
        if self.intercept_prior is None and self.coefficient is None:
            raise ValueError("An empty family block must be null")
        return self


class FamilyDecomposition(ReviewModel):
    focal_variable_id: str
    between_prior: GaussianPrior | CenteredIndexPrior


def validate_family_decomposition(terms, decomposition, family, *, allow_missing_focal=False):
    if decomposition is None:
        return
    term = next((t for t in terms if t.variable_id == decomposition.focal_variable_id), None)
    if term is None:
        if allow_missing_focal:
            return
        raise ValueError("Decomposition focal variable must be a specified X")
    expected = GaussianPrior if term.kind == "continuous" else CenteredIndexPrior
    if not isinstance(decomposition.between_prior, expected):
        raise ValueError("Between prior must match focal representation")
    if (
        family
        and family.coefficient
        and family.coefficient.focal_variable_id != decomposition.focal_variable_id
    ):
        raise ValueError("Decomposition and family coefficient must share one focal X")


class Specification(ReviewModel):
    version: Literal["wide-additive-binary-relationship-v3"] = CONTRACT
    observation_model: Literal["language-mean-linear-predictor-v1"] = OBSERVATION_MODEL
    source_preparation_id: str
    y_id: str
    y_codes: dict[str, Annotated[StrictInt, Field(ge=0, le=1)]]
    society_collection_id: str | None
    terms: list[SpecificationTerm]
    intercept_prior: GaussianPrior
    scope: Scope
    parameters: DependenceParameters
    family_heterogeneity: FamilyHeterogeneity | None = None
    family_decomposition: FamilyDecomposition | None = None

    @model_validator(mode="after")
    def unique_roles_and_sources(self):
        if (
            self.family_heterogeneity
            and self.family_heterogeneity.coefficient
            and self.family_heterogeneity.coefficient.focal_variable_id
            not in {t.variable_id for t in self.terms}
        ):
            raise ValueError("Family focal variable must be a specified X")
        validate_family_decomposition(
            self.terms, self.family_decomposition, self.family_heterogeneity
        )
        self.construction_request()  # One role and one frozen source identity per variable.
        return self

    def construction_request(self):
        return ConstructionRequest.model_validate(
            {
                k: self.model_dump(mode="json")[k]
                for k in ("source_preparation_id", "y_id", "y_codes", "terms", "intercept_prior")
            }
        )


def parse_specification(value: Specification | dict) -> Specification:
    if isinstance(value, Specification):
        return value.model_copy(deep=True)
    if not isinstance(value, dict) or value.get("version") != CONTRACT:
        raise ValueError("Explicit v3 relationship method identity required")
    return Specification.model_validate(value)


def frozen_specification(value: dict) -> Specification:
    """A persisted specification must explicitly identify the current observation model."""
    if value.get("observation_model") != OBSERVATION_MODEL:
        raise ValueError(
            "Saved input does not identify the current language-level relationship "
            "observation model"
        )
    return parse_specification(value)


class Eligibility(ReviewModel):
    wide_rows: StrictInt = Field(ge=0)
    candidate_rows: StrictInt = Field(ge=0)
    original_pairs: StrictInt = Field(ge=0)
    contributions: StrictInt = Field(ge=0)
    languages: StrictInt = Field(ge=0)
    societies: StrictInt = Field(ge=0)
    weight_sum: float = Field(ge=0)
    multi_society_languages: StrictInt = Field(ge=0)
    maximum_societies_per_language: StrictInt = Field(ge=0)
    source_usable_pairs_before_analysis_validation: dict[str, StrictInt]
    all_missing_reasons: dict[str, StrictInt]
    wide_exclusions: dict[str, StrictInt]
    missing_reason_counts_can_overlap: Literal[True] = True
    denominator: Literal[
        "unique_frozen_language_society_pairs_within_scope", "unique_frozen_languages_within_scope"
    ] = "unique_frozen_language_society_pairs_within_scope"
    weight_policy: Literal["one_per_language_equal_within_final_societies"] = (
        "one_per_language_equal_within_final_societies"
    )

    @model_validator(mode="after")
    def language_weights(self):
        if (
            self.languages > self.contributions
            or self.societies > self.contributions
            or not math.isclose(self.weight_sum, self.languages, abs_tol=1e-10)
        ):
            raise ValueError("Original language/contribution/weight counts disagree")
        return self


class CategoryIndex(ReviewModel):
    code_id: str
    label: str | None
    index: StrictInt = Field(ge=1)
    parameter: str


class CategorySupport(ReviewModel):
    code_id: str
    label: str | None
    contribution_indices: list[StrictInt]
    languages: StrictInt = Field(ge=0)
    weight_sum: float = Field(ge=0)
    included_in_candidate: bool
    posterior_available: Literal[False] = False


class CenteredPrior(ReviewModel):
    distribution: Literal["joint_gaussian_on_sum_zero_subspace"] = (
        "joint_gaussian_on_sum_zero_subspace"
    )
    center_policy: Literal["equal_weight_over_included_categories"]
    constraint: Literal["sum_category_effects_equals_zero"]
    covariance: list[list[float]]
    marginal_sd: float = Field(gt=0)
    pairwise_log_odds_sd: float = Field(gt=0)
    within_block_independent: Literal[False]
    between_blocks_prior_independent: Literal[True]


class IndexTermView(IndexSpecificationTerm):
    index_variable_mapping: list[CategoryIndex] = Field(min_length=2)
    category_support: list[CategorySupport]
    centered_prior: CenteredPrior
    order_used_for_prior: Literal[False]
    representation: Literal["index_variables"] = "index_variables"

    @model_validator(mode="after")
    def original_mapping_and_joint_prior(self):
        mapping = self.index_variable_mapping
        k = len(mapping)
        if (
            [m.index for m in mapping] != list(range(1, k + 1))
            or len({m.code_id for m in mapping}) != k
            or any(m.parameter != f"u:{self.variable_id}[{m.index}]" for m in mapping)
            or {m.code_id for m in mapping}
            != {s.code_id for s in self.category_support if s.included_in_candidate}
        ):
            raise ValueError("Index mapping differs from the actual included categories")
        expected_codes = (
            self.ordered_code_ids
            if self.kind == "ordinal"
            else sorted(level.code_id for level in self.levels)
        )
        if [m.code_id for m in mapping] != [
            code for code in expected_codes or [] if code in {m.code_id for m in mapping}
        ]:
            raise ValueError("Index mapping changed original nominal identity/ordinal order")
        variance = self.prior.pairwise_log_odds_sd**2 / 2
        covariance = self.centered_prior.covariance
        if (
            len(covariance) != k
            or any(len(row) != k for row in covariance)
            or not math.isclose(
                self.centered_prior.marginal_sd**2, variance * (1 - 1 / k), abs_tol=1e-12
            )
            or self.centered_prior.pairwise_log_odds_sd != self.prior.pairwise_log_odds_sd
            or any(
                not math.isclose(
                    covariance[i][j], variance * (float(i == j) - 1 / k), abs_tol=1e-12
                )
                for i in range(k)
                for j in range(k)
            )
        ):
            raise ValueError("Centered joint prior differs from the explicit pairwise scale")
        return self


class ResolvedScale(ReviewModel):
    reference: float
    amount: float = Field(gt=0)
    original_unit: str
    original_delta: float = Field(gt=0)
    scope: Literal["final_common_contributions"]
    weight_policy: Literal["one_per_original_language"]
    transform: Literal["identity"]


class DistributionPoint(ReviewModel):
    value: float
    contributions: StrictInt = Field(ge=1)
    language_weight: float = Field(gt=0)
    cumulative_weight_fraction: float = Field(gt=0, le=1.0000000001)
    contribution_indices: list[StrictInt]


class ContinuousDistribution(ReviewModel):
    method: Literal["language_weighted_empirical_distribution"]
    unit: str
    scope: Literal["final_common_contributions"]
    mean: float
    sd: float = Field(gt=0)
    points: list[DistributionPoint] = Field(min_length=2)
    posterior_available: Literal[False]


class ContinuousTermView(ContinuousSpecificationTerm):
    resolved_scale: ResolvedScale
    distribution: ContinuousDistribution
    parameter: str


TermView = Annotated[IndexTermView | ContinuousTermView, Field(discriminator="kind")]


class PriorPrediction(ReviewModel):
    log_odds_mean: float
    log_odds_variance: float = Field(ge=0)
    probability_q025: float = Field(ge=0, le=1)
    probability_median: float = Field(ge=0, le=1)
    probability_q975: float = Field(ge=0, le=1)
    probability_outside_001_099: float = Field(ge=0, le=1)
    scope: Literal["conditional_one_point_gaussian_prior"]
    fitted: Literal[False]


class DesignReview(ReviewModel):
    family_decomposition: dict[str, JsonValue] | None = None
    likelihood_unit: Literal["original_language", "society_contribution"] = "society_contribution"
    columns: list[str]
    rank: StrictInt = Field(ge=0)
    parameters: StrictInt = Field(ge=1)
    raw_parameters: StrictInt = Field(ge=1)
    raw_rank: StrictInt = Field(ge=0)
    additional_nullity: StrictInt = Field(ge=0)
    structural_modes_removed_by_constraints: StrictInt = Field(ge=0)
    free_global_intercept: Literal[True]
    fixed_prior_proper_on_constraint_subspace: Literal[True]
    whole_model_posterior_propriety_checked: Literal[False]
    latent_dependence_checked: Literal[False]
    fixed_part_prior_predictive: list[PriorPrediction]
    prior_predictive_scope: Literal["fixed_terms_only_dependence_prior_not_integrated"]


class SupportReview(ReviewModel):
    version: Literal["relationship-support-review-v3"] = "relationship-support-review-v3"
    review_id: str
    method_identity: str
    input_id: None = None
    binding: FrozenBinding
    specification: Specification
    status: Literal["supported", "blocked"]
    issues: list[PublicIssue]
    checks: CheckCoverage
    counts: Eligibility | None
    terms: list[TermView]
    planned_contrasts: list[ContrastDefinition]
    design: DesignReview | None
    numerical_input_created: Literal[False] = False
    execution_authorized: Literal[False] = False


class MeasurementIdentity(ReviewModel):
    variable_id: str
    name: str
    database: Literal["grambank", "wals", "dplace"]
    source_version: str | None
    source_declared_type: str | None
    native_unit: str | None
    source: ArtifactLocation


class InputView(ReviewModel):
    version: Literal["relationship-input-view-v3"] = "relationship-input-view-v3"
    input_id: str
    contract: Literal["wide-additive-binary-relationship-v3"] = CONTRACT
    specification: Specification
    bindings: Bindings
    outcome: BinaryOutcome
    measurements: list[MeasurementIdentity] = Field(min_length=1)
    terms: list[TermView]
    sample: Eligibility
    sample_formation: SampleFormationSummary | None = None
    design: DesignReview
    planned_contrasts: list[ContrastDefinition]
    phylogeny: Literal["normalized_global_root_bm"] | None = None
    geography: Literal["society_adopted_point_spherical_spde"] | None = None
    backend_design_verified: Literal[True]
    execution_code_matches: bool
    execution_authorized: Literal[False] = False
    limitations: list[Limitation]

    @model_validator(mode="after")
    def same_input_facts(self):
        spec = self.specification
        if (
            self.bindings.source_preparation_id != spec.source_preparation_id
            or self.outcome.variable_id != spec.y_id
            or spec.y_codes.get(self.outcome.event.code_id) != 1
            or spec.y_codes.get(self.outcome.complement.code_id) != 0
            or self.sample.contributions == 0
            or len(self.design.fixed_part_prior_predictive) != self.sample.contributions
        ):
            raise ValueError("Input view differs from its specification/common sample")
        if self.sample_formation is not None:
            wide, candidates, included = self.sample_formation.stages
            if (
                self.sample_formation.source_preparation_id != spec.source_preparation_id
                or wide.count != self.sample.wide_rows
                or candidates.count != self.sample.original_pairs
                or included.count != self.sample.contributions
                or included.language_count != self.sample.languages
                or included.society_count != self.sample.societies
                or included.total_weight is None
                or not math.isclose(included.total_weight, self.sample.weight_sum, abs_tol=1e-10)
            ):
                raise ValueError("Sample formation differs from its frozen input denominators")
        terms = {t.variable_id: t for t in self.terms}
        if set(terms) != {t.variable_id for t in spec.terms} or len(terms) != len(self.terms):
            raise ValueError("Input view must contain every specified term exactly once")
        if {m.variable_id for m in self.measurements} != {spec.y_id, *terms} or len(
            self.measurements
        ) != len(terms) + 1:
            raise ValueError("Input view needs every original measurement identity exactly once")
        if any(
            m.source.input_id != self.input_id or m.source.artifact != "codebooks"
            for m in self.measurements
        ):
            raise ValueError("Measurement locator differs from the original frozen input")
        for term in spec.terms:
            found = terms[term.variable_id]
            original = term.model_dump(mode="json")
            resolved = found.model_dump(mode="json")
            if any(original[k] != resolved[k] for k in original):
                raise ValueError("Resolved term changed the original scientific choice")
        return self


class Posterior(ReviewModel):
    mean: float
    sd: float = Field(ge=0)
    q025: float
    median: float
    q975: float

    @model_validator(mode="after")
    def ordered(self):
        if not self.q025 <= self.median <= self.q975:
            raise ValueError("Posterior quantiles are unordered")
        return self


class ContrastPosterior(ReviewModel):
    # The definition remains the immutable planned contrast from the original input.
    definition: ContrastDefinition
    log_odds: Posterior
    odds_ratio: Posterior
    interval: Interval
    source: ArtifactLocation
    method: Literal["joint_posterior_linear_combination"] = "joint_posterior_linear_combination"
    posterior_available: Literal[True] = True

    @model_validator(mode="after")
    def transformed_quantiles(self):
        for name in ("q025", "median", "q975"):
            odds = getattr(self.odds_ratio, name)
            if odds <= 0 or not math.isclose(
                math.log(odds), getattr(self.log_odds, name), abs_tol=1e-6
            ):
                raise ValueError("OR quantiles must transform the joint log-odds contrast")
        return self


class ParameterPosterior(ReviewModel):
    parameter: str
    variable_id: str | None
    code_id: str | None
    role: Literal["global_intercept", "centered_category", "continuous_slope"]
    estimand: Literal["overall", "within_family", "between_family"] = "overall"
    posterior: Posterior
    unit: Literal["log_odds"] = "log_odds"
    source: ArtifactLocation

    @model_validator(mode="after")
    def parameter_identity(self):
        if (
            (
                self.role == "global_intercept"
                and (self.variable_id is not None or self.code_id is not None)
            )
            or (
                self.role == "continuous_slope"
                and (self.variable_id is None or self.code_id is not None)
            )
            or (
                self.role == "centered_category"
                and (self.variable_id is None or self.code_id is None)
            )
        ):
            raise ValueError("Parameter role requires its original variable/category identity")
        return self


class ESSAvailability(ReviewModel):
    label: Literal["近似 ESS"] = "近似 ESS"
    status: Literal["not_computed"] = "not_computed"
    estimates: list[JsonValue] = Field(default_factory=list, max_length=0)
    direction: Literal["contrast_specific_independent_information_equivalent"] = (
        "contrast_specific_independent_information_equivalent"
    )
    targets: list[ContrastDefinition] = Field(default_factory=list)
    reason: str = (
        "当前关系模型采用固定依赖参数、局部线性化的对比级独立信息量等效定义；"
        "此结果尚未保存近似ESS。"
    )


class ProbabilitySupportCounts(ReviewModel):
    languages: StrictInt
    observations: StrictInt
    weight_sum: float


class CategoryObservationSupport(ReviewModel):
    total: ProbabilitySupportCounts
    by_family: dict[str, ProbabilitySupportCounts]
    by_society_area: dict[str, ProbabilitySupportCounts]
    note: str


class ContinuousSupportRange(ProbabilitySupportCounts):
    observed_min: float
    observed_max: float
    q25_in_range: bool
    q75_in_range: bool


class ContinuousContrastSupport(ReviewModel):
    q25: float
    q75: float
    observation_unit: Literal["society_contribution", "language"]
    total: ContinuousSupportRange
    by_family: dict[str, ContinuousSupportRange]
    by_society_area: dict[str, ContinuousSupportRange]
    note: str


class CategoryProbability(ReviewModel):
    variable_id: str
    code_id: str
    posterior: Posterior
    observation_support: CategoryObservationSupport | None = None


class CategoryProbabilityDifference(ReviewModel):
    variable_id: str
    from_code_id: str
    to_code_id: str
    posterior: Posterior


class ContinuousProbabilityPoint(ReviewModel):
    value: float
    posterior: Posterior


class ContinuousProbability(ReviewModel):
    estimand: Literal["overall", "within_family", "between_family"] = "overall"
    fixed_conditions: str | None = None
    reference_language_keys: list[str] = Field(default_factory=list)
    support: dict[str, JsonValue] = Field(default_factory=dict)
    contrast_support: ContinuousContrastSupport | None = None
    unavailable_reason: str | None = None
    variable_id: str
    unit: str
    observed_min: float
    observed_max: float
    q25: float
    q75: float
    points: list[ContinuousProbabilityPoint]
    difference: Posterior | None
    difference_reason: str | None


class CategoryProbabilityResult(ReviewModel):
    unavailable: list[dict[str, JsonValue]] = Field(default_factory=list)
    version: Literal["sample-category-probabilities-v1"] = "sample-category-probabilities-v1"
    input_id: str
    result_id: str
    draws: StrictInt = Field(ge=2)
    seed: StrictInt = Field(ge=1, lt=2**31)
    reference: Literal["included_languages_equal_weight"] = "included_languages_equal_weight"
    aggregation: Literal["within_language_mean_linear_predictor_then_logistic"] = (
        "within_language_mean_linear_predictor_then_logistic"
    )
    interval: Literal["pointwise_95_equal_tail"] = "pointwise_95_equal_tail"
    categories: list[CategoryProbability]
    differences: list[CategoryProbabilityDifference]
    continuous: list[ContinuousProbability]
    provenance: dict[str, JsonValue]
    limitations: list[str]


class CategoryProbabilityAvailability(ReviewModel):
    status: Literal["not_computed", "complete"] = "not_computed"
    reason: str | None = "尚未保存样本参照概率；原 OR 与预测检查不能替代此输出。"
    result: CategoryProbabilityResult | None = None

    @model_validator(mode="after")
    def availability(self):
        if (self.status == "complete") != (self.result is not None):
            raise ValueError("Probability availability differs from its saved result")
        return self


class FamilyContrast(ReviewModel):
    family_root: str
    comparison_family_root: str | None = None
    contrast_id: str
    log_odds: Posterior
    odds_ratio: Posterior


class FamilySupport(ReviewModel):
    family_root: str
    family_name: str | None = None
    languages: StrictInt = Field(ge=1)
    contributions: StrictInt = Field(ge=1)
    category_languages: dict[str, StrictInt] | None
    category_support: dict[str, Annotated[float, Field(ge=0, allow_inf_nan=False)]] | None
    continuous_min: float | None = None
    continuous_max: float | None = None


class FamilyResult(ReviewModel):
    focal_variable_id: str | None
    intercept_sigma: Posterior | None
    coefficient_sigma: Posterior | None
    kind: Literal["continuous", "categorical"] | None
    codes: list[str]
    support: list[FamilySupport]


class FamilyComparisonRequest(ReviewModel):
    family_root: str
    comparison_family_root: str | None = None
    contrast_id: str


class FamilyComparisonOptions(ReviewModel):
    estimand: Literal["overall", "within_family"] = "overall"
    decomposition_support: dict[str, JsonValue] | None = None
    input_id: str
    result_id: str
    focal_variable_id: str
    kind: Literal["continuous", "categorical"]
    codes: list[str]
    support: list[FamilySupport]
    contrast_id: str | None = None
    eligible_family_roots: list[str]
    pair_comparison_status: Literal["available", "not_supported"]
    reason: str | None = None


class FamilyComparisonRead(ReviewModel):
    unit: str | None = None
    original_delta: float | None = None
    conditioning: str | None = None
    estimand: Literal["overall", "within_family"] = "overall"
    information_reason: str | None = None
    input_id: str
    result_id: str
    focal_variable_id: str
    comparison: FamilyContrast


class DecompositionContrast(ReviewModel):
    contrast_id: str
    estimand: Literal["within_family", "between_family", "between_minus_within"]
    parameter_weights: dict[str, float]
    log_odds: Posterior
    odds_ratio: Posterior
    has_focal_direction_support: bool
    identified_by_design: bool
    information_reason: str | None
    unit: str
    original_delta: float | None = None
    from_code_id: str | None = None
    to_code_id: str | None = None


class DecompositionResult(ReviewModel):
    focal_variable_id: str
    kind: Literal["continuous", "nominal", "ordinal"]
    contrasts: list[DecompositionContrast]
    support: dict[str, JsonValue]
    conditioning: str = (
        "Other predictors, dependence effects and frozen family composition held fixed; "
        "between changes hold within deviations fixed."
    )
    reference_language_keys: list[str]
    method: Literal["same_joint_posterior_draws"] = "same_joint_posterior_draws"


class ResultView(ReviewModel):
    quantity_semantics: dict[str, JsonValue] = Field(default_factory=dict)
    family_decomposition: DecompositionResult | None = None
    version: Literal["relationship-result-view-v3"] = "relationship-result-view-v3"
    result_id: str
    input: InputView
    contrasts: list[ContrastPosterior]
    parameters: list[ParameterPosterior]
    dependence: Dependence
    family_heterogeneity: FamilyResult | None = None
    diagnostics: NumericalState
    ess: ESSAvailability | ConditionalLocalESS = Field(default_factory=ESSAvailability)
    category_probabilities: CategoryProbabilityAvailability = Field(
        default_factory=CategoryProbabilityAvailability
    )
    loo: LOOAvailability = Field(default_factory=LOOAvailability)
    facts: list[LocatedFact]
    read_only: Literal[True] = True
    new_calculation: Literal[False] = False
    authorization_record_matches_input: Literal[True] = True

    @model_validator(mode="after")
    def saved_input_identity(self):
        decomposition = self.input.specification.family_decomposition
        if (self.family_decomposition is not None) != (decomposition is not None):
            raise ValueError("Decomposition result differs from enabled model")
        if self.family_decomposition is not None and (
            self.family_decomposition.focal_variable_id != decomposition.focal_variable_id
            or self.family_decomposition.support != self.input.design.family_decomposition
        ):
            raise ValueError("Decomposition result differs from frozen design")
        if (
            [v.definition for v in self.contrasts] != self.input.planned_contrasts
            or {p.parameter for p in self.parameters} != set(self.input.design.columns)
            or len(self.parameters) != len(self.input.design.columns)
        ):
            raise ValueError("Result contrasts/parameters differ from the original input")
        expected = {"alpha": (None, None, "global_intercept")}
        for term in self.input.terms:
            if isinstance(term, IndexTermView):
                expected.update(
                    {
                        m.parameter: (term.variable_id, m.code_id, "centered_category")
                        for m in term.index_variable_mapping
                    }
                )
            else:
                expected[term.parameter] = (term.variable_id, None, "continuous_slope")
        if self.input.specification.family_decomposition:
            focal = self.input.specification.family_decomposition.focal_variable_id
            expected.update(
                {
                    name.replace("beta:", "beta_between:").replace("u:", "u_between:"): identity
                    for name, identity in list(expected.items())
                    if identity[0] == focal
                }
            )
        if any(
            (p.variable_id, p.code_id, p.role) != expected[p.parameter] for p in self.parameters
        ):
            raise ValueError("Result parameter lost its original variable/code identity")
        focal = (
            self.input.specification.family_decomposition.focal_variable_id
            if self.input.specification.family_decomposition
            else None
        )
        for parameter in self.parameters:
            estimand = (
                (
                    "between_family"
                    if parameter.parameter.startswith(("beta_between:", "u_between:"))
                    else "within_family"
                )
                if parameter.variable_id == focal and focal
                else "overall"
            )
            if parameter.estimand != estimand:
                raise ValueError("Parameter estimand differs from the frozen model composition")
        for value in [
            *([self.loo.result] if self.loo.result is not None else []),
            *self.contrasts,
            *self.parameters,
            *[
                v
                for v in (
                    self.dependence.phylogeny_sd,
                    self.dependence.spatial_sd,
                    self.dependence.spatial_nominal_range,
                )
                if v is not None
            ],
        ]:
            if (
                value.source.input_id != self.input.input_id
                or value.source.result_id != self.result_id
            ):
                raise ValueError("Result locator differs from the original input/result identity")
        return self


class Contribution(ReviewModel):
    language_object_key: str
    society_object_key: str | None
    original_language_id: str
    original_society_id: str | None
    language_name: str | None
    society_name: str | None
    language_glottocode: str | None
    society_glottocode: str | None
    y: Annotated[StrictInt, Field(ge=0, le=1)]
    weight: float = Field(gt=0, le=1)
    n_societies: StrictInt = Field(ge=0)
    values: dict[str, float | str]
    original_cells: dict[str, CandidateCell]
    wide_locations: list[FrozenLocation] = Field(min_length=1)
    wide_record_ids: list[str] = Field(min_length=1)
    correspondence_ids: list[str]
    catalog_sources: list[FrozenLocation] = Field(min_length=1, max_length=2)
    latitude: float | None = Field(ge=-90, le=90)
    longitude: float | None = Field(ge=-180, le=180)
    society_collection_id: str | None
    society_point: dict[str, JsonValue] | None
    society_area: dict[str, JsonValue] | None
    language_phylogeny: dict[str, JsonValue] | None
    phylogeny_reference_id: str | None
    phylogeny_reference_kind: (
        Literal["exact_leaf", "grafted_leaf", "group", "independent"] | None
    ) = None
    donor_glottocode: str | None
    language_classification: dict[str, JsonValue]
    family_root: str | None
    society_area_label: str | None
    language_native_point: dict[str, JsonValue] | None
    society_native_point: dict[str, JsonValue] | None
    language_exact_tree: dict[str, JsonValue] | None

    @model_validator(mode="after")
    def language_share(self):
        if (self.society_object_key is None and (self.n_societies != 0 or self.weight != 1)) or (
            self.society_object_key is not None
            and (
                self.n_societies < 1
                or not math.isclose(self.weight, 1 / self.n_societies, abs_tol=1e-12)
            )
        ):
            raise ValueError("Contribution weight differs from the final original-language share")
        return self


class ContributionView(Contribution):
    source: ArtifactLocation


class ContributionCounts(ReviewModel):
    languages: StrictInt = Field(ge=0)
    societies: StrictInt = Field(ge=0)
    contributions: StrictInt = Field(ge=0)
    weight_sum: float = Field(ge=0)


class ContributionGroupCounts(ContributionCounts):
    key: str | None


class ContributionFamilyCounts(ContributionGroupCounts):
    label: str | None = Field(
        description="Original frozen classification root name for this key; null when "
        "no unique recorded name is available. The key remains authoritative."
    )


class ContributionCoverage(ReviewModel):
    population: Literal["all_frozen_contributions_matching_view_scope"] = (
        "all_frozen_contributions_matching_view_scope"
    )
    totals: ContributionCounts
    by_family: list[ContributionFamilyCounts]
    by_society_area: list[ContributionGroupCounts]
    counting_note: str = (
        "Languages and societies count distinct original objects; contributions count frozen rows. "
        "A member occurring in several groups counts in each, so distinct counts across groups "
        "need not sum to the total (including languages linked to societies in different Areas). "
        "Weights sum the original frozen contributions and are not renormalized by viewing "
        "filters. "
        "A null group retains missing classification or Area; this is model sample coverage, "
        "not source-population coverage. A null family label means no unique recorded root "
        "name is available for its key; do not infer a name from current classification."
    )


class ContributionPage(ReviewModel):
    input_id: str
    offset: StrictInt = Field(ge=0)
    limit: StrictInt = Field(ge=1, le=200)
    total: StrictInt = Field(ge=0)
    scope: Scope
    coverage: ContributionCoverage
    rows: list[ContributionView]
    changes_model_scope: Literal[False] = False
    weights: Literal["original_frozen_model_weights"] = "original_frozen_model_weights"


class Pipeline(Protocol):
    """Stable owned service signatures. Concrete implementation is additive_service."""

    def review_support(self, reader, specification: Specification | dict) -> SupportReview: ...

    def prepare_saved(
        self,
        source_directory: Path,
        catalog_path: Path,
        specification: Specification | dict,
        output_directory: Path,
        *,
        resources,
        stop_requested: Callable[[], bool] = ...,
        on_process_started: Callable[[int], bool | None] | None = ...,
    ) -> InputView: ...

    def fit_saved(
        self,
        input_directory: Path,
        output_directory: Path,
        *,
        expected_input_id: str,
        authorization_note: str | None = None,
        stop_requested: Callable[[], bool] = ...,
        on_process_started: Callable[[int], bool | None] | None = ...,
    ) -> ResultView: ...

    def read_input_view(
        self, directory: Path, *, expected_input_id: str, for_summary: bool = ...
    ) -> InputView: ...

    def read_result_view(
        self,
        input_directory: Path,
        result_directory: Path,
        *,
        expected_input_id: str,
        expected_result_id: str,
        for_summary: bool = ...,
    ) -> ResultView: ...

    def read_contribution_page(
        self,
        directory: Path,
        *,
        expected_input_id: str,
        scope: Scope | None = ...,
        offset: int = ...,
        limit: int = ...,
    ) -> ContributionPage: ...

    def read_location(
        self,
        input_directory: Path,
        location: ArtifactLocation,
        *,
        result_directory: Path | None = ...,
    ) -> JsonValue: ...

    def read_contribution_sources(
        self,
        directory: Path,
        reader,
        *,
        expected_input_id: str,
        contribution_index: int,
    ) -> ContributionSources: ...
