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
    ratio_bounds,
    threshold_options,
    unresolved,
)

RATIONALE = dict(
    target="Eligible languages with feature",
    assumptions="Fixed observed frame. Unresolved languages may have either value.",
)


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
