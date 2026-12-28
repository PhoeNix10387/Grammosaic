"""Independent checks use completions, not the fractional solver's selected witnesses."""

from fractions import Fraction as F
from itertools import product
from random import Random

import pytest

from research_methods.identification import (
    Interval,
    Unknown,
    configurations,
    linear_bounds,
    one_at_a_time,
    ratio_bounds,
    threshold_options,
    unresolved,
)

RATIONALE = dict(
    target="Eligible languages with feature",
    assumptions="Fixed observed frame. Unresolved languages may have either value.",
)


def test_change_one_original_across_all_contributions_and_rebuild_support():
    facts = [
        Unknown("A", "conflict", [0, 1, None], (i for i in [0, 1])),
        Unknown("B", "conflict", [1, 0, None], [2]),
    ]
    original = {"A": 0, "B": 1}

    def difference(values):
        # A has a pairing on each side. One alternative changes both occurrences.
        left, right = [values["A"]], [values["A"], values["B"]]
        values.clear()  # A local change must not alter another trial.
        if left[0] is None:
            return "reference lost"
        known = [x for x in right if x is not None]
        return F(sum(known), len(known)) - left[0]

    out = one_at_a_time(facts, difference, baseline=original, **RATIONALE)
    assert out["baseline"]["estimate"] == F(1, 2)
    assert out["baseline"]["assignment"] == original == {"A": 0, "B": 1}
    keep, lost, recode, remove = out["attempts"]
    assert keep["rows"] == [0, 1] and keep["key"] == "A"
    assert keep["before"] == 0 and keep["after"] == 1
    assert keep["delta"] == F(-1, 2)
    assert lost["state"] == "undefined" and lost["reason"] == "reference lost"
    assert lost["estimate"] is lost["delta"] is None
    assert recode["estimate"] == remove["estimate"] == 0
    assert remove["rows"] == [2] and remove["after"] is None
    assert out["method_references"][0]["url"] == "https://doi.org/10.1016/j.envsoft.2010.04.012"


def test_individual_changes_cannot_stand_in_for_joint_alternatives():
    facts = [Unknown(k, "conflict", ["base", "other"]) for k in ("a", "b")]
    baseline = dict.fromkeys("ab", "base")

    def interact(s):
        return int(all(x == "other" for x in s.values()))

    out = one_at_a_time(facts, interact, baseline=baseline, **RATIONALE)
    assert [trial["delta"] for trial in out["attempts"]] == [0, 0]
    assert "bounds" not in out
    assert configurations(facts, interact, **RATIONALE).bounds == (0, 1)
    shared = [Unknown("rule", "conflict", ["base", "other"], [10, 12, 42])]
    out = one_at_a_time(shared, interact, baseline={"rule": "base"}, **RATIONALE)
    assert len(out["attempts"]) == 1
    assert out["attempts"][0]["delta"] == 1
    assert out["attempts"][0]["rows"] == [10, 12, 42]


def test_undefined_baseline_and_infeasible_alternative_have_no_deltas():
    def restriction(s):
        return "scope mismatch" if s.pop("A") == 2 else None

    out = one_at_a_time(
        [Unknown("A", "eligibility", [0, 1, 2])],
        lambda s: 7 if s["A"] == 1 else "no support",
        baseline={"A": 0},
        reject=restriction,
        **RATIONALE,
    )
    assert out["baseline"]["reason"] == "no support"
    feasible, impossible = out["attempts"]
    assert feasible["estimate"] == 7 and feasible["delta"] is None
    assert impossible["state"] == "excluded" and impossible["reason"] == "scope mismatch"
    assert impossible["delta"] is None


def test_excluded_baseline_can_leave_a_readable_alternative():
    evaluations = []

    def evaluate(values):
        evaluations.append(values["group"])
        return 3

    result = one_at_a_time(
        [Unknown("group", "eligibility", [None, "A"])],
        evaluate,
        baseline={"group": None},
        reject=lambda s: "unresolved frame" if s["group"] is None else None,
        **RATIONALE,
    )
    assert evaluations == ["A"]
    assert result["baseline"]["state"] == "excluded"
    assert result["baseline"]["reason"] == "unresolved frame"
    assert result["attempts"][0]["estimate"] == 3
    assert result["attempts"][0]["delta"] is None


def test_nonfinite_difference_cannot_be_reported_as_a_real_change():
    with pytest.raises(ValueError, match="finite"):
        one_at_a_time(
            [Unknown("A", "conflict", [0, 1])],
            lambda s: 1e308 if s["A"] else -1e308,
            baseline={"A": 0},
            **RATIONALE,
        )


