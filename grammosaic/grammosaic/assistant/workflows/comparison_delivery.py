"""Accept a common-sample synthesis against the original branch and pair reads."""

from grammosaic.assistant.workflows.contracts import DeliveryItem


def cited_comparison_refs(report):
    claims = [
        *report.get("claims", []),
        *(claim for item in report.get("result_interpretations", []) for claim in item["claims"]),
    ]
    refs = {item["result_ref"] for item in report.get("result_interpretations", [])}
    for claim in claims:
        if claim.get("citation_status") != "resolved":
            continue
        for ref in [*claim["evidence_refs"], *claim.get("analysis_fact_refs", [])]:
            root, _, pointer = ref.partition("#")
            if not pointer or pointer == "/data" or pointer.startswith("/data/"):
                refs.add(root)
    return refs


def result_identity(reference, fields):
    return tuple(reference.get(field) for field in fields)


BRANCH_ID = ("result_handle", "input_id", "content_result_id")
READ_ID = ("analysis_result", "analysis_input_id", "analysis_content_result_id")
PAIR_ID = ("result_id", "input_id", "content_result_id")


def comparison_items(group, refs, observations):
    """Require a successful, cited read of every original result and baseline pair."""
    fits = {}
    pairs = {}
    for ref, observed in observations.items():
        if ref not in refs or observed.get("status") != "ok":
            continue
        data = observed.get("data") or {}
        if observed["tool"] == "analysis.result" and (data.get("findings") or data.get("value")):
            identity = result_identity(data.get("binding") or {}, READ_ID)
            fits.setdefault(identity, []).append(ref)
        elif observed["tool"] == "analysis.model_comparison":
            value = data.get("value") or {}
            if (value.get("value") or {}).get("comparable") is True:
                pair = tuple(
                    result_identity(value.get(side) or {}, PAIR_ID) for side in ("left", "right")
                )
                pairs.setdefault(pair, []).append(ref)

    items = []
    baseline = None
    for index, branch in enumerate(group["branches"]):
        original = branch.get("result") or {}
        identity = result_identity(original, BRANCH_ID)
        ready = branch["status"] == "ready" and all(identity)
        fit_refs = fits.get(identity, []) if ready else []
        items.append(
            DeliveryItem(
                id=f"comparison:branch:{index}",
                description=branch["plan"] if ready else f"{branch['plan']} ({branch['status']})",
                state="fulfilled" if fit_refs else "blocked" if not ready else "missing",
                evidence_refs=fit_refs,
            )
        )
        if branch["role"] == "baseline":
            baseline = identity if ready else None
            continue
        pair_refs = pairs.get((baseline, identity), []) if ready else []
        items.append(
            DeliveryItem(
                id=f"comparison:pair:{index}",
                description=f"Baseline comparison: {branch['plan']}",
                state="fulfilled" if pair_refs else "missing",
                evidence_refs=pair_refs,
            )
        )
    return items


def fit_summary(data, result_ref):
    """Project the original fitted quantities used in a group synthesis."""
    from grammosaic.assistant.workflows.result_reading import fields

    findings = data["findings"]
    value = data["value"]
    probabilities = (value.get("category_probabilities") or {}).get("result") or {}
    base = result_ref + "#/data"
    summary = {
        **fields(
            findings, "event", "complement", "sample", "comparison_design", "dependence_components",
            "family_decomposition", "family_heterogeneity", "probability", "reference",
            "aggregation", "interval", "unavailable", "continuous_contrasts", "fit_checks",
            "ordered_endpoint_or_binary_differences",
        ),
        "measurements": [
            {
                **fields(
                    item, "variable_id", "role", "name", "kind", "ordered_code_ids",
                    "representation_reason",
                ),
                "categories": [fields(row, "code", "label") for row in item["categories"]],
                "adopted_interpretations": [
                    fields(reading, "statement", "known_information", "unresolved_information")
                    for reading in item["adopted_interpretations"]
                ],
                "definition_ref": f"{base}/findings/measurements/{index}",
            }
            for index, item in enumerate(findings["measurements"])
        ],
        "parameters": [
            {
                **fields(row, "variable_id", "code_id", "role", "estimand", "unit"),
                **fields(row["posterior"], "median", "q025", "q975"),
                "evidence_ref": f"{base}/value/parameters/{index}",
            }
            for index, row in enumerate(value.get("parameters", []))
            if row["role"] in {"global_intercept", "centered_category", "continuous_slope"}
        ],
        "category_estimates": findings["category_estimates"],
        "joint_probability_differences_excluding_zero": [],
        "detail_refs": {
            "method": f"{base}/method",
            "quantities": f"{base}/value/quantity_semantics",
            "parameters": f"{base}/value/parameters",
            "frozen_input": f"{base}/value/input",
        },
    }
    if probabilities:
        probability_ref = f"{base}/value/category_probabilities/result"
        summary["detail_refs"].update({
            "category_estimates": f"{probability_ref}/categories",
            "joint_probability_differences": f"{probability_ref}/differences",
        })
    pairs = set()
    excluded = set()
    for index, row in enumerate(probabilities.get("differences", [])):
        pair = (row["variable_id"], frozenset((row["from_code_id"], row["to_code_id"])))
        pairs.add(pair)
        posterior = row["posterior"]
        if pair in excluded or not (posterior["q025"] > 0 or posterior["q975"] < 0):
            continue
        excluded.add(pair)
        summary["joint_probability_differences_excluding_zero"].append({
            **fields(row, "variable_id", "from_code_id", "to_code_id"),
            **fields(posterior, "median", "q025", "q975"),
            "evidence_ref": f"{base}/value/category_probabilities/result/differences/{index}",
        })
    summary["joint_category_pairs"] = {
        "with_saved_difference": len(pairs),
        "interval_includes_zero": len(pairs - excluded),
    }
    return summary


