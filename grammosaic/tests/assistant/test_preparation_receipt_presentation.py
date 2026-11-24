"""Execution receipts keep scientific bindings without replaying compiled node inventories."""

from copy import deepcopy

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.workflows.tool_feedback import compact


def receipt(name="workspace.plan.start", nodes=None):
    compiled = ["family:one", "language:one"] if nodes is None else nodes
    preparation = {
        "id": "preparation:one",
        "generation": 2,
        "status": "ready",
        "analysis_error": "Saved incomplete predictive check",
        "input": {
            "operation_basis": {
                "reason": "Exclude a declared family",
                "record_ids": ["record:one"],
            },
            "execution_input": {
                "execution_id": "preparation:one",
                "materials": [{"material_id": "material:one", "digest": "original-binding"}],
                "parameters": {
                    "scope": {"glottocodes": compiled, "excluded_society_areas": []},
                    "plan_definition": {"y_id": "Y", "y_codes": {"no": 0, "yes": 1}},
                },
            },
            "workspace_plan_id": "workspace:one",
            "workspace_plan_version": 3,
        },
        "frozen_binding": {"state": "verified", "source_preparation_id": "frozen:original"},
        "public_issues": [{"kind": "saved_issue"}],
    }
    value = (
        preparation
        if name in {"workspace.plan.prepare", "analysis.job"}
        else {
            "preparation": preparation,
            "plan": {
                "id": "plan:one",
                "revision": 1,
                "specification": {
                    "scope": {"glottocodes": compiled},
                    "terms": [{"variable_id": "X", "kind": "continuous"}],
                    "parameters": {"phylogeny": {"sigma": 1}},
                },
                "workspace_plan": {"scope": {"excluded_family_roots": ["excluded:family"]}},
            },
            "job": {"id": "run:one", "status": "queued", "input_id": "input:one"},
        }
    )
    return {
        "tool": name,
        "status": "ok",
        "result_ref": "result:execution",
        "input": {},
        "data": {"value": value},
    }


def reread(original, pointer, lookup=None):
    root = original["result_ref"]
    ref = root + ("#" + pointer if pointer else "")
    return compact(
        {
            "tool": "evidence.result",
            "status": "ok",
            "result_ref": "result:reread",
            "input": {"result_ref": ref},
            "data": {"value": resolve({root: original}, ref)},
        },
        result_lookup=lookup or (lambda reference: original),
    )["data"]["value"]


@pytest.mark.parametrize(
    "name",
    [
        "workspace.plan.prepare",
        "workspace.plan.start",
        "workspace.plan.compare_start",
        "analysis.start",
        "analysis.job",
        "analysis.stop_job",
    ],
)
def test_execution_receipts_keep_bindings_errors_and_declared_scientific_scope(name):
    original = receipt(name)
    before = deepcopy(original)
    shown = compact(original)
    value = shown["data"]["value"]
    preparation = value.get("preparation", value)
    source = original["data"]["value"].get("preparation", original["data"]["value"])
    for key in ("id", "generation", "status", "analysis_error", "frozen_binding", "public_issues"):
        assert preparation[key] == source[key]
    execution = preparation["input"]["execution_input"]
    assert execution["materials"] == source["input"]["execution_input"]["materials"]
    assert (
        execution["parameters"]["plan_definition"]
        == source["input"]["execution_input"]["parameters"]["plan_definition"]
    )
    membership = execution["parameters"]["scope"]["glottocodes"]
    assert membership["classification_node_count"] == 2
    ref = membership["read"]["arguments"]["result_ref"]
    assert resolve({original["result_ref"]: original}, ref) == ["family:one", "language:one"]
    if "plan" in value:
        assert (
            value["plan"]["workspace_plan"] == original["data"]["value"]["plan"]["workspace_plan"]
        )
        assert value["job"] == original["data"]["value"]["job"]
    assert original == before
    assert reread(original, "") == shown
    assert reread(original, "/data") == shown["data"]
    assert reread(original, "/data/value") == value


