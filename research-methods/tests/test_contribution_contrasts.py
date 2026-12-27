"""A row can belong to the allocation frame without being a contrast member."""

import json
from copy import deepcopy
from fractions import Fraction
from math import fsum

import pytest

from research_methods.contributions import allocate_contributions
from research_methods.robustness import group_contrasts
from research_methods.sensitivity import compare_sensitivity, estimate_contrast

TARGET = dict(statistic="proportion", category=1, contrast=("B", "A"), observation="language_id")


def records():
    return [
        dict(
            unit_key=(language, f"s{i}"),
            language_id=language,
            value=int(language == "L"),
            group=group,
            family="F",
            source={"row": i + 2},
        )
        for i, (language, group) in enumerate(
            [("L", "A"), ("L", "A"), ("L", "B"), ("L", "C"), ("M", "A"), ("N", "B"), ("O", "B")]
        )
    ]


@pytest.mark.parametrize(
    "unit, within, weights, expected",
    [
        ("unit_key", (), [1, 1, 1, 1], Fraction(2, 3) - Fraction(1, 3)),
        ("language_id", (), [0.25] * 4, Fraction(1, 3) - Fraction(1, 9)),
        ("language_id", ("group",), [0.5, 0.5, 1, 1], Fraction(1, 2) - Fraction(1, 3)),
    ],
)
def test_each_original_can_be_recovered_from_either_side(unit, within, weights, expected):
    frame = records()
    before = deepcopy(frame)
    allocation = allocate_contributions(frame, unit=unit, within=within)
    assert allocation["unit"] == unit and allocation["within"] == list(within)
    assert allocation["rows"] == list(range(7))
    assert [r["weight"] for r in allocation["members"]] == weights + [1, 1, 1]
    assert allocation["method_references"][0]["url"].startswith("https://doi.org/")
    result = estimate_contrast(allocation, **TARGET)
    assert result["direction"] == "comparison_minus_reference"
    assert result["estimate"] == pytest.approx(float(expected))
    assert result["observations"]["shared"] == 1
    assert result["observations"]["distinct_per_side"] == [3, 2]
    assert result["rows"] == [0, 1, 2, 4, 5, 6] and result["excluded_rows"]["other_group"] == [3]
    assert result["selected_rows"] == allocation["rows"]
    base, comparison = result["groups"]
    assert base["rows"] == [2, 5, 6] and base["event_rows"] == [2]
    assert comparison["rows"] == [0, 1, 4] and comparison["event_rows"] == [0, 1]
    for side in result["groups"]:
        for field, indices in (
            ("weighted_numerator", "event_rows"),
            ("weight_denominator", "rows"),
        ):
            assert side[field] == fsum(allocation["members"][i]["weight"] for i in side[indices])
    reversed_target = {**TARGET, "contrast": ("A", "B")}
    assert estimate_contrast(allocation, **reversed_target)["estimate"] == -result["estimate"]
    assert frame == before
    assert all(r["source"] == frame[i]["source"] for i, r in enumerate(allocation["members"]))


def test_changing_members_then_reallocating_is_a_separate_step():
    frame = records()
    keep = [0, 1, 4, 5]
    first = allocate_contributions(frame, unit="language_id")
    retained = estimate_contrast(first, positions=reversed(keep), **TARGET)
    new = allocate_contributions(first["members"], unit="language_id", positions=keep)
    redistributed = estimate_contrast(json.loads(json.dumps(new)), **TARGET)
    assert retained["estimate"] == pytest.approx(1 / 3)
    assert redistributed["estimate"] == 0.5
    assert retained["rows"] == redistributed["rows"] == keep
    assert retained["allocation"]["rows"] == list(range(7))
    assert redistributed["allocation"]["rows"] == keep
    assert retained["excluded_rows"]["after_allocation"] == [2, 3, 6]
    assert redistributed["excluded_rows"]["before_allocation"] == [2, 3, 6]
    assert redistributed["groups"][0]["rows"] == [5]
    assert first["members"][0]["weight"] == 0.25
    assert new["members"][0]["weight"] == 0.5
    check = compare_sensitivity(
        first["members"],
        {"limited": new["members"]},
        target_key="observed",
        statistic="proportion",
        category=1,
        contrast=("B", "A"),
    )["alternatives"]["limited"]
    assert check["decomposition"]["baseline_shared"]["estimate"] == retained["estimate"]
    assert check["estimate"] == redistributed["estimate"]
    assert check["support"]["weight_changed"] == [("L", "s0"), ("L", "s1")]


def test_no_events_and_no_observations_have_different_results():
    rows = [dict(row, value=0) for row in records()]
    allocation = allocate_contributions(rows, unit="language_id")
    zeros = estimate_contrast(allocation, **TARGET)
    assert zeros["estimate"] == 0
    for side in zeros["groups"]:
        assert side["event_rows"] == [] and side["weighted_numerator"] == 0
        assert side["weight_denominator"] > 0 and side["estimate"] == 0
    for empty in [
        estimate_contrast(allocation, positions=[], **TARGET),
        estimate_contrast(allocate_contributions(rows, unit="unit_key", positions=[]), **TARGET),
    ]:
        assert empty["rows"] == []
        assert empty["status"] == "insufficient_support" and empty["estimate"] is None
        assert all(s["weight_denominator"] == 0 and s["estimate"] is None for s in empty["groups"])
    assert estimate_contrast(allocation, positions=[0, 1], **TARGET)["estimate"] is None


