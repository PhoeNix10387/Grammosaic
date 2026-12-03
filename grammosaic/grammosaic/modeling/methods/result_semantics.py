"""Reading metadata for saved quantities; no posterior calculation or transformation."""


def result_quantity_semantics(category=None):
    """Keep result readers, exports and native figures on the same saved definitions.

    Collection pointers are relative to ResultView. They identify original structured
    values for code.execute input_refs, rather than numbers to copy from prose.
    """
    from research_methods.models.binary.probability_types import category_quantity_semantics

    if category is None:
        category = category_quantity_semantics()
    conditioning = category["category_probability"]["conditioning"]
    return {
        **category,
        "category_probability": {
            **category["category_probability"],
            "collection_pointer": "/category_probabilities/result/categories",
        },
        "category_probability_difference": {
            **category["category_probability_difference"],
            "collection_pointer": "/category_probabilities/result/differences",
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


def fields(record, *keys):
    return {key: record[key] for key in keys if key in record}


def definition_summary(text):
    # Grambank publishes a named Summary alongside its procedure and bibliography.
    import re

    summary = re.search(r"^## +Summary[^\S\n]*\n(.*?)(?=^#{1,2} |\Z)", text or "", re.M | re.S)
    return summary[1].strip() if summary else text


def adopted_definition(record):
    """Carry the frozen source meaning and the interpretation actually used in the fit."""
    return {
        "definition": definition_summary(record["variable"].get("definition")),
        "adopted_interpretations": [
            {
                **fields(reading, "statement", "known_information", "unresolved_information"),
                "category_rules": [
                    fields(
                        rule,
                        "code",
                        "semantic",
                        "basis",
                        "known_information",
                        "unresolved_information",
                    )
                    for rule in reading.get("category_rules", [])
                ],
            }
            for reading in record.get("interpretations", [])
        ],
    }


def saved_quantity_semantics(value, saved):
    """Resolve the quantity contract attached to the saved result format."""
    semantics = value.get("quantity_semantics") or {}
    if not semantics and saved.get("version") == "sample-category-probabilities-v1":
        semantics = result_quantity_semantics()
    return semantics


def matched_probability_difference(probabilities, definition):
    """Locate the unique saved estimate for the selected category direction."""
    if definition["kind"] != "category_comparison":
        return None
    matches = [
        (index, estimate)
        for index, estimate in enumerate(probabilities.get("differences", []))
        if estimate["variable_id"] == definition["variable_id"]
        and estimate["from_code_id"] == definition["denominator_code_id"]
        and estimate["to_code_id"] == definition["numerator_code_id"]
    ]
    return matches[0] if len(matches) == 1 else None
