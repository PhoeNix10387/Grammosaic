from itertools import combinations, product

import pytest

from research_methods.contrast_support import concentration, observed_sides, work_overlap


def test_disjoint_support_agrees_with_exhaustive_allocations():
    arms = ("a", "b")
    domain = (1, 2, 3, 4)
    subsets = [s for k in range(5) for s in combinations(domain, k)]
    for left, right, m in product(subsets, subsets, (1, 2)):
        values = left + right
        result = observed_sides(
            ["a"] * len(left) + ["b"] * len(right), values, contrast=arms, minimum=m
        )
        feasible = [
            (a, b)
            for a, b in product(combinations(left, m), combinations(right, m))
            if set(a).isdisjoint(b)
        ]
        assert result["supported"] == bool(feasible)
        assert set(result["positions"]) == {
            i for i, x in enumerate(values) if any(x in p[int(i >= len(left))] for p in feasible)
        }


def test_observation_overlap_and_work_coverage_are_different_questions():
    sides = observed_sides([0, 1, 1, 1], ["A", "A", "A", None], contrast=(0, 1))
    assert not sides["supported"] and sides["shared"] == 1
    assert sides["observed_rows"] == [1, 2]
    result = work_overlap([["w1"], ["w1", "w2"], ["w2"], []], ["A", "A", "B", "C"])
    assert result["observations"] == 3 and result["unknown_at_least_once"] == 1
    assert result["shared_works"] == 1
    assert result["details"] == [
        {"work": "w2", "observations": 2, "rows": [1, 2]},
        {"work": "w1", "observations": 1, "rows": [0, 1]},
    ]
    p = concentration(["a", "a", "b", None], weights=[0.1, 0.2, 0.4, 0.3])
    assert p["unknown_share"] == pytest.approx(0.3)
    assert p["largest_share"] == pytest.approx(0.4) and p["largest"] == "b"
    assert concentration([], weights=[])["largest_share"] is None
