"""Derive attributed interpretation memory from original saved task positions.

The host supplies an explicit, validated frozen discussion target. This module never
uses the current browser view to fill historical identities or decide applicability.
"""

import json
from copy import deepcopy

from grammosaic.app.research.discussions import artifact_binding
from grammosaic.assistant.relationship_versions import RELATIONSHIP_CONTRACTS
from grammosaic.research.memory_contracts import MemoryEntry

BINDING_FIELDS = (
    "analysis_contract",
    "analysis_plan",
    "analysis_revision",
    "analysis_input_job",
    "analysis_input_id",
    "analysis_result",
    "analysis_content_result_id",
)


def frozen_binding(value):
    """Normalize seven identities from a ViewState dict or ``{'view': ViewState}``."""
    view = binding_view(value)
    return {field: view.get(field) for field in BINDING_FIELDS}


def binding_view(value):
    if not isinstance(value, dict):
        return {}
    view = value.get("view", value)
    return view if isinstance(view, dict) else {}


def memory_binding(value):
    """Expose typed identities without coercing malformed historical values."""
    return {
        field: item
        if (
            type(item) is int and item >= 1
            if field == "analysis_revision"
            else isinstance(item, str) and bool(item.strip())
        )
        else None
        for field, item in frozen_binding(value).items()
    }


def binding_issues(binding, missing_fields=()):
    issues = list(missing_fields)
    if (
        not isinstance(binding.get("analysis_contract"), str)
        or binding["analysis_contract"] not in RELATIONSHIP_CONTRACTS
    ):
        issues.append("analysis_contract")
    if not isinstance(binding.get("analysis_plan"), str) or not binding["analysis_plan"].strip():
        issues.append("analysis_plan")
    revision = binding.get("analysis_revision")
    if type(revision) is not int or revision < 1:
        issues.append("analysis_revision")
    for first, second in (
        ("analysis_input_job", "analysis_input_id"),
        ("analysis_result", "analysis_content_result_id"),
    ):
        values = [binding.get(first), binding.get(second)]
        if values != [None, None] and not all(isinstance(v, str) and v.strip() for v in values):
            issues.extend((first, second))
    if binding.get("analysis_result") is not None and binding.get("analysis_input_job") is None:
        issues.append("analysis_input_job")
    return list(dict.fromkeys(issues))


def interpretation_validity(binding, *, missing_fields=(), require_result_binding=False):
    """Check the recorded origin independently of any current discussion."""
    unknown = binding_issues(binding, missing_fields)
    if require_result_binding:
        # A ResultInterpretation needs an actual original result/input binding.
        # Explicit null pairs are valid for plan-only/ready discussion targets,
        # but cannot establish the origin of a saved-result interpretation.
        unknown.extend(
            field
            for field in (
                "analysis_input_job",
                "analysis_input_id",
                "analysis_result",
                "analysis_content_result_id",
            )
            if binding.get(field) is None
        )
        unknown = list(dict.fromkeys(unknown))
    if unknown:
        return "needs_review", "Original frozen scope unknown: " + ", ".join(unknown) + "."
    return "active", None


def applicability(
    binding, discussion_target=None, *, missing_fields=(), require_result_binding=False
):
    status, note = interpretation_validity(
        binding, missing_fields=missing_fields, require_result_binding=require_result_binding
    )
    if status == "needs_review":
        return "unknown", note
    if discussion_target is None:
        return "not_checked", "Discussion target not supplied; original judgment is unchanged."
    target = frozen_binding(discussion_target)
    missing = binding_issues(
        target, [field for field in BINDING_FIELDS if field not in binding_view(discussion_target)]
    )
    if missing:
        return "unknown", "Discussion target scope unknown: " + ", ".join(missing) + "."
    differences = [
        field
        for field in BINDING_FIELDS
        if type(binding[field]) is not type(target[field]) or binding[field] != target[field]
    ]
    if differences:
        return (
            "other_scope",
            "Discussion target differs in "
            + ", ".join(differences)
            + "; this judgment retains its original scope.",
        )
    return "matches", "Discussion target matches the original frozen binding."


def scope_text(binding, discussion_target=None, *, missing_fields=(), require_result_binding=False):
    return (
        "Original frozen binding: "
        + json.dumps(binding, sort_keys=True, ensure_ascii=False)
        + "\n"
        + applicability(
            binding,
            discussion_target,
            missing_fields=missing_fields,
            require_result_binding=require_result_binding,
        )[1]
    )


