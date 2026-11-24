"""Full-directory matching and source eligibility."""

import hashlib
import random

import pytest

from grammosaic.data.samples.alignment import GLOTTOLOG_ALIGNMENT_RULE, GlottologAlignment
from grammosaic.data.samples.domain import matching_edges
from grammosaic.data.samples.matching import (
    content_id,
    validate_matching,
    validate_population,
)
from grammosaic.data.samples.matching_types import (
    LanguageMatching,
    MatchingObject,
    MatchingPopulation,
)
from grammosaic.data.samples.preparation_types import SourceIdentity
from grammosaic.data.samples.readable_utils import object_key
from tests.fixtures.data.legacy_matching import great_circle_km, match_languages
from tests.fixtures.data.legacy_matching_population import read_matching_population
from tests.fixtures.data.legacy_store import Store, dump
from tests.fixtures.data.preparation import entity, society
from tests.fixtures.data.preparation import sources as sources


def population(languages, societies, *, nodes=None, language_source="wals"):
    alignment = GlottologAlignment(
        nodes
        or {
            "parent": {"sections": {"core": {"level": "language"}}, "ancestors": []},
            "dialect": {"sections": {"core": {"level": "dialect"}}, "ancestors": ["parent"]},
            "other": {"sections": {"core": {"level": "dialect"}}, "ancestors": ["parent"]},
        }
    )
    identities = {
        source: SourceIdentity(snapshot="fixed", version=source + "-fixed")
        for source in (language_source, "dplace", "glottolog")
    }

    def objects(source, rows):
        return tuple(
            MatchingObject(
                object_key=object_key(source, identities[source], "objects.csv", row["ID"]),
                object_id=row["ID"],
                table="objects.csv",
                name=row["ID"],
                latitude=row.get("Latitude"),
                longitude=row.get("Longitude"),
                endpoint=alignment.object(source, "objects.csv", row, row["Glottocode"])
                if row.get("Glottocode")
                else None,
            )
            for row in rows
        )

    langs, socs = objects(language_source, languages), objects("dplace", societies)
    result = MatchingPopulation(
        version="language-matching-population-v2",
        language_source=language_source,
        society_collection_id="sample",
        sources=identities,
        source_content_ids={source: "a" * 64 for source in identities},
        eligibility_rule=GLOTTOLOG_ALIGNMENT_RULE,
        languages=langs,
        societies=socs,
        correspondences=tuple(
            alignment.relationships(
                [o.endpoint for o in langs if o.endpoint],
                [o.endpoint for o in socs if o.endpoint],
            )
        ),
    )
    result.id = content_id(result)
    return result


def point(identifier, code, lat=0, lon=0):
    return entity(identifier, code, Latitude=lat, Longitude=lon)


def selected_native(pop, match):
    return next(
        (o.object_id for o in pop.languages if o.object_key == match.language_object_key), None
    )


def test_exact_qualification_beats_closer_parent_and_does_not_merge_native_objects():
    pop = population(
        [point("exact", "dialect", lon=10), point("parent", "parent")], [point("s", "dialect")]
    )
    matching = match_languages(pop)
    match = matching.societies[0]
    assert selected_native(pop, match) == "exact"
    loser = next(c for c in match.candidates if not c.selected)
    assert loser.distance_km == 0 and loser.reason == "lower_qualification"
    assert match.nearest_distance_km > 1000
    saved_candidates = {
        edge["qualification"]: (edge["decision_state"], edge["reason"])
        for edge in matching_edges(pop, matching)
        if edge["row_kind"] == "candidate"
    }
    assert saved_candidates == {
        "exact_glottocode": ("selected", "selected_unique_eligible"),
        "language_to_dialect": ("eligible", "lower_qualification"),
    }
    fallback = population([point("parent", "parent")], [point("s", "dialect")])
    assert selected_native(fallback, match_languages(fallback).societies[0]) == "parent"


@pytest.mark.parametrize("society_code", ["parent", "other"])
def test_reverse_and_sibling_candidates_never_supply_a_match(society_code):
    pop = population([point("l", "dialect")], [point("s", society_code)])
    matching = match_languages(pop)
    match = matching.societies[0]
    assert match.state == "no_eligible_candidate" and match.language_object_key is None
    assert match.candidates[0].distance_km == 0 and match.candidates[0].reason == "not_adopted"
    edge = next(edge for edge in matching_edges(pop, matching) if edge["row_kind"] == "candidate")
    assert edge["decision_state"] == "candidate" and edge["eligible"] is False


def test_same_code_distance_selection_handles_dateline_and_reuses_language_for_societies():
    pop = population(
        [point("near", "parent", lon=-179.9), point("far", "parent", lon=170)],
        [point("s1", "parent", lon=179.9), point("s2", "parent", lon=-179.8)],
    )
    matches = match_languages(pop).societies
    assert [selected_native(pop, m) for m in matches] == ["near", "near"]
    assert matches[0].nearest_distance_km == pytest.approx(22.2390160467)
    assert matches[0].distance_gap_km > 1000
    assert great_circle_km((90, 0), (90, 180)) == pytest.approx(0, abs=1e-9)
    assert great_circle_km((0, 0), (0, 180)) == pytest.approx(20015.1144420359)


