"""A portable selection must identify the original records and the actual link."""

from grammosaic.data.exploration.list_membership import (
    match_list,
    original_member,
    restrict_to_list,
)
from grammosaic.data.exploration.reader import read_observations
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.data.exploration import with_pairs


def test_pair_endpoints_must_still_agree_and_an_unqualified_language_cannot_pick_one_pair():
    def pair(language, society):
        return {"object_keys": [language, society], "society_key": society}

    first, second = "wals:a", "wals:b"
    s1, s2, s3 = "dplace:one", "dplace:two", "dplace:three"
    sites = [pair(first, s1), pair(first, s2), pair(second, s3)]
    members = [
        original_member("exact", [first, s2], s2),
        original_member("several links", [first], None),
        original_member("reassigned", [first, s3], s3),
        original_member("absent", ["wals:c", s1], s1),
        original_member("other library", ["grambank:a", s1], s1),
    ]
    positions, unmatched = match_list(
        members, sites, has_languages=True, has_societies=True, sources={"wals"}
    )
    assert positions == {1}
    assert [(m.label, m.reason) for m in unmatched] == [
        ("several links", "ambiguous"),
        ("reassigned", "changed_pair"),
        ("absent", "outside_scope"),
        ("other library", "different_source"),
    ]


def test_shared_code_does_not_license_an_additional_original_from_the_same_library():
    selected = original_member("Mising", ["wals:mis"], None)
    positions, unmatched = match_list(
        [selected],
        [{"object_keys": ["wals:mis", "wals:hill"], "society_key": None}],
        has_languages=True,
        has_societies=False,
        sources={"wals"},
    )
    assert not positions
    assert [(m.identity, m.reason) for m in unmatched] == [(selected.identity, "ambiguous")]


def test_ambiguous_new_library_cannot_expand_a_fixed_entry():
    selected = original_member("Other source", ["grambank:one"], None)
    positions, unmatched = match_list(
        [selected],
        [{"object_keys": ["grambank:one", "wals:mis", "wals:hill"], "society_key": None}],
        has_languages=True,
        has_societies=False,
        sources={"grambank", "wals"},
    )
    assert not positions
    assert [(m.identity, m.reason) for m in unmatched] == [(selected.identity, "ambiguous")]


def test_fixed_pair_reallocates_language_weight_without_restoring_the_sibling(
    exploration, monkeypatch
):
    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1", "dplace:X1"]})
    keys = {row.object_id: row.object_key for row in population.observations}
    language = keys["l1"]
    with_pairs(monkeypatch, assets, language, {keys["s1"], keys["s2"]})
    population = population.model_copy(
        update={
            "observations": [
                row.model_copy(update=dict(unit_usable=True, status="usable", value=30.0))
                if row.object_key == keys["s2"]
                else row
                for row in population.observations
            ]
        }
    )
    links = [original_member(s, [language, keys[s]], keys[s]) for s in ("s1", "s2")]
    both = restrict_to_list(assets, population, "both", "原配对", links)
    assert [m["weight"] for m in both.restricted_sample["members"]] == [0.5, 0.5]
    one = restrict_to_list(assets, population, "one", "一条配对", links[:1])
    assert {row.object_key for row in one.observations} == {language, keys["s1"]}
    assert [m["weight"] for m in one.restricted_sample["members"]] == [1]
    assert [s["society_key"] for s in one.restricted_sample["sample_sites"]] == [keys["s1"]]


def test_fixed_list_preserves_original_cells_and_counts_only_observed_rows(exploration):
    from grammosaic.data.exploration.formation import build_sample_formation
    from grammosaic.data.exploration.sampling import coverage_stages

    assets, catalog = exploration
    population = read_observations(assets, catalog, {"variables": ["grambank:Y1"]})
    # The first observation has a physical row but no published ID. l2 is a
    # recorded null, l3 has no observation, and l4 has two source records.
    rows = population.observations
    next(row for row in rows if row.object_id == "l1").observation_id = None
    keys = {row.object_key for row in rows if row.object_id != "l5"}
    members = [original_member(k, [k], None) for k in sorted(keys)]
    selected = restrict_to_list(assets, population, "fixed", "一组语言", members)
    column, = selected.variables
    coverage = column.coverage
    assert coverage.units == 4
    assert coverage.observed_units == coverage_stages(selected)["columns"][0][
        "source_observed_objects"
    ] == 3
    assert coverage.observation_records == 4
    assert coverage.multiple_observation_units == 1
    assert coverage.unobserved_units == 1
    counts = {r["code"]: r for r in column.source_code_counts}
    original = {r["code"]: r for r in population.variables[0].source_code_counts}
    assert counts == {code: original[code] for code in ("Y1-0", "Y1-1", None)}
    assert sum(r["count"] for r in counts.values()) == coverage.observation_records
    assert counts["Y1-0"]["source_cell_counts"] == [{"value": "0", "observations": 2}]
    summary, _ = build_sample_formation(selected, selected.restricted_sample)
    assert [r["count"] for r in summary["stages"]] == [4, 4, 1]
