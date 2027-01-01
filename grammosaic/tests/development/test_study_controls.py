"""从实际交给研究端的 CSV 独立复算每个分母、分子和比例差。"""

import csv
from collections import Counter
from fractions import Fraction

import pytest

from scripts.experiments.co_researcher.controls import controls, regional_controls
from scripts.experiments.co_researcher.reference import family_comparison, memberships, tables


def test_observations_share_roster_and_replay_exactly():
    cases = controls()
    assert cases == controls()
    assert set(cases) == {"composition", "within", "null"}
    rosters = []
    for data, _ in cases.values():
        reader = csv.DictReader(data.splitlines())
        assert reader.fieldnames == ["language_id", "family", "x", "y"]
        roster = {}
        for row in reader:
            assert None not in row
            assert row["x"] in {"0", "1"} and row["y"] in {"0", "1"}
            language = row["language_id"]
            assert language not in roster
            roster[language] = row["family"], row["x"]
        assert set(roster) == {f"L{i:03d}" for i in range(1, 129)}
        rosters.append(roster)
    assert rosters[0] == rosters[1] == rosters[2]


@pytest.mark.parametrize(
    "name,pooled,within", [("composition", 25, 0), ("within", 25, 25), ("null", 0, 0)]
)
def test_pooled_and_family_contrasts(name, pooled, within):
    data, truth = controls()[name]
    rows = list(csv.DictReader(data.splitlines()))
    assert set(truth["families"]) == {r["family"] for r in rows} == {"F1", "F2", "F3", "F4"}
    assert truth["overall"]["y1"] == ([32, 32] if name == "null" else [24, 40])
    for family, expected in [(None, truth["overall"]), *truth["families"].items()]:
        subset = [r for r in rows if family is None or r["family"] == family]
        groups = [[int(r["y"]) for r in subset if r["x"] == x] for x in ("0", "1")]
        assert [len(g) for g in groups] == expected["n"]
        assert [sum(g) for g in groups] == expected["y1"]
        left, right = (Fraction(sum(g), len(g)) for g in groups)
        assert (
            100 * (right - left)
            == expected["difference_pp"]
            == (pooled if family is None else within)
        )


def test_identical_pooled_and_equal_region_results_have_different_explanations():
    tables = regional_controls()
    for case, sizes, gaps in (
        ("different_shares", [(20, 80), (80, 20)], [0, 0]),
        ("opposing_differences", [(80, 80), (20, 20)], [50, -50]),
    ):
        rows = list(csv.DictReader(tables[case].splitlines()))
        assert len(rows) == len({r["language_id"] for r in rows}) == 200
        overall = Counter((r["case_marking"], r["verb_agreement"]) for r in rows)
        assert overall == {("0", "0"): 80, ("0", "1"): 20, ("1", "0"): 50, ("1", "1"): 50}
        rates = []
        for area, expected, gap in zip(("A", "B"), sizes, gaps, strict=True):
            groups = [
                [int(r["verb_agreement"]) for r in rows
                 if r["region"] == area and r["case_marking"] == marked]
                for marked in ("0", "1")
            ]
            assert tuple(map(len, groups)) == expected
            left, right = (Fraction(sum(group), len(group)) for group in groups)
            assert 100 * (right - left) == gap
            rates.append((left, right))
        assert [sum(column) / 2 for column in zip(*rates, strict=True)] == [Fraction(35, 100)] * 2


@pytest.fixture(scope="module")
def wals_values(public_data_root):
    return tables(public_data_root)


def test_equal_cells_do_not_imply_identical_members(wals_values):
    direct, joined = memberships(wals_values)
    assert Counter(direct.values()) == Counter(joined.values()) == {1: 216, 2: 332, 3: 114, 4: 456}
    assert sum(v == 5 for v in wals_values["97A"].values()) == 198
    common = direct.keys() & joined.keys()
    assert len(common) == 1115 and all(direct[k] == joined[k] for k in common)
    left, right = direct.keys() - common, joined.keys() - common
    assert {k: direct[k] for k in left} == {"gbk": 3, "bia": 4, "fni": 4}
    assert {k: joined[k] for k in right} == {"gbs": 3, "brq": 4, "nng": 4}
    assert left.isdisjoint(wals_values["83A"]) and left.isdisjoint(wals_values["87A"])
    assert right.isdisjoint(wals_values["97A"])


def test_restricting_composition_and_weighting_are_distinct(public_data_root, wals_values):
    result = family_comparison(public_data_root, wals_values)
    assert result["all"] == [(276, 337), (92, 216)]
    assert result["shared"] == [(115, 144), (77, 176)]
    assert result["families"] == 119
    diffs = list(result["within"].values())
    assert len(diffs) == 17 and diffs.count(0) == 6
    assert sum(d > 0 for d in diffs) == 8 and sum(d < 0 for d in diffs) == 3
    assert [round(100 * float(d), 2) for d in result["standardized"]] == [26.27, 34.42]
    assert round(100 * float(result["midpoint"]), 2) == 30.34
    sov, svo = result["standardized"]
    assert result["combined"] == (144 * sov + 176 * svo) / 320
    assert round(100 * float(result["combined"]), 2) == 30.75
    assert round(100 * float(result["equal"]), 2) == 20.74
    assert round(100 * float(result["overlap"]), 2) == 17.46