@pytest.mark.parametrize("reverse", [False, True])
def test_equal_distance_randomly_selects_one_and_ignores_native_record_order(reverse):
    langs = [point("a", "parent", lon=1), point("b", "parent", lon=-1)]
    pop = population(list(reversed(langs)) if reverse else langs, [point("s", "parent")])
    match = match_languages(pop).societies[0]
    assert match.state == "matched" and match.language_object_key is not None
    assert {c.reason for c in match.candidates} == {
        "selected_random_tie",
        "not_selected_random_tie",
    }
    assert sum(c.selected for c in match.candidates) == 1
    assert (
        match.random_tie_break.candidate_language_keys[match.random_tie_break.selected_index]
        == match.language_object_key
    )
    canonical = population(langs, [point("s", "parent")])
    assert selected_native(pop, match) == selected_native(
        canonical,
        match_languages(canonical).societies[0],
    )
    assert match.distance_gap_km == pytest.approx(0)


@pytest.mark.parametrize("seed", [0, 1, 42, 2**128])
def test_seeded_tie_is_reproducible_after_json_roundtrip_without_global_rng_effects(seed):
    pop = population(
        [point("a", "parent", lon=-1), point("b", "parent", lon=1)], [point("s", "parent")]
    )
    rng_state = random.getstate()
    matching = match_languages(pop, tie_break_seed=seed)
    assert random.getstate() == rng_state
    assert matching == match_languages(pop, tie_break_seed=seed)
    assert matching.tie_break_seed == seed
    assert matching.societies[0].random_tie_break is not None
    frozen = LanguageMatching.model_validate_json(matching.model_dump_json())
    validate_matching(pop, frozen)
    assert frozen == matching


def test_tie_seed_changes_identity_and_can_select_each_candidate():
    pop = population(
        [point("a", "parent", lon=-1), point("b", "parent", lon=1)], [point("s", "parent")]
    )
    draws = [match_languages(pop, tie_break_seed=seed) for seed in range(16)]
    assert len({m.id for m in draws}) == 16
    assert {selected_native(pop, m.societies[0]) for m in draws} == {"a", "b"}


@pytest.mark.parametrize("seed", [-1, True, "0", 0.5, None])
def test_tie_seed_rejects_coercion_and_negative_values(seed):
    pop = population([point("l", "parent")], [point("s", "parent")])
    with pytest.raises(ValueError, match="nonnegative integer"):
        match_languages(pop, tie_break_seed=seed)


def test_society_lottery_is_independent_of_other_societies_and_limited_to_nearest_top_layer():
    langs = [
        point("a", "dialect", lon=-1),
        point("b", "dialect", lon=1),
        point("far", "dialect", lon=10),
        point("parent", "parent"),
    ]
    first = population(langs, [point("s", "dialect")])
    extended = population(langs, [point("extra", "dialect"), point("s", "dialect")])
    match = match_languages(first, tie_break_seed=73).societies[0]
    other = match_languages(extended, tie_break_seed=73).societies[1]
    assert match.random_tie_break == other.random_tie_break
    assert match.language_object_key == other.language_object_key
    assert len(match.random_tie_break.candidate_language_keys) == 2
    reasons = {
        next(
            o.object_id for o in first.languages if o.object_key == c.language_object_key
        ): c.reason
        for c in match.candidates
    }
    assert reasons["far"] == "farther" and reasons["parent"] == "lower_qualification"


def test_old_unresolved_tie_format_cannot_be_silently_relabelled():
    pop = population([point("l", "parent")], [point("s", "parent")])
    legacy = match_languages(pop).model_dump(mode="json")
    legacy["version"] = "society-language-matching-v1"
    legacy["rule"] = "qualification-first-nearest-language-v1"
    with pytest.raises(ValueError):
        LanguageMatching.model_validate(legacy)


@pytest.mark.parametrize(
    "latitude,state",
    [
        (None, "missing"),
        (True, "invalid"),
        (91, "invalid"),
        ("NaN", "invalid"),
        ("garbage", "invalid"),
    ],
)
def test_incomplete_top_layer_does_not_pick_known_candidate_or_fall_back(latitude, state):
    pop = population(
        [
            point("missing", "dialect", lat=latitude),
            point("known", "dialect", lon=1),
            point("parent", "parent"),
        ],
        [point("s", "dialect")],
    )
    match = match_languages(pop).societies[0]
    assert match.state == "coordinate_unresolved" and match.language_object_key is None
    assert match.nearest_distance_km is None and match.distance_gap_km is None
    assert (
        next(
            c for c in match.candidates if c.language_object_key == pop.languages[0].object_key
        ).point_state
        == state
    )
    assert (
        next(c for c in match.candidates if c.qualification == "language_to_dialect").reason
        == "lower_qualification"
    )