SYNTHESIS_INSTRUCTION = (
    "Return one synthesis for the original request and frozen group. Use the supplied fitted "
    "summaries and paired scores directly; their result_refs are already successful reads. "
    "In finish.report cite each saved branch read and each comparable baseline pair in "
    "claims or result_interpretations. This task interprets previously completed fits. "
    "Cover branch status, measurement, finding and uncertainty. "
    "Posterior summaries give medians and pointwise equal-tailed 95% intervals. "
    "Category probabilities use the saved common reference; joint differences are to minus "
    "from in the same draw. The excluding-zero list gives one saved direction per category "
    "pair. Also report the count of saved pairs with intervals including zero. Interpret paired "
    "scores only when comparable; keep their standard errors and "
    "diagnostic reliability separate from posterior intervals. Report unusable or missing "
    "branches and scores. Keep prior pairwise results on their original samples. "
    "Use evidence.result with the issued field refs for details. Scoped history and judgment "
    "readers are available if the original request needs additional context. Keep current "
    "judgments awaiting review and prior results scoped to their own evidence; a later "
    "correction does not change a frozen input."
)


def synthesis_receipt(result, group):
    """Keep repeated reads of supplied roots compact while retaining exact field reads."""
    if result["tool"] != "evidence.result" or result["status"] != "ok":
        return None
    requested = result["input"]["result_ref"]
    saved = result["data"]["value"]
    if not isinstance(saved, dict) or saved.get("result_ref") != requested:
        return None
    tool = saved["tool"]
    data = saved["data"]
    supplied = {
        ref
        for branch in group["branches"]
        for ref in (
            branch.get("result_ref"), (branch.get("paired_baseline") or {}).get("result_ref"),
        )
        if ref
    }
    if requested not in supplied:
        return None
    if tool == "analysis.result" and data.get("findings") is not None:
        detail_refs = {
            "saved_findings": requested + "#/data/findings",
            "saved_fit": requested + "#/data/value",
            "method": requested + "#/data/method",
        }
    elif tool == "analysis.model_comparison":
        detail_refs = {"saved_comparison": requested + "#/data/value/value"}
    else:
        return None
    return {
        **result,
        "data": {"value": {
            "result_ref": requested,
            "tool": tool,
            "reading": "The synthesis context already supplies the summary for this original read.",
            "detail_refs": detail_refs,
        }},
    }


def plan_targets(binding):
    from grammosaic.research.objects import RecordTarget

    targets = []
    for plan in (binding.get("common_sample") or {}).get("plans", []):
        targets.append(RecordTarget(kind="plan", id=plan["id"]))
        for variable in plan.get("variables", []):
            material = variable.get("material_id") or (variable.get("adoption") or {}).get("id")
            if material:
                targets.append(RecordTarget(kind="material", id=material))
    return targets


def synthesis_memory(service, owner, research_id, targets, task_ids):
    from grammosaic.assistant.tasks.memory import directory, select_entries
    from grammosaic.research.records import read_records

    with service.database.session() as session:
        research = service.owned(session, owner, research_id)
        entries = read_records(session, research)
        selected = select_entries(entries, targets=targets, task_ids=task_ids, scoped=True)
        return directory([entry for entry in selected if entry.status != "superseded"])
