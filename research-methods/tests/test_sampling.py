from collections import Counter
from statistics import mean

import pytest

from research_methods.sampling import frame_records, stratified_draws


def frame():
    return [
        dict(language=k, family=f, location=g, event=v)
        for k, f, g, v in [
            ("a", "A", "w", 0),
            ("b", "A", "e", 1),
            ("c", "B", "w", 1),
            ("c", "B", "w", 1),
            ("d", "B", "w", 0),
            ("e", "C", "e", 1),
        ]
    ]


def sample(data=None, **options):
    data = data if data is not None else frame()
    args = dict(
        unit="language",
        strata=["family", "location"],
        quota=1,
        repeats=5,
        seed=17,
        estimate=lambda ids: mean(data[i]["event"] for i in ids),
    )
    return stratified_draws(data, **(args | options))


def test_units_carry_all_contributions_seed_is_independent_of_file_order():
    original = frame()
    result = sample(original)
    other = sample(original[::-1])
    assert result.summary["units"] == 5 and result.summary["strata"] == 4
    assert result.summary["mandatory_in_proposal"] == 3
    assert result.summary["accepted"] == 5
    assert result.draws == sample().draws
    for a, b in zip(result.draws, other.draws, strict=True):
        assert {0, 1, 5} < set(a.rows)
        assert a.rows.count(2) == a.rows.count(3) == int(4 not in a.rows)
        assert a.estimate == b.estimate
        assert set(a.rows) == {5 - i for i in b.rows}


def test_frame_locations_follow_order_not_index_and_keep_nullable_columns():
    pd = pytest.importorskip("pandas")
    data = pd.DataFrame(frame())
    data["ref"] = pd.array([2**60 + 1, None, 0, 1, 2, 3], dtype="Int64")
    data.index = [16, 3, 3, 99, 7, 5]
    rows = frame_records(data)
    assert [r["ref"] for r in rows] == [2**60 + 1, None, 0, 1, 2, 3]
    assert [r["language"] for r in rows] == [r["language"] for r in frame()]
    result = sample(data, estimate=lambda ids: mean(rows[i]["event"] for i in ids))
    assert result.draws == sample().draws
    with pytest.raises(ValueError, match="distinct"):
        frame_records(data.rename(columns={"ref": "language"}))
    data.loc[16, "family"] = pd.NA
    with pytest.raises(ValueError, match="unit and stratum"):
        sample(data)
    assert [u["inclusion"] for u in result.units] == [1.0, 1.0, 0.5, 0.5, 1.0]


def test_empty_cell_infeasibility_zero_probability_and_insufficient_cells():
    quotas = {("A",): 2, ("B",): 0, ("C",): 1}
    common = dict(strata=["family"])
    absent = sample(quota={**quotas, ("D",): 1}, **common)
    assert absent.summary["infeasible"] == absent.summary["without_sample"] == 5
    assert all(
        d.state == "infeasible" and not d.rows and "empty_stratum" in d.reason for d in absent.draws
    )
    assert all(u["proposal_inclusion"] is None for u in absent.units)
    assert sample(quota=2, **common).summary["infeasible"] == 5
    excluded = sample(quota=quotas, **common)
    assert excluded.summary["zero_chance_in_proposal"] == 2
    assert excluded.summary["never_in_accepted"] == 2
    assert {u["unit"] for u in excluded.units if u["inclusion"] == 0} == {"c", "d"}
    census = sample(quota=2, shortfall="census", **common)
    assert census.summary["mandatory_in_proposal"] == 5
    assert all(len(d.rows) == 6 for d in census.draws)
    augmented = sample(quota=2, shortfall="supplement", **common)
    assert all(d.rows.count(5) == 2 for d in augmented.draws)
    single = next(u for u in augmented.units if u["unit"] == "e")
    assert single["selections"] == 10 and single["accepted"] == 5
    assert single["proposal_expected_count"] == 2 and single["inclusion"] == 1


def test_finite_replacement_inclusion_matches_known_law_and_paired_rows():
    result = sample(replacement=True, quota=3, repeats=4000)
    by_id = {r["unit"]: r for r in result.units}
    assert result.summary["mandatory_in_proposal"] == 3
    assert by_id["c"]["inclusion"] == 1 - 1 / 8
    assert by_id["c"]["proposal_expected_count"] == 1.5
    assert abs(by_id["c"]["accepted"] / 4000 - 7 / 8) < 0.02
    for d in result.draws:
        cnt = Counter(d.rows)
        assert cnt[2] == cnt[3] and cnt[4] + cnt[2] == 3


def test_rejection_is_not_a_failed_estimate_and_does_not_fabricate_inclusion_chances():
    rules = dict(
        repeats=100,
        max_attempts=3,
        constraint="retain c",
        reject=lambda rows: None if 2 in rows else "missing c",
    )
    result = sample(estimate=lambda rows: "separation", **rules)
    c = next(u for u in result.units if u["unit"] == "c")
    assert c["inclusion"] is None and c["proposal_inclusion"] == 0.5
    assert c["accepted"] == c["proposed"] == result.summary["not_estimable"]
    assert 0 < c["accepted"] < 100
    assert result.summary["estimated"] == 0
    assert result.summary["attempts"] == c["accepted"] + result.summary["rejected"]
    for d in result.draws:
        if d.state == "rejected":
            assert 4 in d.rows and d.reason == "missing c"
        else:
            assert d.state == "not_estimable" and d.reason == "separation" and 2 in d.rows
    same = sample(**rules)
    assert [d.rows for d in same.draws] == [d.rows for d in result.draws]


def test_no_unannounced_drop_of_units_or_strata():
    data = frame()
    data[2]["family"] = "X"
    with pytest.raises(ValueError, match="multiple strata"):
        sample(data)
    data[2]["family"] = None
    with pytest.raises(ValueError, match="unknown strata"):
        sample(data)
    with pytest.raises(ValueError, match="every stratum"):
        sample(quota={("A", "w"): 1})
    with pytest.raises(ValueError, match="integer allocations"):
        sample(quota=1.5)
    with pytest.raises(ValueError, match="named rejection"):
        sample(max_attempts=2)
    assert sample(strata=[], quota=1).summary["strata"] == 1
    assert sample([]).summary["infeasible"] == 5


def test_paired_estimators_get_same_proposals_and_failures_never_trigger_resampling():
    from research_methods.sampling import paired_draws

    rows = [dict(id=str(i), s=str(i // 3)) for i in range(9)]
    calls = []

    def first(indices):
        calls.append(indices)
        return sum(indices) if 1 in indices else "no reference"

    def second(indices):
        return sum(indices) + 2 if 8 not in indices else "no target"

    compare = paired_draws(
        rows,
        estimators={"first": first, "second": second},
        baseline="first",
        target="same contrast",
        unit="id",
        strata=("s",),
        quota=1,
        repeats=120,
        seed=167,
        reject=lambda ix: "excluded" if ix[0] == 0 else None,
        constraint="predefined",
        max_attempts=2,
    )
    left, right = compare["series"].values()
    assert left.units == right.units and left.design == right.design
    assert [d.rows for d in left.draws] == [d.rows for d in right.draws]
    assert len(calls) == left.summary["accepted"] == right.summary["accepted"]
    assert left.summary["rejected"] > 0 and left.summary["not_estimable"] > 0
    paired = compare["comparisons"]["second"]
    assert paired["mean_delta"] == pytest.approx(2) and 0 < paired["estimated_together"] < len(
        calls
    )
    assert all(
        p["baseline_reason"] or p["alternative_reason"]
        for p in paired["paired"]
        if p["delta"] is None
    )