@pytest.mark.parametrize("invalid", [[0, 0], [True], [False], [0.0], ["0"], [-1], [7], "", 0])
def test_restrictions_are_positions_in_the_original_frame(invalid):
    frame = records()
    with pytest.raises(ValueError, match="positions"):
        allocate_contributions(frame, unit="unit_key", positions=invalid)
    allocation = allocate_contributions(frame, unit="language_id")
    with pytest.raises(ValueError, match="positions"):
        estimate_contrast(allocation, positions=invalid, **TARGET)
    with pytest.raises(ValueError, match="positions"):
        group_contrasts(allocation, strata=["family"], positions=invalid, **TARGET)


def test_member_identity_and_selected_frame_cannot_be_ambiguous():
    frame = records()
    with pytest.raises(ValueError, match="unique"):
        allocate_contributions([*frame, frame[0]], unit="language_id")
    with pytest.raises(ValueError, match="nonempty"):
        allocate_contributions([dict(frame[0], unit_key=("a", ""))], unit="unit_key")
    for fields in ("group", ["group", "group"], ["language_id"], [""]):
        with pytest.raises(ValueError):
            allocate_contributions(frame, unit="language_id", within=fields)
    weighted = [dict(row, weight=i + 1) for i, row in enumerate(frame)]
    for unit, fields in (("language_id", ["weight"]), ("weight", [])):
        with pytest.raises(ValueError, match="output weight"):
            allocate_contributions(weighted, unit=unit, within=fields)
    allocation = allocate_contributions(frame, unit="language_id", positions=[2, 3, 4])
    with pytest.raises(ValueError, match="positions"):
        estimate_contrast(allocation, **TARGET, positions=[0])
    allocation["rows"][0] = 3
    with pytest.raises(ValueError, match="positions"):
        estimate_contrast(allocation, **TARGET)


def test_equal_display_values_and_distinct_codes_do_not_share_a_unit():
    rows = [
        dict(row, group=code) for row, code in zip(records()[:4], [1, True, "1", 1.0], strict=True)
    ]
    allocation = allocate_contributions(rows, unit="language_id", within=["group"])
    assert [r["weight"] for r in allocation["members"]] == [1, 1, 1, 1]
    result = estimate_contrast(allocation, **{**TARGET, "contrast": (1, True)})
    assert [s["rows"] for s in result["groups"]] == [[0], [1]]
    assert result["estimate"] == 0
    assert result["observations"]["maximum_disjoint_pairs"] == 0
    with pytest.raises(ValueError, match="observed type"):
        estimate_contrast(allocation, **{**TARGET, "category": "1"})


def test_disjoint_witnesses_determine_strata_eligibility_but_do_not_select_the_members():
    frame = records()
    # Each of these three layers has two observed sides. The first reuses
    # the same language, the second has one per side, the last has both cases.
    data = [
        dict(frame[i], unit_key=str(k), family=f)
        for k, (i, f) in enumerate(
            [(0, "one"), (2, "one"), (4, "two"), (5, "two"), (0, "mix"), (2, "mix"), (6, "mix")]
        )
    ]
    allocation = allocate_contributions(data, unit="unit_key")
    options = dict(strata=["family"], minimum=1, weighting="equal", **TARGET)
    either = group_contrasts(allocation, **options, require_disjoint=False)
    different = group_contrasts(allocation, **options, require_disjoint=True)
    assert either["rows"] == list(range(7))
    assert different["rows"] == [2, 3, 4, 5, 6]
    assert different["observation"] == "language_id" and different["require_disjoint"]
    assert different["excluded_rows"]["insufficient_disjoint_observations"] == [0, 1]
    one, two, mix = different["groups"]
    assert one["exclusion_reason"] == "insufficient_disjoint_observations"
    assert one["observations"]["shared"] == 1
    assert two["observations"]["distinct_per_side"] == [1, 1] and two["supported"]
    assert mix["observations"]["positions"] == [4, 6]
    assert mix["rows"] == [4, 5, 6]
    assert mix["groups"][0]["weight_denominator"] == 2
    assert different["estimate"] == 0.25 and either["estimate"] == pytest.approx(1 / 6)
    assert different["pooled"]["estimate"] == pytest.approx(1 / 2 - 1 / 3)
    assert group_contrasts(allocation, **{**options, "minimum": 2})["rows"] == []
    with pytest.raises(ValueError):
        group_contrasts(allocation, **options, require_disjoint=1)


def test_stratum_sources_keep_original_positions_across_both_restrictions():
    frame = records()
    frame[2]["family"] = None
    frame[5]["value"] = None
    allocation = allocate_contributions(frame, unit="language_id", positions=[1, 2, 3, 4, 5, 6])
    result = group_contrasts(
        allocation, strata=["family"], positions=[1, 2, 3, 5, 6], weighting="equal", **TARGET
    )
    assert result["excluded_rows"] == {
        "before_allocation": [0],
        "after_allocation": [4],
        "other_group": [3],
        "missing_value": [5],
        "unknown_stratum": [2],
    }
    assert result["rows"] == [1, 6]
    assert result["groups"][0]["all_rows"] == [1, 3, 5, 6]
    assert result["pooled"]["groups"][1]["event_rows"] == [1]
    assert result["pooled"]["groups"][1]["weight_denominator"] == 1 / 3
