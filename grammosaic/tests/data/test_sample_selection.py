"""Sample inspection uses synthetic original records, without descriptive work."""

import json

import pytest

from grammosaic.data.exploration import explore_data
from grammosaic.data.exploration.descriptive import describe
from grammosaic.data.exploration.sample_comparison import compare_samples
from grammosaic.data.exploration.sampling import select_population_sample, select_sample
from grammosaic.errors import InvalidInputError
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.data.exploration import with_pairs


def population(exploration, variables):
    result = explore_data(*exploration, {"variables": variables}, full_population=True)
    return result, result.variables


def test_sample_retains_candidates_duplicates_and_json_identity(exploration, monkeypatch):
    result, cards = population(exploration, ["grambank:Y1"])
    before = [o.model_dump() for o in result.observations]
    sample = select_sample(cards, result.observations, result.query.variables, exploration[0])
    assert json.loads(json.dumps(sample)) == sample
    assert sample["counts"]["candidate_units"] == 5
    assert sample["counts"]["common_units"] == 1
    duplicate = next(
        c
        for c in sample["candidates"]
        if c["reasons"].get("grambank:Y1") == "multiple_observations"
    )
    assert duplicate["common_usable"] is None
    assert duplicate["availability"]["grambank:Y1"]["usable"] is False
    assert len(duplicate["variable_members"]["grambank:Y1"][0]["observation_ids"]) == 2
    assert [o.model_dump() for o in result.observations] == before
    monkeypatch.setattr(
        "grammosaic.data.exploration.descriptive.describe",
        lambda *_: pytest.fail("Membership must not calculate descriptions"),
    )
    assert (
        select_population_sample(
            exploration[0], result, result.observations, result.query.variables
        )["common_member_keys"]
        == sample["common_member_keys"]
    )


def test_cross_source_ambiguity_is_visible_and_sources_are_not_repaired(exploration):
    result, cards = population(exploration, ["grambank:Y1", "wals:Y3"])
    sample = select_sample(cards, result.observations, result.query.variables, exploration[0])
    ambiguous = next(c for c in sample["candidates"] if c["language_key"] == "lang0001")
    assert ambiguous["reasons"]["grambank:Y1"] == "ambiguous_language_identity"
    assert len(ambiguous["variable_members"]["grambank:Y1"]) == 2
    assert sample["members"] == []
    assert any(c["language_key"].startswith("unmapped:") for c in sample["candidates"])


def test_outside_assignment_is_traceable_but_not_a_language_in_the_denominator(exploration):
    from grammosaic.data.exploration.formation import build_sample_formation
    from grammosaic.data.exploration.missing_diagnosis import diagnose_missing_pattern
    from grammosaic.data.exploration.reader import read_observations

    variables = ["grambank:Y1", "dplace:X1"]
    query = dict(variables=variables, glottocodes=["lang0001"])
    pop = read_observations(*exploration, query)
    sample = select_population_sample(exploration[0], pop, pop.observations, variables)
    summary, ledger = build_sample_formation(pop, sample)
    stage = next(s for s in summary["stages"] if s["stage"] == "candidate_pairs")
    assert (stage["language_count"], stage["society_count"]) == (2, 3)
    assignment = next(
        row for row in ledger["candidate_pairs"]
        if {"column_id": None, "reason": "fixed_language_outside_scope"} in row["exclusions"]
    )
    assert assignment["language_key"]
    assert assignment["language_key"] not in {row.object_key for row in pop.observations}
    assert not assignment["actual_correspondence"]
    assert not assignment["materials"]["grambank:Y1"]["object_keys"]

    result = explore_data(*exploration, query, full_population=True)
    family = next(d for d in result.descriptive.grouped_coverage if d.dimension == "family")
    assert sum(r.candidate_count for r in family.rows) == stage["language_count"]
    site = next(
        s for s in result.descriptive.sample_sites if s.society_key == assignment["society_key"]
    )
    counts = diagnose_missing_pattern(result, site.reasons, sites=[site])["counts"]
    assert counts["language"]["candidates"] == stage["language_count"]
    assert (counts["language"]["selected"], counts["society"]["selected"]) == (0, 1)