def test_execution_parent_reads_stay_projected_and_explicit_membership_stays_exact():
    original = receipt()
    shown = compact(original)["data"]["value"]
    for prefix in (
        "/preparation",
        "/preparation/input",
        "/preparation/input/execution_input",
        "/preparation/input/execution_input/parameters",
        "/preparation/input/execution_input/parameters/scope",
        "/plan",
        "/plan/specification",
        "/plan/specification/scope",
    ):
        expected = shown
        for part in prefix.split("/")[1:]:
            expected = expected[part]
        assert reread(original, "/data/value" + prefix) == expected
    pointer = "/data/value/plan/specification/scope/glottocodes"
    assert reread(original, pointer) == ["family:one", "language:one"]
    assert reread(original, pointer + "/1") == "language:one"
    wrapper = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "result:wrapper",
        "input": {"result_ref": "result:execution#/data/value"},
        "data": {"value": original["data"]["value"]},
    }
    lookup = {"result:execution": original, "result:wrapper": wrapper}.__getitem__
    assert (
        reread(wrapper, "/data/value/plan/specification/scope", lookup)
        == shown["plan"]["specification"]["scope"]
    )


def test_empty_and_unrestricted_compiled_scopes_remain_distinct():
    original = receipt(nodes=[])
    projected = compact(original)["data"]["value"]
    assert (
        projected["plan"]["specification"]["scope"]["glottocodes"]["classification_node_count"] == 0
    )
    original["data"]["value"]["plan"]["specification"]["scope"]["glottocodes"] = None
    assert (
        compact(original)["data"]["value"]["plan"]["specification"]["scope"]["glottocodes"] is None
    )


def test_action_preparation_collection_and_parent_reads_share_execution_projection():
    original = receipt("research.actions")
    preparation = original["data"]["value"]["preparation"]
    original["data"]["value"] = {
        "questions": [{"id": "question:original"}],
        "receipts": [{"status": "completed", "id": "operation:original"}],
        "preparations": [preparation, deepcopy(preparation)],
    }
    before = deepcopy(original)
    shown = compact(original)["data"]["value"]
    assert shown["questions"] == before["data"]["value"]["questions"]
    assert shown["receipts"] == before["data"]["value"]["receipts"]
    assert reread(original, "/data/value/preparations") == shown["preparations"]
    pointer = "/data/value/preparations/1/input/execution_input/parameters/scope"
    assert (
        reread(original, pointer)
        == shown["preparations"][1]["input"]["execution_input"]["parameters"]["scope"]
    )
    assert reread(original, pointer + "/glottocodes") == ["family:one", "language:one"]
    assert original == before


def test_saved_result_specification_defers_only_compiled_membership(monkeypatch):
    from grammosaic.assistant.workflows import result_reading

    monkeypatch.setattr(result_reading, "model_result", lambda value, ref: deepcopy(value))
    original = receipt()
    original["tool"] = "analysis.result"
    original["data"]["value"] = {
        "input": {
            "specification": original["data"]["value"]["plan"]["specification"],
            "sample": {"languages": 18, "contributions": 20},
            "outcome": {"event": "Present"},
            "design": {},
        },
        "diagnostics": {"status": "saved"},
        "facts": [],
        "contrast_names": [],
        "category_comparisons": [],
    }
    before = deepcopy(original)
    shown = compact(original)["data"]
    assert shown["input"]["sample"] == {"languages": 18, "contributions": 20}
    assert shown["input"]["outcome"] == {"event": "Present"}
    assert shown["diagnostics"] == {"status": "saved"}
    pointer = "/data/value/input/specification/scope"
    assert reread(original, pointer) == shown["input"]["specification"]["scope"]
    assert reread(original, pointer + "/glottocodes/1") == "language:one"
    assert original == before
