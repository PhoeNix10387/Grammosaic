"""Researcher-facing evidence from a single frozen result. No new estimates."""

from copy import deepcopy
from itertools import combinations

from grammosaic.modeling.methods.method_reading import comparison_design
from grammosaic.modeling.methods.result_semantics import (
    adopted_definition, fields, matched_probability_difference, saved_quantity_semantics,
)
from grammosaic.assistant.relationship_versions import RESULT_VIEW_VERSIONS, contrast_names


def category_probability_semantics(value, saved):
    semantics = saved_quantity_semantics(value, saved)
    probability = semantics.get("category_probability")
    posterior = semantics.get("posterior_summary")
    if probability and posterior:
        setting = probability.get("setting")
        if setting == "set_target_X_to_code_id_in_all_society_contributions":
            setting = "Set the selected predictor to this category in every contribution."
        return {
            **fields(probability, "unit", "reference_population", "aggregation", "conditioning", "reading"),
            "setting": setting,
            **fields(posterior, "point_statistic", "interval"),
        }
    return None


def probability_variables(value):
    saved = (value.get("category_probabilities") or {}).get("result") or {}
    return list(dict.fromkeys(row["variable_id"] for row in saved.get("categories", [])))


def probability_reference(value, saved):
    return {
        "reference_languages": value["input"]["sample"]["languages"],
        "semantics": category_probability_semantics(value, saved),
        "support_meaning": (
            "Observed support counts describe the original observations in each category. "
            "They are not the denominator of the common-reference model probability."
        ),
    }


def category_probability_chart(value, variable_id, result_ref):
    """Read category probabilities alongside the estimand and original count support."""
    probability = value.get("category_probabilities") or {}
    saved = probability.get("result") or {}
    frozen = value["input"]
    terms = {term["variable_id"]: term for term in frozen.get("terms", [])}
    available = probability_variables(value)
    if variable_id is None:
        if len(available) != 1:
            return {
                "status": "select_variable" if available else "unavailable",
                "available_variable_ids": available,
                **fields(probability, "reason"),
            }
        variable_id = available[0]
    if variable_id not in available:
        return {"status": "unavailable", "available_variable_ids": available}
    term = terms.get(variable_id, {})
    labels = {
        level["code_id"]: level.get("label") or level["code_id"] for level in term.get("levels", [])
    }
    outcome = frozen["outcome"]
    return {
        "status": "complete",
        "variable_id": variable_id,
        "variable_label": term.get("label")
        or next(
            (
                item["name"]
                for item in frozen.get("measurements", [])
                if item["variable_id"] == variable_id
            ),
            None,
        ),
        "outcome_name": outcome.get("name"),
        "event": fields(outcome["event"], "code_id", "label", "definition"),
        **probability_reference(value, saved),
        "comparison_design": comparison_design(frozen.get("specification")),
        "estimates": [
            {
                "code_id": row["code_id"],
                "label": labels.get(row["code_id"], row["code_id"]),
                **fields(row["posterior"], "median", "q025", "q975"),
                "support": (row.get("observation_support") or {}).get("total"),
                **(
                    {
                        "evidence_ref": f"{result_ref}/category_probabilities/result/categories/{index}"
                    }
                    if result_ref
                    else {}
                ),
            }
            for index, row in enumerate(saved["categories"])
            if row["variable_id"] == variable_id
        ],
    }


def selected_result_reading(snapshot, root=None):
    """Present selected evidence once; located reads address the frozen attachment."""
    owned = snapshot["value"]
    value = owned["value"]
    frozen = value["input"]
    meaning = value.get("quantity_semantics") or {}
    result = {
        "plan_id": owned["binding"]["analysis_plan"],
        "frozen_input_read": {"tool": "analysis.input", "arguments": {
            "input_job_id": owned["binding"]["analysis_input_job"],
        }},
        "sample": frozen["sample"],
        "outcome": frozen["outcome"],
        "outcome_reading": owned.get("outcome_reading"),
        "outcome_definition_read": {
            "tool": "analysis.measurement",
            "arguments": {
                "input_job_id": owned["binding"]["analysis_input_job"],
                "variable_id": frozen["outcome"]["variable_id"],
            },
        },
        "whole_result_read": {
            "tool": "analysis.result",
            "arguments": {"result_id": owned["id"], "reading": "detail"},
        },
    }
    if frozen["terms"]:
        term = frozen["terms"][0]
        result["predictor"] = term
    if owned.get("contrast"):
        result["contrast"] = owned["contrast"]
        result["contrast_meaning"] = meaning.get("relationship")
        if root:
            result["contrast_ref"] = root + "/value/contrast"
    if snapshot.get("family_comparison") is not None:
        result["family_comparison"] = snapshot["family_comparison"]
        result["family_support"] = value.get("family_support", [])
        if root:
            result["family_comparison_ref"] = root + "/family_comparison"
    rows = snapshot.get("category_differences") or []
    if rows:
        saved = value["category_probabilities"]["result"]
        difference = meaning.get("category_probability_difference") or {}
        summary = meaning.get("posterior_summary") or {}
        result["comparison"] = {
            **fields(
                difference,
                "reference_population",
                "aggregation",
                "direction",
                "unit",
                "display_multiplier",
                "display_unit",
                "conditioning",
            ),
            **fields(summary, "point_statistic", "interval"),
            "cells": [
                {**row, **({"evidence_ref": f"{root}/category_differences/{i}"} if root else {})}
                for i, row in enumerate(rows)
            ],
        }
        result["endpoints"] = [
            {
                **row,
                **(
                    {
                        "evidence_ref": f"{root}/value/value/category_probabilities/result/categories/{i}"
                    }
                    if root
                    else {}
                ),
            }
            for i, row in enumerate(saved["categories"])
        ]
        result["support_meaning"] = (
            "Endpoint support counts observed category members. Each modeled probability averages over the same included languages."
        )
        result["chart_read"] = {
            "tool": "analysis.result",
            "arguments": {
                "result_id": owned["id"],
                "reading": "category_probability",
                "variable_id": rows[0]["variable_id"],
            },
        }
    return result


