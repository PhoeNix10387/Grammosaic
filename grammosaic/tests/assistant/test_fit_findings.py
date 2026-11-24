from grammosaic.assistant.workflows.result_reading import fit_findings


def test_frozen_reading_uses_joint_contrast_in_declared_order_and_names_unavailable_values():
    frozen = {
        "outcome": {"variable_id": "y", "event": {"code_id": 1}, "complement": {"code_id": 0}},
        "sample": {"languages": 3, "contributions": 5},
        "terms": [{"variable_id": "x", "kind": "ordinal", "ordered_code_ids": ["b", "a"]}],
        "measurements": [{"variable_id": key} for key in ["x", "y"]],
    }
    definitions = {
        key: {
            "variable": {"name": key, "definition": "## Summary\nMeaning.\n## Procedure\nRules."},
            "interpretations": [{"statement": "Expert clarification"}],
        }
        for key in ["x", "y"]
    }
    value = {
        "input": frozen,
        "category_probabilities": {"status": "not_computed", "reason": "Pending"},
    }
    pending = fit_findings(value, definitions)
    assert pending["probability"]["reason"] == "Pending"
    assert pending["ordered_endpoint_or_binary_differences"] == []
    joint = {"median": 0.021, "q025": -0.11, "q975": 0.17}
    value["category_probabilities"] = {
        "status": "complete",
        "result": {
            "differences": [
                {"variable_id": "x", "from_code_id": "b", "to_code_id": "a", "posterior": joint}
            ]
        },
    }
    reading = fit_findings(value, definitions)
    assert reading["ordered_endpoint_or_binary_differences"] == [
        {"variable_id": "x", "from_code_id": "b", "to_code_id": "a", **joint}
    ]
    assert [measure["role"] for measure in reading["measurements"]] == ["predictor", "outcome"]
    assert reading["measurements"][0]["definition"] == "Meaning."
    assert (
        reading["measurements"][0]["adopted_interpretations"][0]["statement"]
        == "Expert clarification"
    )
