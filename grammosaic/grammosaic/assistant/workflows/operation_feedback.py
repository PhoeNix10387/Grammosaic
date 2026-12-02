"""Scientific transformations and execution receipts."""

from .analysis_evidence import evidence_read


def transform_comparison_view(value, base):
    """Summarize every saved comparison row without repeating observation bodies."""
    from collections import Counter

    rows = value["rows"]
    output = value["variable_id"]
    transitions, undefined = {}, {}
    for variable in value["variables"]:
        identity = variable["variable_id"]
        reasons = Counter(
            observation["transform_reason"]
            for row in rows
            for observation in row["values"][identity]["observations"]
            if observation.get("transform_reason") is not None
        )
        if reasons:
            undefined[identity] = dict(reasons)
        if identity != output:
            pairs = Counter(
                (row["values"][identity]["reason"], row["values"][output]["reason"]) for row in rows
            )
            transitions[identity] = [
                {"input_reason": before, "output_reason": after, "object_count": count}
                for (before, after), count in sorted(pairs.items())
            ]
    return {
        **{key: item for key, item in value.items() if key != "rows"},
        "row_count": len(rows),
        "availability_transitions": transitions,
        "observation_transform_reason_counts": undefined,
        "rows_read": evidence_read(base + "/rows"),
        "definition_parameters_and_membership_read": {
            "tool": "workspace.transform.read",
            "arguments": {"variable_id": output, "reading": "overview"},
        },
        "reading_note": (
            "Distributions retain every variable's original-object counts, exclusions and "
            "saved before/after summaries. Availability transitions count aligned original "
            "objects; transform-reason counts count recorded observations. rows_read opens "
            "the complete object directory with exact row reads for values, raw codes and "
            "observation composition. Comparison scope is the recorded application population, "
            "not parameter-estimation membership. Read the saved overview for definitions, "
            "interpretations, fixed parameters and declared estimation/application counts."
        ),
    }


def execution_receipt_view(value, base):
    """Keep execution facts while deferring compiled classification membership."""
    if not isinstance(value, dict):
        return value
    view = dict(value)
    scope = value.get("scope")
    if isinstance(scope, dict) and isinstance(scope.get("glottocodes"), list):
        view["scope"] = {
            **scope,
            "glottocodes": {
                "state": "not_expanded",
                "classification_node_count": len(scope["glottocodes"]),
                "read": evidence_read(base + "/scope/glottocodes"),
                "meaning": (
                    "Compiled permitted classification nodes, not observed languages or "
                    "the model sample. Original material/workspace scope rules remain separate."
                ),
            },
        }
    for key in (
        "preparation",
        "plan",
        "job",
        "input",
        "execution_input",
        "parameters",
        "specification",
    ):
        if isinstance(value.get(key), dict):
            view[key] = execution_receipt_view(value[key], base + "/" + key)
    if isinstance(value.get("preparations"), list):
        view["preparations"] = [
            execution_receipt_view(item, base + f"/preparations/{index}")
            for index, item in enumerate(value["preparations"])
        ]
    return view