def fit_findings(value, frozen_definitions):
    frozen = value["input"]
    probability = value.get("category_probabilities") or {}
    saved = probability.get("result") or {}
    terms = {term["variable_id"]: term for term in frozen["terms"]}
    measurements = []
    contrasts = []
    for item in frozen["measurements"]:
        identity = item["variable_id"]
        record = frozen_definitions[identity]
        definition = record["variable"]
        domain = definition.get("value_domain") or {}
        term = terms.get(identity, {})
        measurement = {
            "variable_id": identity,
            "role": "outcome" if identity == frozen["outcome"]["variable_id"] else "predictor",
            "name": definition["name"],
            **adopted_definition(record),
            "categories": [
                fields(row, "code", "label", "description") for row in domain.get("categories", [])
            ],
            **fields(term, "kind", "ordered_code_ids", "representation_reason"),
        }
        measurements.append(measurement)
        order = term.get("ordered_code_ids") or []
        if not order and len(term.get("levels", [])) == 2:
            order = [level["code_id"] for level in term["levels"]]
        if len(order) >= 2:
            for row in saved.get("differences", []):
                if (row["variable_id"], row["from_code_id"], row["to_code_id"]) == (
                    identity,
                    order[0],
                    order[-1],
                ):
                    contrasts.append(
                        {
                            **fields(row, "variable_id", "from_code_id", "to_code_id"),
                            **fields(row["posterior"], "median", "q025", "q975"),
                        }
                    )

    outcome = frozen["outcome"]
    return {
        "measurements": measurements,
        "event": fields(outcome["event"], "code_id", "label", "definition"),
        "complement": fields(outcome["complement"], "code_id", "label", "definition"),
        "sample": fields(
            frozen["sample"],
            "languages",
            "societies",
            "contributions",
            "weight_policy",
            "multi_society_languages",
        ),
        "comparison_design": comparison_design(frozen.get("specification")),
        "dependence_components": [
            key for key, val in (value.get("dependence") or {}).items() if val is not None
        ],
        "family_decomposition": bool(value.get("family_decomposition")),
        "family_heterogeneity": bool(value.get("family_heterogeneity")),
        "probability": {
            **fields(probability, "status", "reason"),
            **(probability_reference(value, saved) if saved.get("categories") else {}),
        },
        **fields(saved, "reference", "aggregation", "interval", "unavailable"),
        "category_estimates": [
            {
                **fields(row, "variable_id", "code_id"),
                **fields(row["posterior"], "median", "q025", "q975"),
                "support": (row.get("observation_support") or {}).get("total"),
            }
            for row in saved.get("categories", [])
        ],
        "ordered_endpoint_or_binary_differences": contrasts,
        "continuous_contrasts": [
            fields(
                curve,
                "variable_id",
                "estimand",
                "fixed_conditions",
                "unit",
                "q25",
                "q75",
                "difference",
                "difference_reason",
                "unavailable_reason",
            )
            for curve in saved.get("continuous", [])
        ],
        "fit_checks": fields(
            value.get("diagnostics") or {},
            "ok",
            "warnings",
            "posterior_predictive",
            "prior_sensitivity",
        ),
    }


def located_facts(value, result_ref):
    """Bind current relative fact pointers once; never alter the saved view."""
    if value.get("version") not in RESULT_VIEW_VERSIONS:
        raise ValueError("Unsupported relationship result view version")
    return [
        {**fact, "id": result_ref + "#/data/value" + fact["pointer"]} for fact in value["facts"]
    ]


def fact_ids(value, result_ref):
    return {fact["id"] for fact in located_facts(value, result_ref)}


