"""Frozen model inputs, sample support, estimates and comparisons."""

from .analysis_evidence import evidence_read
from .operation_feedback import execution_receipt_view


def _result_directories(view, result_ref, detail_reads):
    """Keep derived directory counts and locate only actual saved arrays."""
    pair_reads = {
        pointer: detail_reads[pointer]
        for pointer in ("/contrasts", "/category_probabilities/result/differences")
        if pointer in detail_reads
    }
    for group in view["category_comparisons"]:
        # Endpoint estimates already appear with their observed support under
        # category_probabilities. The comparison directory adds pair coverage.
        group.pop("category_probabilities")
        group["pairs"] = {
            "state": "not_expanded",
            "records": len(group["pairs"]),
            "reads": pair_reads,
        }
    reference = result_ref + "#/data/value/facts"
    view["facts"] = {
        "state": "not_expanded",
        "records": len(view["facts"]),
        "evidence_ref": reference,
    }
    detail_reads["/facts"] = evidence_read(reference)


def _analysis_source_reads(input_view, input_job_id, *, result_id=None, preparation=None):
    """Locate existing owned readers from actual handles, never from content hashes."""
    if input_job_id is None:
        return {}
    reads = {
        "input": {
            "tool": "analysis.input",
            "arguments": {"input_job_id": input_job_id},
            "returns": "Frozen specification, scope, event coding, sample totals and exclusion "
            "reasons in data.value; original population_id/matching_id in data.value.bindings; "
            "preparation identity in data.plan.preparation. Preserve these binding IDs before "
            "reading installed matching profiles; current installation is not automatically "
            "the original input's evidence. Exclusion "
            "reason counts may overlap and are not a sequential sample flow.",
        },
        "measurements": [
            {
                "variable_id": measurement["variable_id"],
                "tool": "analysis.measurement",
                "arguments": {
                    "input_job_id": input_job_id,
                    "variable_id": measurement["variable_id"],
                },
                "returns": "data.value.variable is the exact frozen MeasurementDefinition: name, "
                "definition, value_domain (original categories, labels, descriptions and unit), "
                "source evidence and derivation. interpretations records the meanings actually "
                "adopted for this input. Read these before explaining categories; current "
                "material interpretations do not relabel this input.",
            }
            for measurement in input_view.get("measurements", [])
        ],
        "contributions": {
            "tool": "analysis.contributions",
            "arguments": {"input_job_id": input_job_id, "offset": 0, "limit": 20, "scope": None},
            "returns": "data.value.coverage summarizes all final frozen contributions before "
            "pagination by family and society Area. coverage.by_family retains original root "
            "keys and frozen labels (null when no unique recorded name is available). Rows "
            "retain original language/society identities, values, 1/n_societies weights and "
            "source locators. These are the "
            "modeled sample, not the exploratory pairwise sample or independent society outcomes.",
        },
        "prior_predictive": {
            "tool": "analysis.predictive",
            "arguments": {"input_job_id": input_job_id, "kind": "prior", "result_id": None},
            "returns": "Saved prior check or explicit not_performed; no calculation.",
        },
    }
    if input_view.get("sample_formation"):
        reads["sample_formation"] = {
            "tool": "analysis.contributions",
            "arguments": {"input_job_id": input_job_id, "stage": "wide_rows"},
            "returns": "Frozen members, original row locators and reasons. Choose a stage from sample_formation.stages.",
        }
    if result_id is not None:
        reads["posterior_predictive"] = {
            "tool": "analysis.predictive",
            "arguments": {
                "input_job_id": input_job_id,
                "kind": "posterior",
                "result_id": result_id,
            },
            "returns": "data.value.groups gives the overall observed rate and predictive "
            "intervals. group_overview and check_overview show coverage and highlights. "
            "Use group_detail_read or a selected check's detail_read for original local "
            "statistics and denominators. not_performed means there is no saved check.",
        }
    if preparation is not None:
        specification = input_view["specification"]
        reads["source_provenance"] = {
            "tool": "data.wide_schema",
            "arguments": {
                "preparation_job_id": preparation["preparation_job_id"],
                "query": {},
            },
            "returns": "data.value.value retains the original wide header's sources, "
            "population_id, matching_id, society_collection_id and y_rule. To inspect a "
            "matching profile through code.execute files kind=matching, first retain these "
            "original IDs and the input's bindings; verify returned population.id and matching.id "
            "equal them before using installed profile rules, candidates or source metadata. "
            "An unmatched installed identity is not evidence for this saved input; do not "
            "re-pair or substitute current assets. This schema read does not run matching.",
        }
        reads["source_population"] = {
            "tool": "data.wide_summary",
            "arguments": {
                "preparation_job_id": preparation["preparation_job_id"],
                "query": {
                    "variable_ids": [
                        specification["y_id"],
                        *[term["variable_id"] for term in specification["terms"]],
                    ],
                    "scope": specification["scope"],
                },
            },
            "returns": "Prepared population, pairing and per-variable/joint availability within "
            "the adopted model scope before model validation. Read its denominator: the prepared "
            "population is already conditioned on usable Y, not the whole source database. "
            "Compare with the frozen final sample; these are different populations.",
        }
    return reads