def test_long_sensitivity_scan_visits_only_single_changes():
    original = {str(i): 0 for i in range(1000)}
    facts = (Unknown(k, "eligibility", [0, 1]) for k in original)
    visits = []

    def count(s):
        visits.append(sum(s.values()))
        return visits[-1]

    result = one_at_a_time(facts, count, baseline=original, **RATIONALE)
    assert visits == [0] + [1] * 1000
    assert len(result["attempts"]) == 1000


@pytest.mark.parametrize("bad", [{}, {"A": 0, "B": 1}, {"A": True}, {"A": 2}])
def test_baseline_must_supply_precisely_the_original_options(bad):
    with pytest.raises(ValueError, match="baseline"):
        one_at_a_time([Unknown("A", "conflict", [0, 1])], lambda _: 0, baseline=bad, **RATIONALE)


def test_a_shared_decision_cannot_silently_overwrite_another():
    repeated = [Unknown("a", "conflict", [0, 1], [i]) for i in (0, 2)]
    with pytest.raises(ValueError, match="one domain"):
        one_at_a_time(repeated, lambda _: 0, baseline={"a": 0}, **RATIONALE)


def test_observationally_equivalent_extremes_for_one_hundred_units():
    facts = [Unknown(str(i), "missing", [0, 1], [i]) for i in range(60, 100)]
    result = ratio_bounds(facts, lambda _, v: (v, 1), offset=(30, 60), **RATIONALE)
    assert result.bounds == (F(3, 10), F(7, 10))
    assert result.summary()["configurations"] == 2**40
    assert result.summary()["optimization_gap"] == 0
    assert result.summary()["lower_exact"] == "3/10"
    assert result.minimum.rounding_error > 0
    a = [0, 1] * 30 + [result.minimum.assignment[f.key] for f in facts]
    b = [0, 1] * 30 + [result.maximum.assignment[f.key] for f in facts]
    assert a[:60] == b[:60]
    assert sum(a) == 30 and sum(b) == 70
    assert len(result.references) == 2
    assert result.minimum.denominator == result.maximum.denominator == 100


def test_joint_choices_recompute_the_denominator_and_one_weight_per_language():
    facts = [
        Unknown("mapping", "pairing", ["a", "b"], [0]),
        Unknown("second", "pairing", ["a", "b"], [1]),
        Unknown("lang-a", "missing", [0, 1], [0, 1, 2]),
        Unknown("eligible", "eligibility", [None, "include"], [3]),
    ]

    def evaluate(s):
        languages = [s["mapping"], s["second"], "a"] + ([] if s["eligible"] is None else ["c"])
        scores = {"a": s["lang-a"], "b": 0, "c": 1}
        weights = [F(1, languages.count(i)) for i in languages]
        return sum(w * scores[j] for w, j in zip(weights, languages, strict=True)) / sum(weights)

    result = configurations(
        facts,
        evaluate,
        reject=lambda s: "duplicate" if s["mapping"] == s["second"] else None,
        **RATIONALE,
    )
    assert result.excluded == 8 and len(result.cases) == 16
    assert result.bounds == (0, F(2, 3))
    assert result.minimum.assignment["eligible"] is None
    assert result.maximum.assignment["eligible"] == "include"
    assert sum(c.state == "evaluated" for c in result.cases) == 8
    assert sum(c.value == F(1, 2) for c in result.cases) == 2
    assert result.summary()["reasons"] == {"pairing": 2, "missing": 1, "eligibility": 1}


def test_ratio_optimizer_matches_brute_force_under_changing_eligibility_and_exact_ties():
    rng = Random(761)
    for trial in range(120):
        domains = {
            str(j): [
                (F(rng.randint(-7, 9), rng.randint(1, 5)), rng.randint(0, 2))
                for _ in range(rng.randint(1, 4))
            ]
            for j in range(rng.randint(0, 5))
        }
        facts = [
            Unknown(key, "eligibility", tuple(range(len(group)))) for key, group in domains.items()
        ]
        offset = (trial % 3 - 1, trial % 2)
        ans = ratio_bounds(
            facts, lambda k, v, domains=domains: domains[k][v], offset=offset, **RATIONALE
        )
        points = []
        unavailable = 0
        for assignment in product(*domains.values()):
            num = sum((n for n, _ in assignment), F(offset[0]))
            den = sum(d for _, d in assignment) + offset[1]
            if den:
                points.append(num / den)
            else:
                unavailable += 1
        assert ans.undefined == unavailable
        if not points:
            assert ans.status == "undefined"
            continue
        assert (ans.minimum.value, ans.maximum.value) == (min(points), max(points))
        assert (ans.bounds is None) == bool(unavailable)
        for extreme in (ans.minimum, ans.maximum):
            chosen = [domains[k][v] for k, v in extreme.assignment.items()]
            denominator = sum(d for _, d in chosen) + offset[1]
            assert denominator == extreme.denominator
            assert (sum((n for n, _ in chosen), F(offset[0])) / denominator) == extreme.value


