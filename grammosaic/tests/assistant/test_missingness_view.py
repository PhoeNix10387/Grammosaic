"""Missingness overview retains all group identities and original detail references."""

from copy import deepcopy

from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.evidence_readings import resolve


def test_group_details_remain_addressable_without_repeating_them_in_overview():
    ref = "result:original"
    groups = [
        {
            "dimension": "family_roots",
            "key": "family-1",
            "label": "Family one",
            "denominator": {"unit": "original_language_record", "population": 9, "retained": 4},
            "variables": [{"source_usable_members": 8}],
            "reason_counts": {"no_pair": 5},
            "common_count": 4,
        },
        {
            "dimension": "society_areas",
            "key": None,
            "label": "Unknown area",
            "denominator": {"unit": "original_society_record", "population": 7, "retained": 2},
            "variables": [],
            "reason_counts": {"unknown_coordinate": 5},
            "common_count": 2,
        },
    ]
    value = {
        "denominators": {"languages": 20},
        "conditions": ["Not a missingness mechanism"],
        "descriptive": {"grouped_coverage": [{"dimension": "family_roots", "rows": groups}]},
    }
    saved = {
        "tool": "exploration.read",
        "status": "ok",
        "result_ref": ref,
        "data": {"value": value},
    }
    original = deepcopy(saved)
    model = compact(saved)
    view = model["data"]["value"]
    assert view["denominators"] == value["denominators"]
    assert view["conditions"] == value["conditions"]
    indexed = view["descriptive"]["grouped_coverage"][0]
    assert indexed["groups"] == len(groups) and "rows" not in indexed
    assert indexed["named_groups_with_common_units"] == 1
    assert indexed["unassigned_common_units"] == 2
    reference = indexed["rows_read"]["arguments"]["result_ref"]
    assert resolve({ref: saved}, reference) == groups
    handles = EvidenceHandles()
    handles.register(saved)
    encoded = handles.encode(model)
    assert handles.decode(encoded) == model
    assert saved == original
