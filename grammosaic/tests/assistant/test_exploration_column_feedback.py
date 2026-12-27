from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.evidence_readings import resolve


def column(column_id="material:a", semantic="substantive"):
    rule = dict(
        code="?",
        semantic=semantic,
        support="project_interpreted",
        basis="Expert reading",
        unresolved_information="The source does not distinguish mixed cases.",
        evidence=[{"ordinal": 3}],
    )
    interpretation = dict(
        id="reading:" + column_id,
        measurement={"id": "m", "digest": "frozen"},
        statement="A research-specific reading",
        basis="Source and expert judgment",
        category_rules=[rule],
        evidence=[{"ordinal": 3}],
    )
    return dict(
        variable_id="m",
        column_id=column_id,
        adoption={"id": column_id, "digest": "adopted"},
        scope={"family_roots": ["family"]},
        measurement=dict(
            id="m",
            name="Scientific measure",
            definition="Full operational definition",
            bindings=[{"table": "observations"}],
            derivation={"parameters": {"x": 1}},
            evidence=[{"ordinal": 1}],
            value_domain={
                "categories": [
                    {
                        "code": "?",
                        "label": "Mixed or unresolved",
                        "description": "Meaningful category",
                        "evidence": [{"ordinal": 2}],
                    }
                ]
            },
        ),
        interpretation=interpretation,
        adopted_interpretations=[interpretation],
        object_binding={"table": "observations"},
        source_code_counts=[{"code": "?", "count": 7, "semantic": semantic}],
        coverage={"units": 9, "units_with_usable_value": 7, "status_counts": {semantic: 7}},
    )


def receipt(tool, value):
    return dict(
        tool=tool, status="ok", result_ref="receipt:original", data={"value": value}, error=None
    )


@pytest.mark.parametrize("tool", ["exploration.read", "exploration.compare"])
def test_projection_preserves_distinct_adopted_meanings_and_scientific_counts(tool):
    left, right = column(), column("material:b", "unknown")
    if tool == "exploration.read":
        value = dict(
            variables=[left, right],
            descriptive={
                "common_units": 7,
                "total_weight": 4.5,
                "variables": [
                    {
                        "column_id": "material:b",
                        "excluded_units": 2,
                        "exclusion_reasons": {"unknown": 2},
                    }
                ],
            },
            limitations=["Scope is restricted"],
        )
    else:
        value = dict(
            left={"columns": [left], "counts": {"common_units": 7, "total_weight": 4.5}},
            right={"columns": [right], "counts": {"common_units": 5, "total_weight": 3.5}},
            counts={"shared": 5, "left_only": 2},
            shared=[{"left_weight": 1, "right_weight": 0.5, "weight_difference": -0.5}],
            limitations=["Scope is restricted"],
        )
    original = receipt(tool, value)
    saved = deepcopy(original)
    projected = compact(original)
    assert original == saved
    view = projected["data"]["value"]
    columns = (
        view["variables"]
        if tool == "exploration.read"
        else [view["left"]["columns"][0], view["right"]["columns"][0]]
    )
    for source, shown in zip((left, right), columns, strict=True):
        for field in ("column_id", "adoption", "scope", "coverage"):
            assert shown[field] == source[field]
        if tool == "exploration.read":
            assert "source_code_counts" not in shown
            ref = shown["source_code_counts_read"]["arguments"]["result_ref"]
            assert resolve({original["result_ref"]: original}, ref) == source["source_code_counts"]
        else:
            assert shown["source_code_counts"] == source["source_code_counts"]
        assert (
            shown["measurement"]["value_domain"]["categories"][0]["label"] == "Mixed or unresolved"
        )
        assert "definition" not in shown["measurement"]
        assert "bindings" not in shown["measurement"]
        assert len(shown["interpretation_summary"]) == 1
        assert (
            shown["effective_category_rules"][0]["unresolved_information"]
            == source["interpretation"]["category_rules"][0]["unresolved_information"]
        )
    assert [c["effective_category_rules"][0]["semantic"] for c in columns] == [
        "substantive",
        "unknown",
    ]
    assert view["limitations"] == value["limitations"]
    if tool == "exploration.read":
        assert view["descriptive"] == value["descriptive"]
    else:
        assert view["counts"] == value["counts"]
        assert view["shared"] == value["shared"]
        assert view["left"]["counts"] == value["left"]["counts"]
        assert view["right"]["counts"] == value["right"]["counts"]