def test_single_eligible_identity_does_not_need_distance_but_missing_society_code_is_retained():
    pop = population(
        [point("l", "parent", lat=None)], [point("s", "parent", lat=None), point("uncoded", None)]
    )
    matches = match_languages(pop).societies
    assert selected_native(pop, matches[0]) == "l"
    assert matches[0].nearest_distance_km is None
    assert matches[0].candidates[0].reason == "selected_unique_eligible"
    assert matches[1].state == "missing_society_code" and matches[1].candidates == ()


@pytest.mark.parametrize(
    "change", ["duplicate_link", "unknown_endpoint", "duplicate_object", "wrong_key"]
)
def test_population_candidate_closure_and_native_identities_cannot_be_forged(change):
    pop = population([point("l", "parent")], [point("s", "parent")])
    if change == "duplicate_link":
        pop.correspondences += pop.correspondences
    elif change == "unknown_endpoint":
        pop.correspondences[0].language.object_id = "unknown"
    elif change == "duplicate_object":
        pop.languages += pop.languages
    else:
        pop.languages[0].object_key = "invented"
    pop.id = content_id(pop)
    with pytest.raises(ValueError):
        validate_population(pop)


def test_unscoped_population_cannot_be_matched():
    pop = population(
        [point("cent2060", "parent")], [point("s", "parent")], language_source="grambank"
    )
    with pytest.raises(ValueError, match="quarantined grambank range records: cent2060"):
        match_languages(pop)


def test_loader_reads_entire_catalog_and_selected_collection_without_changing_source_bytes(sources):
    root, write = sources
    write("wals", ["Y"], [], [point("without-y", "parent"), point("other", None)])
    write(
        "dplace",
        ["X"],
        [],
        [society("s", "parent"), society("other", "parent", collection="other")],
    )
    path = root / "databases/prepared/glottolog/records.sqlite"
    store = Store(path)
    store.table(
        "languoids",
        [{"ID": "parent", "ancestors": [], "sections": {"core": {"level": "language"}}}],
        {},
    )
    store.db.execute(
        "INSERT INTO metadata VALUES ('preparation',?)",
        (
            dump(
                {
                    "database": "glottolog",
                    "source": "fixed",
                    "provenance": {"commit": "glottolog-fixed"},
                }
            ),
        ),
    )
    store.db.commit()
    store.db.close()
    files = list((root / "databases/prepared").glob("*/records.sqlite"))
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    pop = read_matching_population(
        root / "databases/prepared", language_source="wals", society_collection_id="sample"
    )
    assert [o.object_id for o in pop.languages] == ["without-y", "other"]
    assert [o.object_id for o in pop.societies] == ["s"]
    assert selected_native(pop, match_languages(pop).societies[0]) == "without-y"
    assert all(before[p] == hashlib.sha256(p.read_bytes()).hexdigest() for p in files)
    assert pop.source_content_ids == {p.parent.name: digest for p, digest in before.items()}
    for collection in ("unknown", "dplace-dataset-binford"):
        with pytest.raises(ValueError):
            read_matching_population(
                root / "databases/prepared",
                language_source="wals",
                society_collection_id=collection,
            )

    from tests.fixtures.data import legacy_matching_population as sample_population

    real_hash = sample_population._sha256
    calls = 0

    def changing_hash(path):
        nonlocal calls
        calls += 1
        return real_hash(path) if calls <= 3 else "b" * 64

    # A concurrent source change is rejected rather than freezing a mixed catalog.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sample_population, "_sha256", changing_hash)
        with pytest.raises(ValueError, match="changed while freezing"):
            read_matching_population(
                root / "databases/prepared", language_source="wals", society_collection_id="sample"
            )


@pytest.mark.parametrize(
    "change", ["population", "society", "candidate", "selected", "qualification", "tie"]
)
def test_retained_matching_rejects_broken_structural_references(change):
    pop = population(
        [point("a", "parent", lon=-1), point("b", "parent", lon=1)], [point("s", "parent")]
    )
    matching = match_languages(pop)
    row = matching.societies[0]
    if change == "population":
        matching.population_id = "different"
    elif change == "society":
        row.society_object_key = "missing"
    elif change == "candidate":
        row.candidates[0].correspondence_id = "missing"
    elif change == "selected":
        row.language_object_key = "missing"
    elif change == "qualification":
        row.candidates[0].qualification = None
    else:
        row.random_tie_break.selected_index = 99
    matching.id = content_id(matching)
    with pytest.raises(ValueError):
        validate_matching(pop, matching)


def test_retained_matching_does_not_reselect_or_recompute_distances():
    pop = population(
        [point("a", "parent", lon=-1), point("b", "parent", lon=1)], [point("s", "parent")]
    )
    matching = match_languages(pop)
    matching.societies[0].nearest_distance_km = 123.0
    matching.id = content_id(matching)
    validate_matching(pop, matching)