def pairwise_interval_counts(rows):
    """Separate displayed directions from distinct unordered category comparisons."""
    groups = {}
    for row in rows:
        endpoints = (row.get("from_code_id"), row.get("to_code_id"))
        interval = row.get("posterior") or {}
        lower, upper = interval.get("q025"), interval.get("q975")
        if None in endpoints or endpoints[0] == endpoints[1] or lower is None or upper is None:
            continue
        pairs, directions = groups.setdefault(row["variable_id"], ({}, {}))
        excluded = lower > 0 or upper < 0
        directions[endpoints] = excluded
        pair = tuple(sorted(endpoints))
        pairs[pair] = pairs.get(pair, False) or excluded
    return [
        {"variable_id": variable, "pairs_with_interval": len(pairs),
         "pairs_excluding_zero": sum(pairs.values()), "directions_with_interval": len(directions),
         "directions_excluding_zero": sum(directions.values())}
        for variable, (pairs, directions) in groups.items()
    ]


def _paired_probability_read(value, result_ref, variable_id=None):
    """A marginal overview can point straight to the frozen joint differences."""
    from grammosaic.assistant.workflows.result_reading import saved_quantity_semantics

    saved = (value.get("category_probabilities") or {}).get("result") or {}
    rows = saved.get("differences") or []
    if not any(variable_id is None or row["variable_id"] == variable_id for row in rows):
        return {}
    meaning = saved_quantity_semantics(value, saved).get("category_probability_difference") or {}
    pointer = "/category_probabilities/result/differences"
    return {
        "saved_pairwise_differences": {
            **{key: meaning[key] for key in ("unit", "direction") if key in meaning},
            "interval_counts": pairwise_interval_counts(
                row for row in rows if variable_id is None or row["variable_id"] == variable_id
            ),
            "read": evidence_read(result_ref + "#/data/value" + pointer),
        }
    }


