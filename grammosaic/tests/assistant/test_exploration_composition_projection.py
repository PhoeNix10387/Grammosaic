"""Joint-sample overviews retain concentration without enumerating all groups."""

from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.evidence_readings import resolve


def receipt(tool, value, reference="result:exploration", **arguments):
    return {
        "result_ref": reference,
        "tool": tool,
        "status": "ok",
        "input": arguments,
        "data": {"value": value},
    }


@pytest.mark.parametrize(
    "group_field,key", [("family_composition", "root"), ("area_composition", "area")]
)
@pytest.mark.parametrize("population", ["populated", "empty", "unknown"])
def test_composition_overview_and_exact_detail_reads(group_field, key, population):
    rows = {
        "populated": [
            {key: "a", "units": 8, "weight": 2.0},
            {key: "b", "units": 1, "weight": 5.0},
            {key: None, "units": 1, "weight": 3.0},
        ],
        "empty": [],
        "unknown": [{key: None, "units": 10, "weight": 10.0}],
    }[population]
    original = receipt(
        "exploration.read",
        {
            "descriptive": {
                "basis": "language_equal_paired",
                "candidate_units": 13,
                "pair_coverage": {
                    "pairs": 11,
                    "paired_languages": 9,
                    "unpaired_languages": 1,
                    "unpaired_societies": 1,
                },
                "common_units": 10,
                "contribution_count": 15,
                "total_weight": 10,
                group_field: rows,
                "missing_patterns": [{"reasons": {"X": "excluded_by_selection"}, "units": 3}],
                "common_language_categories": [
                    {
                        "language_counts_by_code": {"0": 9, "1": 1},
                        "named_families_with_multiple_codes": 1,
                        "mixed_family_roots": ["a"],
                    }
                ],
            },
        },
    )
    saved = deepcopy(original)
    results = {original["result_ref"]: original}
    projected = compact(original)
    descriptive = projected["data"]["value"]["descriptive"]
    assert group_field not in descriptive
    assert descriptive["pair_coverage"] == original["data"]["value"]["descriptive"]["pair_coverage"]
    summary = descriptive[group_field + "_summary"]
    assert summary["groups"] == len(rows)
    assert summary["named_groups"] == (2 if population == "populated" else 0)
    assert summary["named_units"] == (9 if population == "populated" else 0)
    assert summary["unassigned_units"] == (
        0 if population == "empty" else 1 if population == "populated" else 10
    )
    assert summary["largest_named_group_units"] == (8 if population == "populated" else 0)
    assert summary["largest_named_group_unit_share"] == (
        None if population == "empty" else 0.8 if population == "populated" else 0
    )
    assert summary["largest_named_group_weight"] == (5 if population == "populated" else 0)
    assert summary["largest_named_group_weight_share"] == (
        None if population == "empty" else 0.5 if population == "populated" else 0
    )
    for field in (
        "basis",
        "candidate_units",
        "common_units",
        "contribution_count",
        "total_weight",
        "missing_patterns",
        "common_language_categories",
    ):
        assert descriptive[field] == original["data"]["value"]["descriptive"][field]
    pointer = "/descriptive/" + group_field
    read = summary["rows_read"]
    assert read == projected["detail_reads"][pointer]
    reference = read["arguments"]["result_ref"]
    assert resolve(results, reference) == rows
    exact = compact(
        receipt("evidence.result", rows, result_ref=reference), result_lookup=results.get
    )
    assert exact["data"]["value"] == rows
    for suffix in ("", "#/data", "#/data/value", "#/data/value/descriptive"):
        reference = original["result_ref"] + suffix
        value = resolve(results, reference)
        reread = compact(
            receipt("evidence.result", value, result_ref=reference), result_lookup=results.get
        )
        selected = reread["data"]["value"]
        if not suffix:
            selected = selected["data"]["value"]
        elif suffix == "#/data":
            selected = selected["value"]
        if suffix != "#/data/value/descriptive":
            selected = selected["descriptive"]
        assert selected == descriptive
    assert original == saved