def test_fixed_pairs_language_weights_and_existing_description_agree(exploration, monkeypatch):
    result, cards = population(exploration, ["grambank:Y1", "dplace:X1"])
    language = next(o.object_key for o in result.observations if o.object_id == "l1")
    societies = {o.object_key for o in result.observations if o.object_id in {"s1", "s2"}}
    fixed = exploration[0]
    with_pairs(monkeypatch, fixed, language, societies)
    observations = [
        o.model_copy(update={"unit_usable": True, "status": "usable", "value": 30.0})
        if o.variable_id == "dplace:X1" and o.object_id == "s2"
        else o
        for o in result.observations
    ]
    sample = select_sample(cards, observations, result.query.variables, fixed)
    summary = describe(cards, observations, result.query, fixed)
    coverage = summary.pair_coverage
    assert coverage.pairs == 3
    assert coverage.paired_languages == 2
    assert (coverage.unpaired_languages, coverage.unpaired_societies) == (3, 0)
    assert (
        coverage.pairs + coverage.unpaired_languages + coverage.unpaired_societies
        == summary.candidate_units
    )
    # An unavailable observation is still a correspondence.
    incomplete = describe(cards, result.observations, result.query, fixed)
    assert incomplete.pair_coverage == coverage
    assert incomplete.common_units < summary.common_units
    outside = describe(
        cards, [o for o in observations if o.object_key != language], result.query, fixed
    ).pair_coverage
    assert (outside.pairs, outside.unpaired_societies, outside.unpaired_languages) == (1, 2, 3)
    assert sample["basis"] == "language_equal_paired"
    assert sample["counts"]["total_weight"] == 1
    assert [p["weight"] for p in sample["members"]] == [0.5, 0.5]
    assert [p.model_dump() for p in summary.pair.points] == sample["members"]
    assert summary.common_member_keys == sample["common_member_keys"]
    assert summary.matching.model_dump(mode="json") == sample["matching"]
    assert summary.candidate_units == sample["counts"]["candidate_units"]
    assert [site.reasons for site in summary.sample_sites] == [
        site["reasons"] for site in sample["sample_sites"]
    ]
    assert any(site.reasons.get("__link__") == "no_fixed_pair" for site in summary.sample_sites)
    assert any(c["reasons"].get("__link__") == "no_fixed_pair" for c in sample["candidates"])
    assert summary.pair.groups[0].distribution.numeric.median == 12.5

    second_society = next(o.object_key for o in observations if o.object_id == "s2")
    reduced = [o for o in observations if o.object_key != second_society]
    smaller = select_sample(cards, reduced, result.query.variables, fixed)
    comparison = compare_samples(sample, smaller)
    assert comparison.counts.model_dump() == dict(
        left=2, right=1, shared=1, left_only=1, right_only=0, shared_weight_changes=1
    )
    assert comparison.shared[0].left_weight == 0.5
    assert comparison.shared[0].right_weight == 1
    assert comparison.shared[0].weight_difference == 0.5
    assert comparison.left_only[0].identity.society_key == second_society
    assert comparison.left_only[0].right_reasons == {"__sample__": "outside_candidate_population"}

    # A saved support uses the complete ledger, including nonmembers.
    sealed = json.loads(json.dumps(smaller))
    assert compare_samples(sample, sealed) == comparison
    assert compare_samples(sealed, sample).counts.right_only == 1


def test_society_sample_stays_on_original_society_keys(exploration):
    result, cards = population(exploration, ["dplace:X1", "dplace:X2"])
    sample = select_sample(cards, result.observations, result.query.variables, exploration[0])
    assert sample["basis"] == "society_equal"
    assert sample["counts"]["common_units"] == 0
    assert all(c["language_key"] is None for c in sample["candidates"])
    assert sample["candidate_unit"] == "original_society"
    for variables in ([], ["unknown"], ["dplace:X1", "dplace:X1"]):
        with pytest.raises(InvalidInputError):
            select_sample(cards, result.observations, variables, exploration[0])


def test_environmental_measurements_keep_society_identity_and_explicit_collection(
    exploration, monkeypatch
):
    assets, catalog = exploration
    variables = ["dplace:E1", "dplace:E2"]
    society = explore_data(assets, catalog, {"variables": variables}, full_population=True)
    assert society.descriptive.common_units == 2
    assert {o.object_id for o in society.observations} == {"s1", "s2", "s3", "s4"}
    scoped = explore_data(
        assets,
        catalog,
        {"variables": variables, "society_collection_id": "sample"},
        full_population=True,
    )
    assert scoped.descriptive.common_units == 1
    assert {o.object_id for o in scoped.observations} == {"s1", "s2", "s3"}
    assert {o.object_id for o in scoped.observations if o.status == "no_observation"} == {
        "s2",
        "s3",
    }
    assert [
        catalog.card(v.variable_id)["dataset"]["contribution_id"] for v in scoped.variables
    ] == ["jenkins", "kreft"]
    mixed = ["grambank:Y1", *variables]
    with pytest.raises(InvalidInputError, match="unambiguous society collection") as ambiguity:
        explore_data(assets, catalog, {"variables": mixed}, full_population=True)
    assert {option["id"] for option in ambiguity.value.collections} == {"sample", "other"}
    language, _ = population(exploration, ["grambank:Y1"])
    language_key = next(o.object_key for o in language.observations if o.object_id == "l1")
    calls = with_pairs(monkeypatch, assets, language_key, {scoped.observations[0].object_key})
    result = explore_data(
        assets,
        catalog,
        {"variables": mixed, "society_collection_id": "sample"},
        full_population=True,
    )
    assert result.query.society_collection_id == "sample"
    assert result.descriptive.common_units == 1
    assert calls == [("grambank", "sample")]
    assert {p.society_key for p in result.descriptive.sample_sites if p.common_usable} == {
        o.object_key for o in scoped.observations if o.unit_usable
    }
    assert any(
        site.reasons.get("__link__") == "no_fixed_pair" for site in result.descriptive.sample_sites
    )
    with pytest.raises(InvalidInputError, match="conflicts with variable coverage"):
        explore_data(assets, catalog, {"variables": variables, "society_collection_id": "jenkins"})


def test_unique_environmental_collection_is_inferred_from_original_societies(exploration):
    result, cards = population(exploration, ["grambank:Y1", "dplace:X1", "dplace:X2"])
    society_cards = [
        c.model_copy(update={"collection_id": None}) if c.unit == "original_society_record" else c
        for c in cards
    ]
    inferred = select_sample(
        society_cards, result.observations, result.query.variables, exploration[0]
    )
    original = select_sample(cards, result.observations, result.query.variables, exploration[0])
    assert inferred == original
