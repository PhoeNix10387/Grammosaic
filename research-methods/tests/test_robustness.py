from dataclasses import replace
from math import comb

import pytest

from research_methods.robustness import (
    Estimand,
    Scenario,
    compare_paths,
    group_contrasts,
    group_deletions,
)
from research_methods.sensitivity import compare_sensitivity


def test_settings_versus_changed_target_and_failed_attempts():
    target = Estimand("languages with material", "language", "proportion", "languages", "A")
    alternative = replace(target, unit="family", denominator="families")

    def case(assignment, method, estimate):
        return Scenario(target, {"pairing": assignment, "method": method}, estimate)

    cases = {
        "ref": case("p", "m", 0.25),
        "p": case("q", "m", 0.5),
        "m": case("p", "n", 0.4),
        "pm": case("q", "n", 0.8),
        "f": Scenario(alternative, {"method": "m", "pairing": "p"}, 0.67),
        "unclear": Scenario(target, {"pairing": "p"}, 0.1),
        "failed": Scenario(target, {"pairing": "p", "method": "s"}, None, "singular"),
    }
    paths = [
        ["ref", "p", "pm"],
        ["ref", "m", "pm"],
        ["ref", "failed", "pm"],
        ["ref", "pm"],
        ["ref", "f", "pm"],
    ]
    result = compare_paths(cases, baseline="ref", paths=paths)
    assert list(result["cases"]) == list(cases)
    assert result["comparisons"]["pm"]["status"] == "joint_change"
    assert result["comparisons"]["unclear"]["unsupplied"] == ["method"]
    assert result["comparisons"]["failed"]["delta"] is None
    assert result["cases"]["failed"]["reason"] == "singular"
    assert result["comparisons"]["f"]["delta"] is None
    assert result["comparisons"]["f"]["target_changes"] == ["unit", "denominator"]
    assert [p["separated"] for p in result["paths"]] == [True, True, False, False, False]
    (order,) = result["order_comparisons"]
    assert order["attribution_shift"] == pytest.approx({"pairing": 0.15, "method": -0.15})
    assert result["paths"][0]["steps"][1]["delta"] == pytest.approx(0.3)
    with pytest.raises(ValueError, match="reason"):
        Scenario(target, {"source": "a"}, None)
    with pytest.raises(ValueError, match="both"):
        replace(target, reference="low")


def test_interaction_is_only_identified_from_supported_shared_estimates():
    def pair(a, b, w1, w2):
        return [
            {"unit_key": k, "value": v, "weight": w} for k, v, w in [("a", a, w1), ("b", b, w2)]
        ]

    def parts(left, right):
        return compare_sensitivity(left, {"r": right}, target_key="length")["alternatives"]["r"][
            "decomposition"
        ]

    left, right = pair(0, 10, 1, 1), pair(10, 30, 1, 3)
    comparison = parts(left, right)
    one = comparison["values_and_groups_then_weights"]
    other = comparison["weights_then_values_and_groups"]
    assert (one["first_delta"], one["second_delta"]) == (15, 5)
    assert (other["first_delta"], other["second_delta"]) == (2.5, 17.5)
    assert comparison["interaction_delta"] == 2.5
    assert parts(pair(0, 10, 1e-200, 1e-200), pair(10, 30, 1e200, 3e200))[
        "interaction_delta"
    ] == pytest.approx(2.5)
    blank = parts(pair(0, None, 1, 1), pair(1, 2, 0, 1))
    assert blank["status"] == "one_order_only"
    assert blank["weights_then_values_and_groups"]["first_delta"] is None
    assert blank["interaction_delta"] is None
    disjoint = parts(pair(0, None, 1, 0), pair(None, 1, 0, 1))
    assert disjoint["status"] == "insufficient_support"
    assert disjoint["interaction_delta"] is None


def grouped():
    frame = [
        ("A", "x", "yes", 1),
        ("A", "x", "no", 1),
        ("A", "y", "yes", 1),
        ("B", "x", "yes", 1),
        ("B", "y", "no", 1),
        ("B", "y", "yes", 0),
        ("C", "x", "yes", 1),
        ("C", "y", None, 1),
        (None, "x", "yes", 1),
    ]
    return [
        dict(unit_key=str(i), group=g, root=r, area="a", value=v, weight=w)
        for i, (r, g, v, w) in enumerate(frame)
    ]