@pytest.mark.parametrize(
    "tool,path", [("exploration.read", "/variables/0"), ("exploration.compare", "/left/columns/0")]
)
@pytest.mark.parametrize(
    "detail", ["", "/measurement", "/measurement/definition", "/adopted_interpretations"]
)
def test_explicit_column_details_and_nested_receipt_reads_remain_exact(tool, path, detail):
    source = column()
    value = (
        {"variables": [source], "descriptive": {}}
        if tool == "exploration.read"
        else {"left": {"columns": [source]}}
    )
    original = receipt(tool, value)
    selected = source
    for key in detail.split("/")[1:]:
        selected = selected[key]
    read = receipt("evidence.result", selected)
    read["result_ref"] = "receipt:detail"
    read["input"] = {"result_ref": original["result_ref"] + "#/data/value" + path + detail}
    lookup = {original["result_ref"]: original, read["result_ref"]: read}
    assert compact(read, result_lookup=lookup.__getitem__)["data"]["value"] == selected
    nested = receipt("evidence.result", selected)
    nested["input"] = {"result_ref": read["result_ref"] + "#/data/value"}
    assert compact(nested, result_lookup=lookup.__getitem__)["data"]["value"] == selected


def test_error_is_not_projected():
    error = {
        "tool": "exploration.compare",
        "status": "error",
        "data": None,
        "error": "incompatible bases",
    }
    assert compact(error) == error


def test_effective_rules_replace_source_reading_without_merging_json_code_identities():
    source = column()
    source["interpretation"] = deepcopy(source["interpretation"])
    source["interpretation"]["id"] = "source-reading"
    source["interpretation"]["category_rules"][0]["semantic"] = "uninterpreted"
    source["interpretation"]["category_rules"].extend(
        [
            {"code": True, "semantic": "unknown", "support": "insufficient", "basis": "Boolean"},
            {"code": 1, "semantic": "substantive", "support": "source_declared", "basis": "Number"},
        ]
    )
    result = receipt("exploration.read", {"variables": [source], "descriptive": {}})
    shown = compact(result)["data"]["value"]["variables"][0]
    assert len(shown["interpretation_summary"]) == 2
    rules = shown["effective_category_rules"]
    assert [rule["semantic"] for rule in rules] == ["substantive", "unknown", "substantive"]
    assert [rule["basis"] for rule in rules] == ["Expert reading", "Boolean", "Number"]


@pytest.mark.parametrize("tool", ["exploration.read", "exploration.compare"])
def test_category_declaration_does_not_replace_observation_conflict_counts(tool):
    source = column()
    source["source_code_counts"] = [
        {"code": "?", "count": 7, "semantic": "mixed", "support": "conflicting"}
    ]
    source["coverage"] = {"units": 7, "units_with_usable_value": 0, "status_counts": {"mixed": 7}}
    value = (
        {"variables": [source], "descriptive": {}}
        if tool == "exploration.read"
        else {"left": {"columns": [source]}}
    )
    projected = compact(receipt(tool, value))
    data = projected["data"]["value"]
    shown = data["variables"][0] if tool == "exploration.read" else data["left"]["columns"][0]
    assert shown["effective_category_rules"][0]["semantic"] == "substantive"
    assert shown["source_code_counts"] == source["source_code_counts"]
    assert shown["coverage"] == source["coverage"]
    assert "actual value validity" in projected["reading_note"]
