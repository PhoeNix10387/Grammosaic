"""Freeze the addressed part of an owned result, preserving its scientific coordinates."""

from grammosaic.modeling.methods.result_semantics import fields, saved_quantity_semantics


def select_result(owned, request, differences, outcome_reading, family=None):
    """Reuse exact saved posterior rows. The selection has its own local row addresses."""
    value = owned["value"]
    frozen = value["input"]
    plan = owned["plan"]
    binding = {
        "analysis_contract": plan["specification"]["version"],
        "analysis_plan": plan["id"],
        "analysis_revision": plan["revision"],
        "analysis_input_job": owned["input_job_id"],
        "analysis_input_id": frozen["input_id"],
        "analysis_result": owned["id"],
        "analysis_content_result_id": value["result_id"],
    }
    contrast = (
        value["contrasts"][request.contrast_index] if request.contrast_index is not None else None
    )
    variable = (
        request.category_difference_selection.variable_id
        if request.category_difference_selection
        else None
    )
    if contrast:
        variable = contrast["definition"]["variable_id"]
    codes = {row[key] for row in differences for key in ("from_code_id", "to_code_id")}
    if contrast:
        codes.update(
            contrast["definition"].get(k) for k in ("numerator_code_id", "denominator_code_id")
        )
    if family:
        from grammosaic.modeling.methods.family_comparisons import contrast_codes

        variable = family["focal_variable_id"]
        family_terms = value.get("family_heterogeneity") or {}
        if family_terms.get("kind"):
            codes.update(
                contrast_codes(
                    family_terms["kind"], family_terms["codes"], family["comparison"]["contrast_id"]
                )
                or []
            )
    terms = []
    for term in frozen["terms"]:
        if term["variable_id"] != variable:
            continue
        name = term.get("label") or next(
            (
                item.get("name")
                for item in frozen.get("measurements", [])
                if item["variable_id"] == variable
            ),
            None,
        )
        terms.append(
            {
                **fields(term, "variable_id", "unit"),
                "label": name,
                "levels": [
                    fields(level, "code_id", "label")
                    for level in term.get("levels", [])
                    if level["code_id"] in codes
                ],
            }
        )
    outcome = frozen["outcome"]
    scope = {
        "input_id": frozen["input_id"],
        "sample": fields(frozen["sample"], "languages", "societies", "contributions"),
        "outcome": {
            **fields(outcome, "variable_id", "name", "unit"),
            **{
                k: fields(outcome[k], "code_id", "label", "definition")
                for k in ("event", "complement")
                if isinstance(outcome.get(k), dict)
            },
        },
        "terms": terms,
    }
    saved = (value.get("category_probabilities") or {}).get("result") or {}
    meaning = saved_quantity_semantics(value, saved)
    quantities = {"result_id": value["result_id"], "input": scope}
    if family:
        roots = {family["comparison"].get(key) for key in ("family_root", "comparison_family_root")}
        support = (value.get("family_heterogeneity") or {}).get("support") or []
        quantities["family_support"] = [
            fields(member, "family_root", "family_name", "languages", "contributions")
            for member in support
            if member["family_root"] in roots
        ]
    if differences:
        quantities["quantity_semantics"] = fields(
            meaning, "posterior_summary", "category_probability", "category_probability_difference"
        )
        quantities["category_probabilities"] = {
            "result": {
                "input_id": frozen["input_id"],
                "result_id": value["result_id"],
                "categories": [
                    {
                        **fields(row, "variable_id", "code_id", "posterior"),
                        "observation_support": fields(
                            row.get("observation_support") or {}, "total"
                        ),
                    }
                    for row in saved.get("categories", [])
                    if row["variable_id"] == variable and row["code_id"] in codes
                ],
            }
        }
    if contrast:
        quantities.setdefault("quantity_semantics", {}).update(
            fields(meaning, "relationship", "posterior_summary")
        )
    if "quantity_semantics" in quantities:
        quantities["quantity_semantics"] = {
            key: {k: v for k, v in definition.items() if k != "collection_pointer"}
            for key, definition in quantities["quantity_semantics"].items()
        }
    return {
        "scope": "selection",
        "id": owned["id"],
        "binding": binding,
        "value": quantities,
        "contrast": contrast,
        "outcome_reading": outcome_reading,
    }