def model_result_feedback(result, data, value):
    if (result.get("input") or {}).get("reading") == "category_probability":
        from grammosaic.assistant.workflows.result_reading import category_probability_chart

        chart = category_probability_chart(
            value, result["input"].get("variable_id"), result["result_ref"] + "#/data/value"
        )
        if chart["status"] == "complete":
            chart.update(_paired_probability_read(value, result["result_ref"], chart["variable_id"]))
        return {
            **result,
            "data": {
                **chart,
                **(
                    {"outcome_reading": data["outcome_reading"]}
                    if data.get("outcome_reading")
                    else {}
                ),
            },
            "binding": data["binding"],
        }
    if data.get("findings") is not None:
        return {
            **result,
            "data": {**data["findings"], **_paired_probability_read(value, result["result_ref"])},
            "binding": data["binding"],
            "full_result_read": {
                "tool": "analysis.result",
                "arguments": {
                    "result_id": data["binding"]["analysis_result"],
                    "reading": "detail",
                },
            },
        }
    from grammosaic.assistant.workflows.result_reading import model_result

    view = model_result(value, result["result_ref"])
    detail_reads = {}
    base = result["result_ref"] + "#/data/value"

    def defer(parent, field, pointer, *, collection=list):
        if not isinstance(parent.get(field), collection):
            return
        reference = base + pointer
        parent[field] = {
            "state": "not_expanded",
            "records": len(parent[field]),
            "evidence_ref": reference,
        }
        detail_reads[pointer] = evidence_read(reference)

    frozen = view["input"]
    specification = frozen.get("specification")
    if specification is not None:
        from grammosaic.modeling.methods.method_reading import comparison_design

        view["comparison_design"] = comparison_design(specification)
        # Result readers already have the outcome, bindings and resolved terms.
        frozen["specification"] = execution_receipt_view(
            {
                key: specification[key]
                for key in (
                    "observation_model",
                    "society_collection_id",
                    "scope",
                    "intercept_prior",
                    "parameters",
                    "family_heterogeneity",
                    "family_decomposition",
                )
                if key in specification
            },
            base + "/input/specification",
        )
        detail_reads["/input/specification"] = evidence_read(base + "/input/specification")
    _term_overview(frozen, "/input", base, detail_reads, defer)

    # Point-level numerical arrays are original evidence, not useful default
    # overview context. Preserve their scope/count and exact expansion paths.
    for parent, field, pointer in (
        (view["input"], "planned_contrasts", "/input/planned_contrasts"),
        (view, "contrasts", "/contrasts"),
        (
            view["input"].get("design", {}),
            "fixed_part_prior_predictive",
            "/input/design/fixed_part_prior_predictive",
        ),
        (
            (view.get("ess") or {}).get("conditions", {}),
            "language_points",
            "/ess/conditions/language_points",
        ),
        (view.get("ess") or {}, "estimates", "/ess/estimates"),
        (view.get("ess") or {}, "parameter_estimates", "/ess/parameter_estimates"),
        (view.get("ess") or {}, "targets", "/ess/targets"),
    ):
        defer(parent, field, pointer)
    probabilities = (view.get("category_probabilities") or {}).get("result") or {}
    difference_pointer = "/category_probabilities/result/differences"
    differences = probabilities.get("differences")
    if isinstance(differences, list):
        defer(probabilities, "differences", difference_pointer)
        direction_fields = ["variable_id", "from_code_id", "to_code_id"]
        probabilities["differences"].update(
            direction_fields=[*direction_fields, "estimate_ref"],
            directions=[
                [*(row[key] for key in direction_fields), f"{base}{difference_pointer}/{index}"]
                for index, row in enumerate(differences)
            ],
            interval_counts=pairwise_interval_counts(differences),
            interval_scope="Individual posterior intervals. Reversing a pair changes its sign. "
                           "These counts do not estimate a null false-positive rate.",
        )
    defer(
        probabilities,
        "provenance",
        "/category_probabilities/result/provenance",
        collection=dict,
    )
    for section, support_key in (
        ("categories", "observation_support"),
        ("continuous", "contrast_support"),
    ):
        for index, item in enumerate(probabilities.get(section, [])):
            support = item.get(support_key) or {}
            pointer = f"/category_probabilities/result/{section}/{index}"
            for group in ("by_family", "by_society_area"):
                defer(support, group, f"{pointer}/{support_key}/{group}", collection=dict)
            if section == "continuous":
                for field in ("points", "reference_language_keys"):
                    defer(item, field, pointer + "/" + field)
    _result_directories(view, result["result_ref"], detail_reads)
    heterogeneity = view.get("family_heterogeneity")
    if isinstance(heterogeneity, dict):
        defer(heterogeneity, "support", "/family_heterogeneity/support")
    # Keep ranks, parameter directions, scales and support limitations visible;
    # row matrices and member identities remain exact saved evidence on demand.
    for parent, pointer in (
        (
            view["input"].get("design", {}).get("family_decomposition"),
            "/input/design/family_decomposition",
        ),
        (
            (view.get("family_decomposition") or {}).get("support"),
            "/family_decomposition/support",
        ),
    ):
        if not isinstance(parent, dict):
            continue
        for field in (
            "between_values",
            "within_values",
            "language_values",
            "language_keys",
            "language_family_roots",
            "family_support",
        ):
            defer(parent, field, pointer + "/" + field)
    decomposition = view.get("family_decomposition")
    if isinstance(decomposition, dict):
        # The same joint estimates, directions and identification warnings
        # are already shown in decomposition_readout.contrast_readouts.
        # Keep one numeric representation and the exact saved array reader.
        defer(decomposition, "contrasts", "/family_decomposition/contrasts")
        defer(
            decomposition,
            "reference_language_keys",
            "/family_decomposition/reference_language_keys",
        )
    return {
        **result,
        "data": view,
        **({"binding": data["binding"]} if "binding" in data else {}),
        "projection": "analysis_result_overview",
        "detail_reads": detail_reads,
        "reading_note": "The overview shows endpoint probability summaries, diagnostics, "
        "and the adopted input's identity, sample, outcome and design. Use detail_reads for "
        "the full frozen specification, support, contrasts, probability differences, ESS "
        "and original facts with their citation IDs. Each estimate_ref in differences.directions "
        "opens that direction’s original estimate. "
        "quantity_semantics defines the saved statistic, comparison direction, units "
        "and reference population; use the original collection pointers as code.execute "
        "input_refs instead of transcribing values into code. Native report figures "
        "derive their numerical captions from these same definitions. "
        "Unexpanded or unavailable estimates do not mean no association.",
        **(
            {
                "method_read": {
                    "tool": "evidence.result",
                    "arguments": {"result_ref": result["result_ref"] + "#/data/method"},
                }
            }
            if "method" in data
            else {}
        ),
        "source_reads": _analysis_source_reads(
            value["input"],
            data.get("binding", {}).get("analysis_input_job"),
            result_id=data.get("binding", {}).get("analysis_result"),
        ),
    }