def test_crossing_threshold_includes_equality_only_if_admissible():
    assert threshold_options(46, 55, 40) == ("above",)
    assert threshold_options(46, 55, 50) == ("below", "equal", "above")
    assert threshold_options(46, 55, 50, include_equal=False) == ("below", "above")
    assert threshold_options(50, 50, 50) == ("equal",)
    assert threshold_options(50, 50, 50, include_equal=False) == ()
    assert threshold_options(50, 70, 50) == ("equal", "above")
    with pytest.raises(ValueError):
        threshold_options(4, 3, 1)


def test_analytic_range_respects_shared_values_and_missing_limits():
    x = Interval("shared", 2, 5, [0], kind="coarsened")
    y = Interval("shared", 2, 5, [5], kind="coarsened")
    z = Interval("outside", None, None, kind="frame")
    result = linear_bounds([(x, 3), (y, -5), (z, 1), (z, -1)], constant=7, **RATIONALE)
    assert result.bounds == (-3, 3)
    assert result.unknowns[0].rows == (0, 5)
    assert result.minimum.assignment == {"shared": 5}
    assert result.maximum.assignment == {"shared": 2}
    assert result.summary()["optimization_gap"] == 0
    open_end = linear_bounds([(Interval("age", 0, None), -1)], **RATIONALE)
    assert open_end.status == "unresolved" and open_end.bounds is None
    assert open_end.needs == ["age: upper limit"]
    assert open_end.maximum.value == 0 and open_end.minimum is None
    outside = unresolved(**RATIONALE, needs=["coverage beyond the registry"])
    assert outside.bounds is None and outside.status == "unresolved"
    with pytest.raises(ValueError, match="same domain"):
        linear_bounds([(x, 1), (Interval("shared", 0, 1), 1)], **RATIONALE)


def test_feasible_but_undefined_excluded_and_random_are_never_called_proven_bounds():
    ab = [Unknown("A", "conflict", [0, 1])]
    restricted = configurations(ab, lambda r: 1 if r["A"] else "empty group", **RATIONALE)
    assert restricted.undefined == 1 and restricted.bounds is None
    assert restricted.status == "conditional"
    assert restricted.summary()["conditional_lower"] == 1
    impossible = configurations(ab, lambda r: 1, reject=lambda r: "inconsistent", **RATIONALE)
    assert impossible.status == "infeasible" and impossible.excluded == 2
    search = configurations(ab, lambda r: r["A"], draws=100, seed=5, **RATIONALE)
    assert search.bounds is None and search.status == "explored"
    assert "lower" not in search.summary()
    assert search.summary()["seen_lower"] == 0 and search.summary()["seen_upper"] == 1
    assert (
        search.cases == configurations(ab, lambda r: r["A"], draws=100, seed=5, **RATIONALE).cases
    )
    assert configurations([], lambda _: 7, **RATIONALE).status == "identified"
    with pytest.raises(ValueError, match="one domain"):
        configurations(ab + ab, lambda _: 0, **RATIONALE)
    with pytest.raises(ValueError):
        configurations(ab, lambda _: float("inf"), **RATIONALE)
    with pytest.raises(ValueError):
        ratio_bounds(ab, lambda k, v: (0, -1), **RATIONALE)


def test_large_finite_spaces_remain_exact_in_json_without_unbounded_digit_strings():
    import json

    import numpy as np

    facts = [Unknown(str(i), "eligibility", [0, 1]) for i in range(100)]
    result = ratio_bounds(facts, lambda k, v: (v, v) if k == "0" else (0, 0), **RATIONALE)
    summary = json.loads(json.dumps(result.summary()))
    assert result.undefined == 2**99
    assert summary["configurations"] == "2^100"
    assert summary["undefined"] == "2^99"
    assert summary["optimization_gap"] == 0
    assert summary["conditional_lower_exact"] == "1"
    assert threshold_options(np.float32(0.25), np.float32(0.5), F(1, 2)) == ("below", "equal")


