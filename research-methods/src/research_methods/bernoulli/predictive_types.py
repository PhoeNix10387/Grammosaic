"""Relationship-model predictive summaries with one shared outcome per language."""

from typing import Any, Literal

from pydantic import Field, StrictInt, StrictStr

from ..models.bayesian_regression.terms import ScientificModel

LANGUAGE_BERNOULLI_REPLICATION_LAW = "language_mean_linear_predictor_bernoulli"


class PredictiveDistribution(ScientificModel):
    draws: tuple[float, ...]
    median: float
    interval: tuple[float, float]
    interval50: tuple[float, float] | None = None
    interval_probability: float = 0.95
    observed: float | None = None
    # Inclusive tails are descriptive fractions, never calibrated p-values.
    fraction_at_or_below_observed: float | None = None
    fraction_at_or_above_observed: float | None = None


class PredictiveGroup(ScientificModel):
    dimension: Literal["overall", "family", "society_area", "nominal_x"]
    variable_id: StrictStr | None = None
    value: Any = None
    unit: Literal["language", "weighted_society_contribution"]
    denominator_kind: Literal["distinct_languages", "original_contribution_weight_sum"]
    denominator: float
    language_object_keys: tuple[StrictStr, ...]
    society_object_keys: tuple[StrictStr, ...]
    contribution_indices: tuple[StrictInt, ...]
    event_fraction: PredictiveDistribution


class ProbabilityHistogram(ScientificModel):
    edges: tuple[float, ...]
    # Each row is one joint draw, columns are bins; each language counted once.
    counts_by_draw: tuple[tuple[StrictInt, ...], ...]
    unit: Literal["language"] = "language"
    denominator: StrictInt


class LanguageProbability(ScientificModel):
    language_object_key: StrictStr
    contribution_indices: tuple[StrictInt, ...]
    probability: PredictiveDistribution
    within_language_probability_range: PredictiveDistribution


class PredictiveCheck(ScientificModel):
    check_id: StrictStr
    kind: Literal[
        "category_contrast",
        "continuous_bin",
        "group_dispersion",
        "phylogenetic_disagreement",
        "spatial_disagreement",
    ]
    status: Literal["available", "unavailable"]
    label: StrictStr
    variable_id: StrictStr | None = None
    statistic: PredictiveDistribution | None = None
    unit: Literal[
        "rate_difference", "event_fraction", "weighted_rate_variance", "disagreement_fraction"
    ]
    support: dict[str, Any] = Field(default_factory=dict)
    definition: StrictStr
    unavailable_reason: StrictStr | None = None


class PredictiveReview(ScientificModel):
    version: Literal["predictive-review-v1"] = "predictive-review-v1"
    kind: Literal["prior", "posterior"]
    input_id: StrictStr
    result_id: StrictStr | None
    status: Literal["probabilities_only", "replicated_data_check"]
    model_scope: Literal["full_model", "partial_model"]
    components: tuple[Literal["fixed", "phylogeny", "space", "family"], ...]
    replication_law: Literal["language_mean_linear_predictor_bernoulli"]
    replication_version: StrictStr
    seed: StrictInt
    draw_count: StrictInt = Field(ge=1)
    language_object_keys: tuple[StrictStr, ...]
    language_count: StrictInt
    contribution_count: StrictInt
    weight_sum: float
    joint_probability_draws: tuple[tuple[float, ...], ...]
    language_probabilities: tuple[LanguageProbability, ...]
    probability_histogram: ProbabilityHistogram
    extreme_probability_bounds: tuple[float, float]
    extreme_probability_share: PredictiveDistribution
    replicated_language_y: tuple[tuple[StrictInt, ...], ...] | None
    groups: tuple[PredictiveGroup, ...]
    checks: tuple[PredictiveCheck, ...] = ()
    # Lossless caller-supplied frozen facts and original bindings, not current-state lookups.
    contributions: tuple[dict[str, Any], ...]
    nominal_terms: dict[str, tuple[Any, ...]]
    provenance: dict[str, Any]
    warnings: tuple[StrictStr, ...]
    tail_interpretation: Literal["descriptive_predictive_fraction_not_calibrated_p_value"] = (
        "descriptive_predictive_fraction_not_calibrated_p_value"
    )