def model_plan_feedback(result, value):
    return {
        **result,
        "data": value,
        "method_read": {
            "tool": "evidence.result",
            "arguments": {"result_ref": result["result_ref"] + "#/data/method"},
        },
    }


def _term_overview(frozen, prefix, base, detail_reads, defer):
    for index, term in enumerate(frozen.get("terms", [])):
        pointer = f"{prefix}/terms/{index}"
        if isinstance(term.get("levels"), list):
            term["levels"] = [
                {key: level[key] for key in ("code_id", "label") if key in level}
                for level in term["levels"]
            ]
            detail_reads[pointer + "/levels"] = evidence_read(base + pointer + "/levels")
        for support_index, support in enumerate(term.get("category_support") or []):
            defer(
                support,
                "contribution_indices",
                pointer + f"/category_support/{support_index}/contribution_indices",
            )
        defer(term.get("centered_prior") or {}, "covariance", pointer + "/centered_prior/covariance")
        defer(term.get("distribution") or {}, "points", pointer + "/distribution/points")

def model_input_feedback(result, name, data, value):
    from copy import deepcopy

    owned = deepcopy(value)
    view = owned["value"]
    detail_reads = {}

    def defer(parent, field, pointer):
        if not isinstance(parent, dict) or not isinstance(parent.get(field), list):
            return
        reference = result["result_ref"] + "#/data/value/value" + pointer
        parent[field] = {
            "state": "not_expanded",
            "records": len(parent[field]),
            "evidence_ref": reference,
        }
        detail_reads[pointer] = {
            "tool": "evidence.result",
            "arguments": {"result_ref": reference},
        }

    source_reads = {}
    if name == "analysis.input":
        base = result["result_ref"] + "#/data/value"
        plan = owned.get("plan") or {}
        source_reads = _analysis_source_reads(
            view, (owned.get("job") or {}).get("id"), preparation=plan.get("preparation")
        )
        for field in ("specification", "workspace_plan"):
            if field in plan:
                # The plan is a separate, editable object. Its full specification
                # can differ from the frozen specification used for this input.
                plan[field] = evidence_read(base + "/plan/" + field)
        specification = view.get("specification")
        if isinstance(specification, dict):
            spec_ref = base + "/value/specification"
            overview = execution_receipt_view(specification, spec_ref)
            if "terms" in overview:
                overview["terms"] = evidence_read(spec_ref + "/terms")
            view["specification"] = overview
        _term_overview(view, "", base + "/value", detail_reads, defer)

    # Support decisions need the actual counts, ranks, priors and limitations,
    # not every row of the unchanged design or every possible contrast at once.
    # Keep the full original artifact; explicit detail reads return it unchanged.
    design = view.get("design")
    defer(design, "fixed_part_prior_predictive", "/design/fixed_part_prior_predictive")
    defer(view, "planned_contrasts", "/planned_contrasts")
    decomposition = design.get("family_decomposition") if isinstance(design, dict) else None
    for field in (
        "between_values",
        "within_values",
        "language_values",
        "language_keys",
        "language_family_roots",
        "family_support",
    ):
        defer(decomposition, field, "/design/family_decomposition/" + field)
    return {
        **result,
        "data": owned if name == "analysis.input" else {**data, "value": owned},
        "projection": "analysis_input_overview",
        "detail_reads": detail_reads,
        "source_reads": source_reads,
    }


def model_sample_feedback(result, name, value):
    owned = dict(value)
    brief = dict(owned["value"])
    fields = {
        "data.wide_summary": ("family_languages", "area_societies"),
        "data.availability": ("pairs", "languages"),
        "inclusion.result": ("by_family", "by_area"),
    }[name]
    additional_reads = []
    for field in fields:
        if field in brief:
            records = brief.pop(field)
            additional_reads.append(
                {
                    "content": field,
                    "records": len(records),
                    "tool": "evidence.result",
                    "arguments": {
                        "result_ref": result["result_ref"] + "#/data/value/value/" + field
                    },
                }
            )
    if name == "data.availability":
        additional_reads.insert(
            0,
            {
                "content": "Population counts by variable status and joint availability",
                "tool": "data.wide_summary",
                "arguments": result.get("input", {}),
            },
        )
    owned["value"] = brief
    return {**result, "data": owned, "additional_reads": additional_reads}