def test_disjoint_ratios_condition_and_fixed_denominators_match_joint_enumeration():
    from research_methods.identification import ratio_difference
    from research_methods.verification import Check, Finding, Verification

    opts = (None, 0, 1)
    facts = [Unknown(k, "eligibility", opts, [i]) for i, k in enumerate("abcd")]

    def local(k, v):
        return ((v or 0), int(v is not None))

    def arm(items, known):
        return ratio_bounds(items, local, offset=known, **RATIONALE)

    def difference(a, b):
        return ratio_difference(reference=a, comparison=b, **RATIONALE)

    for event, recorded in [(0, 0), (0, 1), (1, 1)]:
        reference = arm(facts[:2], (event, recorded))
        comparison = arm(facts[2:], (2, 3))
        result = difference(reference, comparison)

        def compute(d, *, event=event, recorded=recorded):
            x = [v for k, v in d.items() if k in "ab" and v is not None]
            y = [v for k, v in d.items() if k in "cd" and v is not None]
            if not recorded + len(x):
                return None
            return F(2 + sum(y), 3 + len(y)) - F(event + sum(x), recorded + len(x))

        exhaustive = configurations(facts, compute, **RATIONALE)
        assert result.undefined == exhaustive.undefined
        assert result.status == exhaustive.status
        for reported, expected in [
            (result.minimum, exhaustive.minimum),
            (result.maximum, exhaustive.maximum),
        ]:
            assert reported.value == expected.value == compute(reported.assignment)
            sides = reported.sides
            values = [F(p["numerator"]) / F(p["denominator"]) for p in sides.values()]
            assert values[1] - values[0] == expected.value
        checks = (Check("one", ("a",)), Check("two", ("a", "b")))
        v = Verification(result)
        proposed = v.revise(Finding("unavailable", "unavailable", "no readable page"))
        disputed = proposed.revise(
            Finding("conflict", "conflict", "different wording", {"a": None})
        )
        assert disputed.assess(*checks)["before"] == v.assess(*checks)["before"]
        a = disputed.revise(Finding("one", "adopted", "identified", {"a": 1}))
        b = Verification(exhaustive).revise(Finding("one", "adopted", "identified", {"a": 1}))
        for purpose in [
            "before",
            "outcomes",
            "guaranteed_gain",
            "fixed_keys",
            "repeated_keys",
            "newly_decisive",
        ]:
            assert a.assess(*checks)[purpose] == b.assess(*checks)[purpose]
        with pytest.raises(ValueError, match="Conflicting"):
            a.revise(Finding("another", "adopted", "new copy", {"a": 0}))
        with pytest.raises(ValueError, match="Shared"):
            difference(reference, reference)
        with pytest.raises(ValueError, match="Outside"):
            result.conditioned({"b": True})
        with pytest.raises(ValueError, match="enumerat"):
            v.assess(*checks, model="uniform", weight=lambda d: 1)


def test_large_binary_frame_keeps_real_zero_separate_from_unknown_applicability():
    from research_methods.completion import Population
    from research_methods.identification import ratio_difference
    from research_methods.verification import Check, Verification

    rows = [
        dict(unit_id=str(i), target=v)
        for i, v in enumerate(["outside", "no", "yes", None, None, *(None for _ in range(100))])
    ]
    pop = Population.from_rows(rows, kind="categorical", levels=("outside", "no", "yes"))
    settings = dict(event=["yes"], inapplicable=["outside"], **RATIONALE)
    reference = pop.event_bounds(**settings, members=["0", "1", "3"], missing_applicability={"3"})
    comparison = pop.event_bounds(
        **settings, members=["2", *map(str, range(4, 105))], missing_applicability="known"
    )
    result = ratio_difference(**RATIONALE, reference=reference, comparison=comparison)
    assert result.bounds == (F(1, 102) - F(1, 2), 1)
    assert result.summary()["frame_counts"]["reference"]["inapplicable"] == 1
    assert result.conditioned({"3": None}).bounds == (F(1, 102), 1)
    assert result.summary()["configurations"] == "2^101 × 3^1"
    check = Verification(result).assess(Check("period", ("3",)))
    assert len(check["outcomes"]) == 3
    assert check["newly_decisive"] == 2
    assert check["outcomes"][0]["lower"] == F(1, 102)
    assert check["before"]["cases"] == "2^101 × 3^1"
    with pytest.raises(ValueError):
        pop.event_bounds(**settings, members=["2"], missing_applicability=["2"])
    with pytest.raises(ValueError):
        pop.event_bounds(**settings, members=["2", "2"], missing_applicability="unknown")
    with pytest.raises(ValueError):
        pop.event_bounds(**dict(settings, inapplicable=["yes"]), missing_applicability="unknown")
    assert pop.values["0"] == "outside" and pop.values["3"] is None
