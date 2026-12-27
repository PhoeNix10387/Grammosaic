"""Scientific changes are readable without duplicating unchanged adopted readings."""

from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.evidence_readings import resolve


@pytest.mark.parametrize(
    "before,after", [(None, ["a"]), (["a"], []), ([], None), ([True, 1, "1"], [1, "1"])]
)
def test_adoption_change_overview_preserves_typed_selection_and_exact_readings(before, after):
    readings = {
        side: {
            "adoption": {
                "measurement": {"id": "measurement", "digest": "definition"},
                "interpretations": [{"id": "interpretation", "digest": "rules"}],
                "scope": {"kind": "society", "society_areas": None},
                "representation": None,
                "included_codes": codes,
            },
            "measurement": {"definition": "Mixed is a substantive category."},
            "interpretations": [{"statement": "Unknown is source missing; mixed is not missing."}],
        }
        for side, codes in (("before", before), ("after", after))
    }
    # Match Adoption's actual serialization: unrestricted categories omit the field.
    for side, codes in (("before", before), ("after", after)):
        if codes is None:
            readings[side]["adoption"].pop("included_codes")
    value = {
        "id": "change",
        "content": "Category eligibility updated",
        "text": "Category eligibility updated",
        "status": "active",
        "pending_impacts": [{"id": "finding", "reason": "The adopted sample changed"}],
        "operation": {
            "name": "material_adoption_changed",
            "outcome": "succeeded",
            "before": {"material_id": "material", "adoption": {"id": "material", "digest": "old"}},
            "after": {"material_id": "material", "adoption": {"id": "material", "digest": "new"}},
            "changed_aspects": ["included_codes"],
            "readings": readings,
        },
    }
    original = {
        "tool": "research.record.read",
        "status": "ok",
        "result_ref": "E1",
        "data": {"value": value},
    }
    frozen = deepcopy(original)
    projected = compact(original)
    shown = projected["data"]["value"]
    assert shown["pending_impacts"] == value["pending_impacts"]
    change = shown["operation"]
    assert change["changed_values"]["included_codes"] == {"before": before, "after": after}
    assert set(change["unchanged_aspects"]) == {
        "measurement",
        "interpretations",
        "scope",
        "representation",
    }
    assert "readings" not in change
    assert change["before"] == value["operation"]["before"]
    assert change["after"] == value["operation"]["after"]
    ref = projected["detail_reads"]["operation.readings"]["arguments"]["result_ref"]
    lookup = {"E1": original}
    assert resolve(lookup, ref) == readings
    # Whole-record rereads use the same overview; explicit readings remain exact.
    for pointer in ("", "#/data", "#/data/value"):
        raw = resolve(lookup, "E1" + pointer)
        request = {
            "tool": "evidence.result",
            "status": "ok",
            "result_ref": "E2",
            "input": {"result_ref": "E1" + pointer},
            "data": {"value": raw},
        }
        reread = compact(request, result_lookup=lookup.__getitem__)
        body = reread["data"]["value"]
        if not pointer:
            body = body["data"]["value"]
        elif pointer == "#/data":
            body = body["value"]
        assert body == shown
    request = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "E3",
        "input": {"result_ref": ref},
        "data": {"value": readings},
    }
    assert compact(request, result_lookup=lookup.__getitem__)["data"]["value"] == readings
    assert original == frozen


def test_adoption_change_without_expanded_readings_does_not_invent_values():
    original = {
        "tool": "research.record.read",
        "status": "ok",
        "result_ref": "E1",
        "data": {
            "value": {
                "id": "change",
                "operation": {
                    "name": "material_adoption_changed",
                    "changed_aspects": ["included_codes"],
                },
            }
        },
    }
    shown = compact(original)
    assert shown["data"] == original["data"]
    assert "detail_reads" not in shown
