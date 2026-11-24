"""Original nested explanation bindings remain inspectable entirely offline."""

from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.review import build_review, render_review


def saved_interpretations():
    ref = "result:original"
    fact = ref + "#/data/value/input/sample"
    return {
        "task": {
            "id": "task-original",
            "version": 3,
            "question": "Read the original saved result",
            "resources": {},
            "result": {
                "result_interpretations": [
                    {
                        "result_ref": ref,
                        "fact_refs": [fact],
                        "contrast_names": ["Original contrast"],
                        "limitations": ["Original parent limitation"],
                        "claims": [
                            {
                                "text": "Original claim",
                                "basis": "program_fact",
                                "analysis_fact_refs": [fact],
                                "evidence_refs": [ref + "#/data/value/facts/0/reference"],
                                "qualification": "Original singular qualification",
                                "citation_status": "resolved",
                                "citation_issues": [],
                            }
                        ],
                        "caveats": [
                            {
                                "explanation": "Original caveat",
                                "fact_refs": [fact],
                            }
                        ],
                    }
                ],
            },
        },
        "artifacts": {
            ref: {
                "result_ref": ref,
                "tool": "analysis.result",
                "status": "ok",
                "resource_versions": {},
                "data": {
                    "value": {
                        "version": "future-unknown-view-v9",
                        "input": {"sample": {"languages": 7}},
                        "facts": [
                            {
                                "pointer": "/input/sample",
                                "reference": fact,
                                "value": {"languages": 7},
                            }
                        ],
                    }
                },
            },
        },
    }


def test_original_parent_child_caveat_paths_and_context_are_retained():
    payload = saved_interpretations()
    original = deepcopy(payload)
    report, annotations = build_review(payload)
    base = "/task/result/result_interpretations/0"
    judgments = {item["path"]: item for item in report["agent_judgments_and_limitations"]}
    assert set(judgments) == {base, base + "/claims/0", base + "/caveats/0"}
    parent = payload["task"]["result"]["result_interpretations"][0]
    claim = judgments[base + "/claims/0"]
    caveat = judgments[base + "/caveats/0"]
    assert claim["saved"] == parent["claims"][0]
    assert caveat["saved"] == parent["caveats"][0]
    assert (
        claim["parent_context"]
        == caveat["parent_context"]
        == {
            "path": base,
            "saved": {
                key: parent[key]
                for key in ("result_ref", "fact_refs", "contrast_names", "limitations")
            },
        }
    )
    assert "claims" not in judgments[base]["saved"]
    refs = {item["path"]: item for item in report["references"]}
    for path in (
        base + "/fact_refs/0",
        base + "/claims/0/analysis_fact_refs/0",
        base + "/caveats/0/fact_refs/0",
    ):
        assert refs[path]["locator_status"] == "saved_value_located"
        assert refs[path]["source_support"] == "not_assessed"
    assert all(item["source_support"] == "not_assessed" for item in refs.values())
    assert report["saved_input"] == payload == original
    assert (
        report["saved_input"]["artifacts"]["result:original"]["data"]["value"]["facts"][0][
            "pointer"
        ]
        == "/input/sample"
    )
    markdown = render_review(report)
    assert "> Original claim" in markdown
    assert "> Original caveat" in markdown
    assert "> Original singular qualification" in markdown
    assert base + "/claims/0" in markdown
    annotation = next(
        item for item in annotations["items"] if item["review_item"].startswith("/references/")
    )
    annotation["source_support"] = "Manual reviewer disagrees"
    assert annotation["content_correctness"] is None
    assert all(item["source_support"] == "not_assessed" for item in refs.values())


