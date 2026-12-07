"""Scientific overview and explicit detail reads share the saved input evidence."""

from copy import deepcopy

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.workflows.tool_feedback import compact


def test_frozen_input_and_editable_plan_have_separate_readers():
    prior_plan = {"terms": [{"variable_id": "prior-variable"}]}
    terms = [{"variable_id": "current-variable", "levels": [{"code_id": "A", "label": "A", "raw": 1}],
              "category_support": [{"languages": 2, "contribution_indices": [4, 6]}]}]
    saved = {
        "tool": "analysis.input", "status": "ok", "result_ref": "result:input",
        "data": {"value": {
            "plan": {"id": "plan", "specification": prior_plan, "workspace_plan": {"focus": "draft"}},
            "value": {"specification": {"terms": terms, "event": "present"}, "terms": terms},
        }},
    }
    original = deepcopy(saved)
    envelope = compact(saved)
    plan, frozen = envelope["data"]["plan"], envelope["data"]["value"]

    def read(reader):
        return resolve({saved["result_ref"]: saved}, reader["arguments"]["result_ref"])

    assert read(plan["specification"]) == prior_plan
    assert read(plan["workspace_plan"]) == {"focus": "draft"}
    assert read(frozen["specification"]["terms"]) == terms
    assert frozen["specification"]["event"] == "present"
    assert frozen["terms"][0]["variable_id"] == "current-variable"
    assert frozen["terms"][0]["category_support"][0]["languages"] == 2
    assert read(envelope["detail_reads"]["/terms/0/category_support/0/contribution_indices"]) == [4, 6]
    assert read(envelope["detail_reads"]["/terms/0/levels"]) == terms[0]["levels"]
    assert saved == original


@pytest.mark.parametrize("tool", ["analysis.input", "analysis.support"])
def test_input_overview_keeps_decisions_and_exact_detail_addresses(tool):
    scientific = {
        "status": "supported",
        "issues": [{"message": "Some categories have no within-family variation"}],
        "sample": {"languages": 7, "contributions": 10},
        "specification": {"event": "present", "prior": "original prior"},
        "terms": [{"variable_id": "X", "category_support": [{"code": "A", "languages": 3}]}],
        "planned_contrasts": [{"numerator": "A", "denominator": "B", "weight": -1}],
        "design": {
            "rank": 2,
            "additional_nullity": 1,
            "prior_predictive_scope": "fixed_terms_only_dependence_prior_not_integrated",
            "fixed_part_prior_predictive": [{"row": 0, "probability_q025": 0.01}],
            "family_decomposition": {
                "reference": "language-equal",
                "within_values": [[-0.5], [0.5]],
                "language_keys": ["L1", "L2"],
            },
        },
        "limitations": ["Not a fitted result"],
    }
    saved = {
        "tool": tool,
        "status": "ok",
        "result_ref": "result:input",
        "data": {"value": {"value": scientific, "plan": {"id": "plan", "revision": 2}}},
    }
    before = deepcopy(saved)
    projected = compact(saved)
    owned = projected["data"] if tool == "analysis.input" else projected["data"]["value"]
    view = owned["value"]
    for key in ("status", "issues", "sample", "specification", "terms", "limitations"):
        assert view[key] == scientific[key]
    assert owned["plan"] == saved["data"]["value"]["plan"]
    assert view["design"]["rank"] == 2
    assert view["design"]["additional_nullity"] == 1
    assert (
        view["design"]["prior_predictive_scope"] == scientific["design"]["prior_predictive_scope"]
    )
    assert view["planned_contrasts"]["records"] == 1
    for detail in projected["detail_reads"].values():
        original = resolve({saved["result_ref"]: saved}, detail["arguments"]["result_ref"])
        assert isinstance(original, list)
        read = {"tool": "evidence.result", "data": {"value": original}}
        assert compact(read)["data"]["value"] == original
    root_read = {"tool": "evidence.result", "data": {"value": saved}}
    assert compact(root_read)["data"]["value"] == projected
    results = {saved["result_ref"]: saved}
    for pointer, expected in (
        ("/data", {"value": owned}),
        ("/data/value", owned),
        ("/data/value/value", view),
        ("/data/value/value/design", view["design"]),
    ):
        reference = saved["result_ref"] + "#" + pointer
        read = {
            "tool": "evidence.result",
            "status": "ok",
            "input": {"result_ref": reference},
            "data": {"value": resolve(results, reference)},
        }
        parent = compact(read, result_lookup=results.__getitem__)
        assert parent["data"]["value"] == expected
        assert parent["detail_reads"] == projected["detail_reads"]
    assert parent["owned_context"]["plan"] == owned["plan"]
    assert saved == before


def test_blocked_support_retains_all_reasons_without_a_design():
    saved = {
        "tool": "analysis.support",
        "status": "ok",
        "result_ref": "result:blocked",
        "data": {
            "value": {
                "value": {"status": "blocked", "issues": ["No common sample"], "design": None}
            }
        },
    }
    assert compact(saved)["data"] == saved["data"]


def test_reviewer_measurement_summary_retains_actual_frozen_definition_and_interpretations():
    from grammosaic.assistant.workflows.tool_feedback import review_feedback

    frozen = {
        "input_id": "original-input",
        "variable": {
            "id": "derived:original",
            "name": "Frozen measure",
            "definition": "Frozen definition",
            "value_domain": {"categories": [{"code": "a", "label": "Original label"}]},
        },
        "measurement_ref": {"id": "derived:original", "digest": "a" * 64},
        "interpretations": [{"statement": "Frozen adopted meaning"}],
        "interpretation_refs": [{"id": "original-interpretation", "digest": "b" * 64}],
        "numeric": False,
    }
    receipt = {"tool": "analysis.measurement", "status": "ok", "data": {"value": frozen}}
    before = deepcopy(receipt)
    shown = review_feedback(receipt)
    assert shown["data"] == frozen
    assert receipt == before


def test_reviewer_defers_compiled_scope_with_exact_original_read_location():
    from grammosaic.assistant.workflows.tool_feedback import review_feedback

    value = {
        "input_id": "input", "sample": {"original_languages": 7},
        "specification": {"scope": {"glottocodes": ["a", "b", "c"]}},
        "terms": [],
    }
    for tool, data, prefix in (
        ("analysis.input", {"value": {"value": value}}, "#/data/value/value"),
        ("analysis.result", {"value": {"input": value}}, "#/data/value/input"),
    ):
        receipt = {"tool": tool, "status": "ok", "result_ref": "r", "data": data}
        before = deepcopy(receipt)
        shown = review_feedback(receipt)["data"]
        frozen = shown if tool == "analysis.input" else shown["input"]
        nodes = frozen["model"]["scope"]["glottocodes"]
        assert nodes["classification_node_count"] == 3
        assert nodes["read"]["arguments"]["result_ref"] == (
            "r" + prefix + "/specification/scope/glottocodes"
        )
        assert frozen["sample"] == value["sample"]
        assert receipt == before