def test_strata_positive_support_distinct_from_pooled_and_marginal_contrasts():
    options = dict(
        strata=("root", "area"), contrast=("x", "y"), statistic="proportion", category="yes"
    )
    result = group_contrasts(grouped(), **options)
    assert result["unknown_rows"] == [8]
    assert result["rows"] == [0, 1, 2, 3, 4]
    assert result["groups"][1]["groups"][1]["rows"] == [4]
    assert result["groups"][1]["all_rows"] == [3, 4, 5]
    assert result["all"]["estimate"] == pytest.approx(0.5 - 0.8)
    assert result["pooled"]["estimate"] == pytest.approx(0.5 - 2 / 3)
    assert result["estimate"] == pytest.approx((3 * 0.5 - 2) / 5)
    assert group_contrasts(grouped(), **options, weighting="equal")["estimate"] == -0.25
    custom = {("A", "a"): 1e-120, ("B", "a"): 3e-120}
    assert group_contrasts(grouped(), **options, weighting=custom)["estimate"] == -0.625
    limited = group_contrasts(grouped(), **options, minimum=2)
    assert limited["estimate"] is None and limited["rows"] == []
    assert limited["pooled"]["estimate"] is None
    removed = group_deletions(result, sizes=[1, 2])
    assert len(removed["attempts"]) == comb(2, 1) + comb(2, 2)
    assert removed["attempts"][0]["removed_rows"] == [0, 1, 2]
    assert removed["attempts"][0]["delta"] == pytest.approx(-0.9)
    assert removed["attempts"][2]["estimate"] is None
    assert removed["attempts"][2]["reason"] == "no_groups_left"
    fitted = group_deletions(result, recalculate=lambda ids: len(ids) if 1 in ids else "no anchor")
    assert fitted["baseline"] == 5 and fitted["attempts"][0]["reason"] == "no anchor"
    assert fitted["attempts"][1]["delta"] == -2


def test_unresolved_stratum_components_do_not_form_a_comparison_group():
    frame = grouped()
    frame[0]["root"] = float("nan")
    frame[1]["area"] = ("known region", None)
    result = group_contrasts(
        frame,
        strata=("root", "area"),
        contrast=("x", "y"),
        statistic="proportion",
        category="yes",
    )
    assert result["unknown_rows"] == [0, 1, 8]
    assert result["rows"] == [3, 4]


def test_losing_a_required_stratum_changes_target_instead_of_silently_reweighting():
    rows = [
        dict(unit_key="A", root="east", group="village", value=1, weight=1),
        dict(unit_key="B", root="east", group="village", value=0, weight=1),
        dict(unit_key="C", root="west", group="village", value=1, weight=1),
        dict(unit_key="D", root="west", group="town", value=0, weight=1),
    ]
    options = dict(strata=("root",), contrast=("village", "town"))
    actual = group_contrasts(rows, **options, weighting="equal")
    fixed = group_contrasts(rows, **options, weighting={("east",): 1, ("west",): 1})
    assert actual["estimate"] == -1 and actual["scope"] == "observed_supported_strata"
    assert fixed["estimate"] is None and fixed["supported_estimate"] == -1
    assert fixed["missing_strata"] == [("east",)]
    assert fixed["all"]["estimate"] == pytest.approx(-2 / 3)
    with pytest.raises(ValueError, match="fixed target"):
        group_deletions(fixed)
    no_rows = group_contrasts(rows[2:], **options, weighting={("east",): 1, ("west",): 1})
    assert no_rows["estimate"] is None and no_rows["missing_strata"] == [("east",)]
    with pytest.raises(ValueError, match="stratum masses"):
        group_contrasts(rows, **options, weighting={("absent",): -2})
    for row in rows:
        row["origin"] = "only"
    repeated = group_contrasts(rows, **options, observation="origin")
    assert repeated["estimate"] is None and repeated["groups"][-1]["observations"]["shared"] == 1
