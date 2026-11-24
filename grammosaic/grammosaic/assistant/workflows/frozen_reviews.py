"""Delivery follows actual owned reads, separately from scientific/content acceptance."""

import json

from grammosaic.assistant.workflows.contracts import DeliveryItem


def support_item(plan, results):
    identity = f"support:{plan['id']}:{plan['revision']}"
    matches, failures = [], []
    for ref, result in results.items():
        if result.get("tool") != "analysis.support":
            continue
        args = result.get("input", {})
        if args.get("plan_id") != plan["id"] or args.get("revision") != plan["revision"]:
            continue
        if result.get("status") != "ok":
            failures.append(result)
            continue
        owned = result["data"]["value"]
        if owned["plan"] != plan:
            continue
        matches.append((ref, owned["value"]))
    if not matches:
        reasons = [r.get("data") or r.get("error") for r in failures]
        return DeliveryItem(
            id=identity,
            state="missing",
            description=("M support precheck failed: " + json.dumps(reasons))
            if failures
            else "M support precheck unread; saved specification/ready is not support",
        )
    ref, review = matches[-1]
    checks = review["checks"]
    state = (
        "blocked"
        if review["status"] == "blocked"
        else "fulfilled"
        if checks["exhaustive_within_support_checks"]
        else "missing"
    )
    return DeliveryItem(
        id=identity,
        state=state,
        evidence_refs=[ref],
        description="M support "
        + review["status"]
        + "; read-only, not authorization or method acceptance; "
        + json.dumps(
            {
                "review_id": review["review_id"],
                "input_id": review["input_id"],
                "checks": checks,
                "issues": review["issues"],
            },
            ensure_ascii=False,
        ),
    )


def diagnostic_items(results):
    """Successful reading is distinct from an actually performed predictive check."""
    items = []
    for ref, result in results.items():
        tool = result.get("tool")
        if tool not in {
            "analysis.predictive",
        }:
            continue
        if result.get("status") != "ok":
            items.append(
                DeliveryItem(
                    id=f"diagnostic:{tool}:{ref}",
                    state="blocked",
                    description=f"{tool}: original owned read failed",
                )
            )
            continue
        owned = result["data"]["value"]
        performed = owned["status"] == "complete"
        description = (
            f"{owned['kind']} predictive: saved {owned['value']['status']}/"
            f"{owned['value']['model_scope']} view read"
            if performed
            else f"{owned['kind']} predictive: not performed"
        )
        state = "fulfilled" if performed else "missing"
        items.append(
            DeliveryItem(
                id=f"diagnostic:{tool}:{ref}",
                state=state,
                description=description,
                evidence_refs=[result["result_ref"]],
            )
        )
    return items


def progress_items(requirements, results):
    """Persist only observed progress; no final report or semantic acceptance is inferred."""
    items = diagnostic_items(results)
    for result in results.values():
        if result.get("status") != "ok" or result.get("tool") != "analysis.plan":
            continue
        value = result["data"]["value"]
        if value.get("version") == "relationship-plan-evidence-v1" and value["plan"]["id"] in (
            requirements.get("plan_ids") or []
        ):
            items.append(support_item(value["plan"], results))
    return items
