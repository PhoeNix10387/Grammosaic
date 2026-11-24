"""Derived definitions stay scientific while object arrays have exact readers."""

from copy import deepcopy

from grammosaic.assistant.workflows.tool_feedback import compact, review_feedback


def measurement():
    return {
        "tool": "analysis.measurement",
        "status": "ok",
        "result_ref": "E31",
        "data": {
            "value": {
                "variable": {
                    "definition": "1 if either input is 1; 0 if both 0; otherwise missing"
                },
                "derivation": {
                    "estimation_status": "not_applicable",
                    "estimation_members": None,
                    "application_members": [{"language_id": str(i)} for i in range(2467)],
                    "observations": [{"language_id": "0", "value": None}],
                    "fixed_parameters": {"rule": "otherwise missing"},
                    "input_definitions": [
                        {
                            "definition": "Full source definition",
                            "value_domain": {"categories": [0, 1]},
                        }
                    ],
                    "input_interpretations": {"input": [{"statement": "Zero means absence"}]},
                    "operation_chain": [
                        {"kind": "code", "parameters": {"estimation_status": "not_applicable"}}
                    ],
                    "counts": {"observed": 2, "missing": 1},
                },
            }
        },
    }


def evidence(reference, value):
    return {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "E32",
        "input": {"result_ref": reference},
        "data": {"value": value},
    }


def test_default_and_reviewer_preserve_complete_science_without_membership_arrays():
    original = measurement()
    before = deepcopy(original)
    for projected in (compact(original)["data"]["value"], review_feedback(original)["data"]):
        assert projected["variable"] == original["data"]["value"]["variable"]
        derivation = projected["derivation"]
        for field in (
            "fixed_parameters",
            "input_definitions",
            "input_interpretations",
            "operation_chain",
            "counts",
            "estimation_status",
        ):
            assert derivation[field] == before["data"]["value"]["derivation"][field]
        assert derivation["application_members"]["count"] == 2467
        assert derivation["estimation_members"]["state"] == "not_declared"
        assert derivation["observations"]["count"] == 1
    assert original == before


def test_exact_reads_including_nested_evidence_keep_original_details():
    original = measurement()
    saved = {"E31": original}
    whole = compact(evidence("E31", original), result_lookup=saved.__getitem__)
    assert (
        whole["data"]["value"]["data"]["value"]["derivation"]["application_members"]["count"]
        == 2467
    )
    for field in (
        "derivation",
        "derivation/application_members",
        "derivation/observations",
        "derivation/input_definitions",
    ):
        value = original["data"]["value"]
        for part in field.split("/"):
            value = value[part]
        read = evidence("E31#/data/value/" + field, value)
        saved["E32"] = read
        assert compact(read, result_lookup=saved.__getitem__)["data"]["value"] == value
        nested = evidence("E32#/data/value", value)
        assert compact(nested, result_lookup=saved.__getitem__)["data"]["value"] == value
    for pointer, value in (("/data", original["data"]), ("/data/value", original["data"]["value"])):
        read = compact(evidence("E31#" + pointer, value), result_lookup=saved.__getitem__)
        selected = read["data"]["value"]
        if pointer == "/data":
            selected = selected["value"]
        assert selected["derivation"]["application_members"]["count"] == 2467