def model_comparison_feedback(result, data, value):
    from research_methods.method_references import method_references

    owned = dict(value)
    comparison = dict(owned["value"])
    if (result.get("input") or {}).get("reading", "scores") == "scores":
        from .result_reading import fields

        root = result["result_ref"] + "#/data/value/value"
        overview = fields(comparison, "comparable", "reasons", "elpd_new_minus_old",
                          "paired_se", "score_semantics", "limitations")
        if comparison.get("elpd_new_minus_old") is not None:
            overview["method_references"] = method_references("loo")
        details = {}
        for side in ("old", "new"):
            original = comparison[side]
            frozen = original.get("input") or {}
            spec = frozen.get("specification") or {}
            loo = original.get("loo") or {}
            endpoint = fields(original, "result_id")
            endpoint["input"] = {
                **fields(frozen, "input_id"), "sample": fields(frozen.get("sample") or {},
                    "languages", "societies", "contributions"),
                "outcome": fields(frozen.get("outcome") or {}, "name", "variable_id", "unit"),
                "predictors": [term["variable_id"] for term in spec.get("terms", []) if "variable_id" in term],
            }
            endpoint["loo"] = {**fields(loo, "status"), "result": fields(loo.get("result") or {},
                "elpd_loo", "looic", "p_loo", "mcse_elpd_loo",
                "observations", "observation_unit", "method", "reliable", "bad_pareto_k_count",
                "nonfinite_pareto_k_count", "pareto_k_threshold")}
            handle = owned["left" if side == "old" else "right"]["result_id"]
            endpoint["model_read"] = {"tool": "analysis.result", "arguments": {"result_id": handle, "reading": "detail"}}
            overview[side] = endpoint
            details[side] = evidence_read(root + "/" + side)
        for key in ("differences", "pointwise"):
            if key in comparison:
                details[key] = {"records": len(comparison[key]), **evidence_read(root + "/" + key)}
        overview["changed_fields"] = [item["field"] for item in comparison.get("differences", [])]
        return {**result, "data": {**data, "value": {**owned, "value": overview}}, "detail_reads": details}
    detail_reads = {}
    for side in ("old", "new"):
        saved = comparison[side]
        overview = {
            k: v
            for k, v in saved.items()
            if k
            in {
                "version",
                "result_id",
                "diagnostics",
                "loo",
                "parameters",
                "read_only",
                "new_calculation",
                "authorization_record_matches_input",
            }
        }
        if "input" in saved:
            overview["input"] = {
                k: v
                for k, v in saved["input"].items()
                if k
                in {
                    "version",
                    "input_id",
                    "contract",
                    "specification",
                    "bindings",
                    "outcome",
                    "sample",
                    "limitations",
                }
            }
        decomposition = saved.get("family_decomposition")
        if decomposition is not None:
            overview["family_decomposition"] = {
                k: v
                for k, v in decomposition.items()
                if k not in {"support", "reference_language_keys"}
            }
            if "support" in decomposition:
                overview["family_decomposition"]["support"] = {
                    k: v
                    for k, v in decomposition["support"].items()
                    if k
                    not in {
                        "between_values",
                        "within_values",
                        "language_values",
                        "language_keys",
                        "language_family_roots",
                        "family_support",
                    }
                }
        comparison[side] = overview
        detail_reads[side] = {
            "tool": "evidence.result",
            "arguments": {"result_ref": result["result_ref"] + "#/data/value/value/" + side},
        }
    if "pointwise" in comparison:
        points = comparison.pop("pointwise")
        detail_reads["pointwise"] = {
            "records": len(points),
            "tool": "evidence.result",
            "arguments": {"result_ref": result["result_ref"] + "#/data/value/value/pointwise"},
        }
    if "parameters" not in comparison["old"] and "parameters" not in comparison["new"]:
        for side, original in (("old", "left"), ("new", "right")):
            detail_reads[side] = {
                "tool": "analysis.result",
                "arguments": {"result_id": owned[original]["result_id"], "reading": "detail"},
            }
    score_scope = (
        "Paired predictive differences use the sign new minus old. score_semantics specifies "
        "how the held-out scores were combined and what paired_se measures."
        if comparison.get("comparable") else
        "No paired predictive difference is available. Read reasons for the comparison boundary."
    )
    owned["value"] = comparison
    return {**result, "data": {**data, "value": owned}, "reading_note": score_scope, "detail_reads": detail_reads}
