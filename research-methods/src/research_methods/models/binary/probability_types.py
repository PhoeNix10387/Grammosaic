"""Independent scientific summaries for paired posterior probabilities."""

from typing import Literal

from pydantic import ConfigDict, Field, JsonValue, StrictInt, model_validator

from .schema import ScientificModel


class Posterior(ScientificModel):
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


class CategoryProbability(ScientificModel):
    variable_id: str
    code_id: str
    posterior: Posterior
    observation_support: dict[str, JsonValue] | None = None


class CategoryProbabilityDifference(ScientificModel):
    variable_id: str
    from_code_id: str
    to_code_id: str
    posterior: Posterior


class ContinuousProbabilityPoint(ScientificModel):
    value: float
    posterior: Posterior


class ContinuousProbability(ScientificModel):
    estimand: Literal["overall", "within_family", "between_family"] = "overall"
    fixed_conditions: str | None = None
    reference_language_keys: list[str] = Field(default_factory=list)
    support: dict[str, JsonValue] = Field(default_factory=dict)
    contrast_support: dict[str, JsonValue] | None = None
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


class CategoryProbabilityResult(ScientificModel):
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


class _ProjectionTerm(ScientificModel):
    # Caller source metadata is opaque to probability projection.
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)
    variable_id: str


class CategoryIndex(ScientificModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)
    code_id: str
    parameter: str


class IndexTermView(_ProjectionTerm):
    index_variable_mapping: list[CategoryIndex] = Field(min_length=2)


class ResolvedScale(ScientificModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)
    reference: float
    amount: float = Field(gt=0)


class ContinuousTermView(_ProjectionTerm):
    parameter: str
    unit: str
    resolved_scale: ResolvedScale


class DecompositionContrast(ScientificModel):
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


class DecompositionResult(ScientificModel):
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


def category_quantity_semantics():
    """Estimands and posterior summaries produced by the category standardization."""
    reference = "included_languages_equal_weight"
    conditioning = (
        "Preserve other predictors and the saved dependence background; average the "
        "complete linear predictor within each language using original contribution "
        "weights, apply logistic, then average languages equally. These are conditional "
        "associations on the included sample, not causal effects."
    )
    return {
        "posterior_summary": {
            "point_statistic": "median",
            "point_field": "median",
            "other_statistics": {"mean": "posterior_mean", "sd": "posterior_standard_deviation"},
            "interval": {
                "mass": 0.95,
                "construction": "equal_tailed",
                "lower_field": "q025",
                "upper_field": "q975",
                "scope": "pointwise_not_simultaneous",
                "calibration": "not_established",
                "interpretation": (
                    "Quantiles of joint posterior draws for one estimate. Distance from zero "
                    "at an interval endpoint does not measure a chance probability."
                ),
            },
            "reading": "The plotted center is median. A saved mean is a different statistic.",
        },
        "category_probability": {
            "posterior_field": "posterior",
            "unit": "probability",
            "reference_population": reference,
            "aggregation": "equal_weight_mean_over_languages_within_each_draw",
            "setting": "set_target_X_to_code_id_in_all_society_contributions",
            "conditioning": conditioning,
            "reading": (
                "Every category uses the same included languages. This is a standardized "
                "common-reference probability, not the observed or fitted fraction among "
                "languages originally belonging to that category."
            ),
        },
        "category_probability_difference": {
            "posterior_field": "posterior",
            "unit": "probability_difference",
            "direction": "to_minus_from",
            "display_unit": "percentage_points",
            "display_multiplier": 100,
            "identity_fields": {"from": "from_code_id", "to": "to_code_id"},
            "reference_population": reference,
            "aggregation": "equal_weight_mean_over_languages_within_each_draw",
            "conditioning": conditioning,
            "reading": (
                "P(to_code_id) minus P(from_code_id), computed in the same joint draw; "
                "positive means the to category is higher. Do not subtract marginal "
                "medians or intervals."
            ),
        },
    }
