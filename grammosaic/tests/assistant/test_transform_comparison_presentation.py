"""Saved transformation comparisons defer rows without losing scientific summaries."""

from copy import deepcopy

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.evidence_readings import resolve


def comparison():
    def cell(value, reason, transform_reason=None):
        return {
            "value": value,
            "reason": reason,
            "observations": [{"raw_value": value, "transform_reason": transform_reason}],
        }

    return {
        "tool": "workspace.transform.read",
        "status": "ok",
        "result_ref": "result:comparison",
        "input": {"variable_id": "derived:output", "reading": "comparison"},
        "data": {
            "value": {
                "variable_id": "derived:output",
                "method": {"kind": "numeric", "function": "ln"},
                "scope": {"family_roots": ["family:original"]},
                "unit": "original_language_record",
                "variables": [
                    {
                        "variable_id": identity,
                        "name": name,
                        "measurement_unit": "source units",
                        "distribution": {
                            "valid_units": count,
                            "excluded_units": 3 - count,
                            "exclusion_reasons": excluded,
                        },
                    }
                    for identity, name, count, excluded in (
                        ("source:input", "Original meaning", 2, {"source_missing": 1}),
                        (
                            "derived:output",
                            "Log transformed meaning",
                            1,
                            {"transform_undefined": 1, "source_missing": 1},
                        ),
                    )
                ],
                "rows": [
                    {
                        "object_key": f"language:{index}",
                        "name": f"Language {index}",
                        "unit": "original_language_record",
                        "values": {"source:input": before, "derived:output": after},
                    }
                    for index, (before, after) in enumerate(
                        [
                            (cell(1, "usable"), cell(0, "usable")),
                            (
                                cell(0, "usable"),
                                cell(None, "transform_undefined", "nonpositive_log_input"),
                            ),
                            (cell(None, "source_missing"), cell(None, "source_missing")),
                        ]
                    )
                ],
                "conditions": [
                    "Only recorded application objects; no imputation or source reread."
                ],
            }
        },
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


def test_comparison_retains_distributions_scopes_conditions_and_failure_counts():
    original = comparison()
    before = deepcopy(original)
    view = compact(original)["data"]["value"]
    assert original == before
    assert "rows" not in view
    assert view["row_count"] == 3
    for key in ("method", "scope", "unit", "variables", "conditions"):
        assert view[key] == original["data"]["value"][key]
    assert view["availability_transitions"]["source:input"] == [
        {"input_reason": "source_missing", "output_reason": "source_missing", "object_count": 1},
        {"input_reason": "usable", "output_reason": "transform_undefined", "object_count": 1},
        {"input_reason": "usable", "output_reason": "usable", "object_count": 1},
    ]
    assert view["observation_transform_reason_counts"] == {
        "derived:output": {"nonpositive_log_input": 1}
    }
    assert view["rows_read"]["arguments"]["result_ref"] == "result:comparison#/data/value/rows"
    assert view["definition_parameters_and_membership_read"] == {
        "tool": "workspace.transform.read",
        "arguments": {"variable_id": "derived:output", "reading": "overview"},
    }


def test_parent_rereads_keep_projection_and_row_directory_keeps_exact_row_reads():
    original = comparison()
    projected = compact(original)
    assert reread(original, "") == projected
    assert reread(original, "/data") == projected["data"]
    assert reread(original, "/data/value") == projected["data"]["value"]
    directory = reread(original, "/data/value/rows")
    assert len(directory) == 3
    for index, item in enumerate(directory):
        assert "values" not in item
        assert item["object_key"] == f"language:{index}"
        assert item["row_read"]["arguments"]["result_ref"] == (
            f"result:comparison#/data/value/rows/{index}"
        )
        assert (
            reread(original, f"/data/value/rows/{index}")
            == original["data"]["value"]["rows"][index]
        )
    pointer = "/data/value/rows/1/values/derived:output/observations/0/transform_reason"
    assert reread(original, pointer) == "nonpositive_log_input"


def test_comparison_projection_follows_evidence_wrapper_without_changing_deep_values():
    original = comparison()
    wrapper = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "result:wrapper",
        "input": {"result_ref": "result:comparison#/data/value"},
        "data": {"value": original["data"]["value"]},
    }
    lookup = {"result:comparison": original, "result:wrapper": wrapper}.__getitem__
    assert reread(wrapper, "/data/value", lookup) == compact(original)["data"]["value"]
    assert reread(wrapper, "/data/value/rows/1", lookup) == original["data"]["value"]["rows"][1]
