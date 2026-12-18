"""Original nested explanation bindings remain inspectable entirely offline."""

from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.review import build_review, render_review


def saved_interpretations():
    task = {
        "id": "test",
        "version": 3,
        "question": "Compare the two saved ranges",
        "result": {"claims": [], "gaps": ["No direct evidence for direction."]},
    }
    artifacts = {}
    for identity in ["first", "second"]:
        ref = f"result:{identity}"
        selection = {"run_id": identity, "name": "scores.science.json", "result_keys": ["level"]}
        artifacts[ref] = {
            "result_ref": ref,
            "status": "ok",
            "tool": "code.artifact",
            "input": selection,
            "data": {
                "value": {"results": {"items": [{"key": "level", "values": {"point": "0.3"}}]}}
            },
        }
        task["result"]["claims"].append(
            {
                "text": "Observed value 0.3",
                "qualification": "Conditional on this sample",
                "scope_basis": "frozen",
                "basis": "program_fact",
                "evidence_refs": [ref + "#/data/value/results/items/0/values/point"],
                "citation_status": "resolved",
                "citation_issues": [],
            }
        )
    return {"task": task, "artifacts": artifacts}


def test_same_observation_from_distinct_samples_keeps_its_original_selection_offline():
    payload = saved_interpretations()
    original = deepcopy(payload)
    report, annotations = build_review(payload)
    assert payload == original == report["saved_input"]
    judgments = {j["path"]: j["saved"] for j in report["agent_judgments_and_limitations"]}
    references = {i["path"]: i for i in report["references"]}
    for i, identity in enumerate(("first", "second")):
        path = "/task/result/claims/" + str(i)
        assert judgments[path] == payload["task"]["result"]["claims"][i]
        value = references[path + "/evidence_refs/0"]
        assert value["locator_status"] == "saved_value_located"
        assert value["source_support"] == "not_assessed"
        assert value["saved_selection"] == payload["artifacts"]["result:" + identity]["input"]
    assert annotations["items"] and all(
        i["content_correctness"] is None for i in annotations["items"]
    )
    markdown = render_review(report)
    assert "> Conditional on this sample" in markdown and r"> Observed value 0\.3" in markdown
    assert "No direct evidence for direction." in markdown


@pytest.mark.parametrize(
    "reference",
    [
        None,
        {"reference": "result:first"},
        "",
        "result:first#input/sample",
        "result:first#/data/value/input/~2sample",
        "result:first#/data#value",
        "result:first#/data/value/results/items/00",
        "result:missing#/data/value",
        "E1.fact1",
        "result:first#/input/sample",
    ],
)
def test_malformed_missing_and_unwrapped_refs_are_preserved_as_gaps(reference):
    payload = saved_interpretations()
    payload["task"]["result"]["claims"][0]["evidence_refs"] = [reference]
    original = deepcopy(payload)
    report, _ = build_review(payload)
    item = next(
        i for i in report["references"] if i["path"] == "/task/result/claims/0/evidence_refs/0"
    )
    assert item["reference"] == reference and item["locator_status"] == "unresolved"
    assert item["source_support"] == "not_assessed"
    assert "saved_selection" not in item
    assert any("Reference gap" in gap for gap in report["gaps"])
    assert payload == original == report["saved_input"]