@pytest.mark.parametrize(
    "reference",
    [
        None,
        {"reference": "result:original"},
        "",
        "result:original#input/sample",
        "result:original#/data/value/input/~2sample",
        "result:original#/data#value",
        "result:original#/data/value/facts/00",
        "result:missing#/data/value",
        "E1.fact1",
        "result:original#/input/sample",
    ],
)
def test_malformed_missing_and_unwrapped_refs_are_preserved_as_gaps(reference):
    payload = saved_interpretations()
    payload["task"]["result"]["result_interpretations"][0]["caveats"][0]["fact_refs"] = [reference]
    original = deepcopy(payload)
    report, _ = build_review(payload)
    item = next(
        item
        for item in report["references"]
        if item["path"] == "/task/result/result_interpretations/0/caveats/0/fact_refs/0"
    )
    assert item["reference"] == reference
    assert item["locator_status"] == "unresolved"
    assert item["source_support"] == "not_assessed"
    assert any("Reference gap" in gap for gap in report["gaps"])
    assert report["saved_input"] == payload == original


def test_identical_claims_with_distinct_parent_bindings_stay_distinct():
    payload = saved_interpretations()
    parents = payload["task"]["result"]["result_interpretations"]
    second = deepcopy(parents[0])
    second["result_ref"] = "result:missing"
    second["limitations"] = ["Different original limitation"]
    parents.append(second)
    report, _ = build_review(payload)
    claims = [
        item
        for item in report["agent_judgments_and_limitations"]
        if item["path"].endswith("/claims/0")
    ]
    assert len(claims) == 2
    assert claims[0]["saved"] == claims[1]["saved"]
    assert claims[0]["parent_context"] != claims[1]["parent_context"]


@pytest.mark.parametrize("missing", [False, True])
def test_plan_review_projection_keeps_parent_reference_input_scope_and_unresolved(missing):
    payload = saved_interpretations()
    original_claim = payload["task"]["result"]["result_interpretations"][0]["claims"][0]
    parent = {
        "plan_ref": "result:original",
        "claims": [deepcopy(original_claim)],
        "unresolved": ["Original prior undecided.", "Original support unread."],
    }
    view = {
        "analysis_contract": "wide-additive-binary-relationship-v3",
        "analysis_plan": "plan-original",
        "analysis_revision": 3,
        "analysis_input_job": "input-original",
        "analysis_input_id": "content-original",
        "analysis_result": None,
        "analysis_content_result_id": None,
    }
    if missing:
        del view["analysis_input_id"]
    payload["task"]["input"] = {"view": view}
    payload["task"]["result"] = {"plan_reviews": [parent]}
    untouched = deepcopy(payload)
    report, _ = build_review(payload)
    base = "/task/result/plan_reviews/0"
    judgments = {j["path"]: j for j in report["agent_judgments_and_limitations"]}
    claim = judgments[base + "/claims/0"]
    assert claim["saved"] == original_claim
    assert claim["parent_context"]["saved"] == {
        "plan_ref": parent["plan_ref"],
        "unresolved": parent["unresolved"],
    }
    assert claim["parent_context"]["frozen_binding"]["analysis_plan"] == "plan-original"
    assert claim["parent_context"]["frozen_binding"]["analysis_input_id"] == (
        None if missing else "content-original"
    )
    assert claim["parent_context"]["binding_fields_missing"] == (
        ["analysis_input_id"] if missing else []
    )
    for index, unresolved in enumerate(parent["unresolved"]):
        item = judgments[base + f"/unresolved/{index}"]
        assert item["saved"]["explanation"] == unresolved
        assert item["parent_context"] == claim["parent_context"]
    reference = next(r for r in report["references"] if r["path"] == base + "/plan_ref")
    assert reference["locator_status"] == "saved_value_located"
    assert reference["source_support"] == "not_assessed"
    markdown = render_review(report)
    assert "> Original singular qualification" in markdown
    assert r"> Original prior undecided\." in markdown
    assert "plan-original" in markdown
    assert (
        any("Original plan review frozen binding missing" in g for g in report["gaps"]) == missing
    )
    assert report["saved_input"] == payload == untouched