def interpretation_provenance(task_id, payload, artifacts=None):
    """Deterministic descriptors for host snapshot-token composition, without I/O.

    Values are copied from the original task, including parent limits/references;
    no authority, ownership or canonical-reference validation is implied.
    """
    artifacts = artifacts or {}
    descriptors = []
    result = payload.get("result") or {}
    for section, collections in (
        ("result_interpretations", ("claims", "caveats")),
        ("plan_reviews", ("claims", "unresolved")),
    ):
        for i, interpretation in enumerate(result.get(section, [])):
            original_ref = interpretation["plan_ref" if section == "plan_reviews" else "result_ref"]
            original = artifact_binding(artifacts.get(original_ref.partition("#")[0]))
            binding = frozen_binding(original)
            missing_fields = [field for field in BINDING_FIELDS if field not in original]
            parent = {
                key: deepcopy(value)
                for key, value in interpretation.items()
                if key != "claims" and (section == "plan_reviews" or key != "caveats")
            }
            for collection in collections:
                for j, child in enumerate(interpretation.get(collection, [])):
                    pointer = f"/result/{section}/{i}/{collection}/{j}"
                    descriptors.append(
                        {
                            "entry_id": f"task:{task_id}:{pointer}",
                            "source_task": task_id,
                            "pointer": pointer,
                            "binding": deepcopy(binding),
                            "binding_fields_missing": list(missing_fields),
                            "parent": deepcopy(parent),
                            "value": deepcopy(child),
                        }
                    )
    return descriptors


def claim_text(claim):
    lines = [
        f"{claim['basis']} (not a researcher decision; "
        f"citation {claim.get('citation_status', 'unassessed')}): {claim['text']}",
        "Qualification: " + claim.get("qualification", ""),
    ]
    lines.extend("Citation issue: " + issue for issue in claim.get("citation_issues", []))
    if claim.get("analysis_fact_refs"):
        lines.append("Analysis fact references: " + ", ".join(claim["analysis_fact_refs"]))
    return "\n".join(lines)


def interpretation_entries(task_id, payload, discussion_target=None, artifacts=None):
    entries = []
    for descriptor in interpretation_provenance(task_id, payload, artifacts):
        parent, child = descriptor["parent"], descriptor["value"]
        is_claim = "/claims/" in descriptor["pointer"]
        is_plan = descriptor["pointer"].startswith("/result/plan_reviews/")
        lines = [
            claim_text(child)
            if is_claim
            else "Unresolved review: " + child
            if is_plan
            else "Caveat: " + child["explanation"]
        ]
        lines.extend(
            [
                "Original interpretation: " + descriptor["pointer"],
                ("Original plan reference: " if is_plan else "Original result reference: ")
                + parent["plan_ref" if is_plan else "result_ref"],
                "Original contrasts: " + ", ".join(parent.get("contrast_names", [])),
                "Parent fact references: " + ", ".join(parent.get("fact_refs", [])),
            ]
        )
        lines.extend("Recorded limitation: " + note for note in parent.get("limitations", []))
        if is_plan:
            lines.extend(
                "Recorded unresolved review: " + note for note in parent.get("unresolved", [])
            )
        if not is_claim and not is_plan:
            lines.append("Caveat fact references: " + ", ".join(child.get("fact_refs", [])))
        lines.append(
            scope_text(
                descriptor["binding"],
                discussion_target,
                missing_fields=descriptor["binding_fields_missing"],
                require_result_binding=not is_plan,
            )
        )
        status, origin_issue = interpretation_validity(
            descriptor["binding"],
            missing_fields=descriptor["binding_fields_missing"],
            require_result_binding=not is_plan,
        )
        review_reasons = [origin_issue] if origin_issue else []
        if isinstance(child, dict) and child.get("citation_status") == "unresolved":
            status = "needs_review"
            review_reasons.append("The judgment contains unresolved evidence references.")
        refs = [
            parent["plan_ref" if is_plan else "result_ref"],
            *parent.get("fact_refs", []),
            *(child.get("evidence_refs", []) if isinstance(child, dict) else []),
            *(child.get("analysis_fact_refs", []) if isinstance(child, dict) else []),
            *(child.get("fact_refs", []) if isinstance(child, dict) else []),
        ]
        entries.append(
            MemoryEntry(
                id=descriptor["entry_id"],
                kind="suggestion" if is_claim else "open_question",
                text="\n".join(lines),
                content=child["text"] if is_claim else child if is_plan else child["explanation"],
                basis=child["basis"] if is_claim else None,
                scope_basis=child.get("scope_basis", "unspecified") if is_claim else "unspecified",
                qualification=child.get("qualification") if is_claim else None,
                limitations=parent.get("limitations", []),
                bindings=[memory_binding(descriptor["binding"])],
                status=status,
                review_reasons=review_reasons,
                applicability=applicability(
                    descriptor["binding"],
                    discussion_target,
                    missing_fields=descriptor["binding_fields_missing"],
                    require_result_binding=not is_plan,
                )[0],
                applicability_note=applicability(
                    descriptor["binding"],
                    discussion_target,
                    missing_fields=descriptor["binding_fields_missing"],
                    require_result_binding=not is_plan,
                )[1],
                source_task=task_id,
                evidence_refs=list(dict.fromkeys(refs)),
            )
        )
    return entries
