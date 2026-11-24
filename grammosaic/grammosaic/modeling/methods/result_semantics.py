"""Reading metadata for saved quantities; no posterior calculation or transformation."""


def result_quantity_semantics():
    """Keep result readers, exports and native figures on the same saved definitions.

    Collection pointers are relative to ResultView. They identify original structured
    values for code.execute input_refs, rather than numbers to copy from prose.
    """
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
            },
            "reading": "The plotted center is median. A saved mean is a different statistic.",
        },
        "relationship": {
            "collection_pointer": "/contrasts",
            "posterior_fields": {"log_odds": "log_odds", "odds_ratio": "odds_ratio"},
            "units": {"log_odds": "log_odds", "odds_ratio": "ratio"},
            "direction": "numerator_relative_to_denominator",
            "log_odds_operation": "numerator_minus_denominator",
            "odds_ratio_operation": "numerator_over_denominator",
            "category_identity_fields": {
                "from": "definition.denominator_code_id",
                "to": "definition.numerator_code_id",
            },
            "continuous_increment_fields": ["definition.original_delta", "definition.unit"],
            "reading": (
                "For categories, log-odds is numerator minus denominator and OR is "
                "numerator odds divided by denominator odds. Read these saved identities "
                "rather than inferring direction from array order or a pair label. For "
                "continuous X use the saved increment and unit. Other model terms stay fixed."
            ),
        },
        "category_probability": {
            "collection_pointer": "/category_probabilities/result/categories",
            "posterior_field": "posterior",
            "unit": "probability",
            "reference_population": reference,
            "setting": "set_target_X_to_code_id_in_all_society_contributions",
            "conditioning": conditioning,
            "reading": (
                "Every category uses the same included languages. This is a standardized "
                "common-reference probability, not the observed or fitted fraction among "
                "languages originally belonging to that category."
            ),
        },
        "category_probability_difference": {
            "collection_pointer": "/category_probabilities/result/differences",
            "posterior_field": "posterior",
            "unit": "probability_difference",
            "direction": "to_minus_from",
            "identity_fields": {"from": "from_code_id", "to": "to_code_id"},
            "reference_population": reference,
            "conditioning": conditioning,
            "reading": (
                "P(to_code_id) minus P(from_code_id), computed in the same joint draw; "
                "positive means the to category is higher. Do not subtract marginal "
                "medians or intervals."
            ),
        },
        "continuous_probability": {
            "collection_pointer": "/category_probabilities/result/continuous",
            "posterior_field": "points[].posterior",
            "unit": "probability",
            "reference_population": "saved_curve_reference_languages_equal_weight",
            "conditioning": conditioning,
            "reading": (
                "Read each curve's estimand, unit, fixed_conditions, support and "
                "reference_language_keys (included languages for an overall curve). "
                "Within/between curves retain their saved layer-specific conditioning "
                "and reference languages."
            ),
        },
        "continuous_probability_difference": {
            "collection_pointer": "/category_probabilities/result/continuous",
            "posterior_field": "difference",
            "unit": "probability_difference",
            "direction": "q75_minus_q25",
            "reference_population": "saved_curve_reference_languages_equal_weight",
            "reading": (
                "P(saved Q75) minus P(saved Q25), in the same joint draw. Use that "
                "curve's actual unit, fixed_conditions, reference languages and support; "
                "different layer increments do not directly rank relationship strength."
            ),
        },
        "decomposition_relationship": {
            "collection_pointer": "/family_decomposition/contrasts",
            "posterior_fields": {"log_odds": "log_odds", "odds_ratio": "odds_ratio"},
            "units": {"log_odds": "log_odds", "odds_ratio": "ratio"},
            "category_direction": "to_minus_from",
            "layer_difference": "between_minus_within",
            "reading": (
                "Read the saved estimand and conditioning. For between_minus_within, "
                "log-odds is between minus within and its exponential is OR_between / "
                "OR_within, not a probability or a comparison of named families."
            ),
        },
    }