def model_result(value, result_ref):
    """Lossless saved view plus issued fact identities for the explanation contract."""
    result = deepcopy(value)
    result["facts"] = located_facts(result, result_ref)
    result["contrast_names"] = contrast_names(value)
    result["category_comparisons"] = []
    decomposition = value.get("family_decomposition")
    if decomposition:
        # Keep the frozen reader's estimands and joint intervals together. No
        # marginal subtraction or synthetic overall relationship is introduced.
        result["decomposition_readout"] = {
            **{
                key: deepcopy(item)
                for key, item in decomposition.items()
                if key not in {"contrasts", "support", "reference_language_keys"}
            },
            "evidence_ref": f"{result_ref}#/data/value/family_decomposition",
            "parameter_readouts": [
                {
                    **deepcopy(parameter),
                    "evidence_ref": f"{result_ref}#/data/value/parameters/{index}",
                }
                for index, parameter in enumerate(value.get("parameters", []))
                if parameter.get("variable_id") == decomposition["focal_variable_id"]
            ],
            "contrast_readouts": [
                {
                    **deepcopy(contrast),
                    "evidence_ref": (
                        f"{result_ref}#/data/value/family_decomposition/contrasts/{index}"
                    ),
                }
                for index, contrast in enumerate(decomposition["contrasts"])
            ],
        }

    probabilities = value.get("category_probabilities", {}).get("result") or {}

    def probability_readout(saved, pointer):
        posterior = saved["posterior"]
        return {
            "statistic": "posterior_median",
            "median": posterior["median"],
            "interval": {
                "mass": 0.95,
                "construction": "equal_tailed",
                "lower": posterior["q025"],
                "upper": posterior["q975"],
            },
            "evidence_ref": (
                f"{result_ref}#/data/value/category_probabilities/result/{pointer}/posterior"
            ),
        }

    for term in value["input"].get("terms", []):
        if decomposition and term["variable_id"] == decomposition["focal_variable_id"]:
            continue  # Its complete comparisons are indexed by estimand above.
        if term["kind"] not in {"nominal", "ordinal"}:
            continue
        codes = [item["code_id"] for item in term["index_variable_mapping"]]
        labels = {
            item["code_id"]: item.get("label", item["code_id"])
            for item in term["index_variable_mapping"]
        }
        category_probabilities = [
            {
                "code_id": saved["code_id"],
                "label": labels[saved["code_id"]],
                **probability_readout(saved, f"categories/{index}"),
            }
            for index, saved in enumerate(probabilities.get("categories", []))
            if saved["variable_id"] == term["variable_id"]
        ]
        directions = []
        for index, contrast in enumerate(value["contrasts"]):
            definition = contrast["definition"]
            if (
                definition["kind"] == "category_comparison"
                and definition["variable_id"] == term["variable_id"]
            ):
                ess_matches = [
                    i
                    for i, estimate in enumerate(value.get("ess", {}).get("estimates", []))
                    if estimate.get("definition") == definition
                ]
                probability_match = matched_probability_difference(probabilities, definition)
                directions.append(
                    {
                        "numerator_code_id": definition["numerator_code_id"],
                        "denominator_code_id": definition["denominator_code_id"],
                        "target_code_id": definition["numerator_code_id"],
                        "target_label": labels[definition["numerator_code_id"]],
                        "reference_code_id": definition["denominator_code_id"],
                        "reference_label": labels[definition["denominator_code_id"]],
                        "probability_difference": (
                            {
                                "operation": "target_minus_reference",
                                "from_code_id": definition["denominator_code_id"],
                                "to_code_id": definition["numerator_code_id"],
                                **probability_readout(
                                    probability_match[1],
                                    f"differences/{probability_match[0]}",
                                ),
                            }
                            if probability_match is not None
                            else None
                        ),
                        "contrast_name": f"/contrasts/{index}",
                        "evidence_ref": f"{result_ref}#/data/value/contrasts/{index}",
                        # Keep values beside their direction and matched definition;
                        # the estimate arrays need not have the same ordering.
                        "saved_estimates": {
                            key: deepcopy(contrast[key])
                            for key in ("log_odds", "odds_ratio", "interval")
                            if key in contrast
                        },
                        "matched_ess": (
                            deepcopy(value["ess"]["estimates"][ess_matches[0]])
                            if len(ess_matches) == 1
                            else None
                        ),
                        # Locate the original estimate, including its unavailable reason.
                        # Never borrow a marginal estimate or derive the reverse direction.
                        "ess_evidence_ref": (
                            f"{result_ref}#/data/value/ess/estimates/{ess_matches[0]}"
                            if len(ess_matches) == 1
                            else None
                        ),
                    }
                )
        pairs = [
            {
                "code_ids": [a, b],
                "directions": [
                    direction
                    for direction in directions
                    if {direction["numerator_code_id"], direction["denominator_code_id"]} == {a, b}
                ],
            }
            for a, b in combinations(codes, 2)
        ]
        result["category_comparisons"].append(
            {
                "variable_id": term["variable_id"],
                "code_ids": codes,
                "category_probabilities": category_probabilities,
                "pair_count": len(pairs),
                "expected_direction_count": 2 * len(pairs),
                "saved_direction_count": len(directions),
                "complete": len(directions) == 2 * len(pairs)
                and all(
                    {(d["numerator_code_id"], d["denominator_code_id"]) for d in pair["directions"]}
                    == {
                        (pair["code_ids"][0], pair["code_ids"][1]),
                        (pair["code_ids"][1], pair["code_ids"][0]),
                    }
                    for pair in pairs
                ),
                "pairs": pairs,
            }
        )
    return result
