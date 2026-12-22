"""Check saved original associations; tests never rebuild foundation assets."""

import json
import math
from collections import Counter, defaultdict

import pytest

from grammosaic.data.sources.connections import FoundationConnections


@pytest.fixture(scope="module")
def foundation(public_data_root):
    pytest.importorskip("research_data.linking.language_society")
    if not (public_data_root / "associations/language-society/prepared/data.sqlite").exists():
        pytest.skip("saved foundation associations unavailable")
    return FoundationConnections(public_data_root)


def test_all_profiles_and_fixed_decisions(foundation):
    from research_data.linking.language_society import open_language_society
    from research_data.tools import json_safe

    profiles = foundation.profiles()
    assert len(profiles) == 14
    assert {r["collection_id"] for r in profiles} >= {
        "dplace-dataset-binford",
        "dplace-dataset-ccmc",
    }
    with open_language_society(root=foundation.root) as reader:
        for profile in profiles:
            result = foundation.matching(profile["language_source"], profile["collection_id"])
            assert result["matches"] == json_safe(reader.matches(profile["profile_id"]))
            assert result["candidates"] == json_safe(reader.candidates(profile["profile_id"]))
            assert len(result["languages"]) == profile["original_language_count"]
            assert len(result["societies"]) == profile["society_count"]
            assert len(result["unmatched_languages"]) == (
                profile["original_language_count"] - profile["matched_language_count"]
            )
            selected = {r["language_object_id"] for r in result["matches"]}
            assert all(r["object_id"] not in selected for r in result["unmatched_languages"])


def test_both_endpoint_geography_and_missing_objects(foundation):
    from research_data.linking.geographic_areas import open_geographic_areas
    from research_data.tools import json_safe

    with open_geographic_areas(root=foundation.root) as reader:
        saved = {r["object_id"]: json_safe(r) for r in reader.objects()}
    objects = foundation.objects()
    assert {r["object_id"] for r in objects} == set(saved)
    assert sum(r["geography"]["area"] is None for r in objects) == 7
    assert all(r["geography"] == saved[r["object_id"]] for r in objects)
    result = foundation.matching("grambank", "dplace-dataset-ea", include_candidates=False)
    languages = {r["object_id"]: r for r in result["languages"]}
    societies = {r["object_id"]: r for r in result["societies"]}
    differing = [
        m
        for m in result["matches"]
        if m["state"] == "matched"
        and saved[m["language_object_id"]]["area"] != saved[m["society_object_id"]]["area"]
    ]
    assert differing
    for match in differing:
        assert (
            languages[match["language_object_id"]]["geography"]
            == saved[match["language_object_id"]]
        )
        assert (
            societies[match["society_object_id"]]["geography"] == saved[match["society_object_id"]]
        )
    excluded = [r for r in result["languages"] if not r["eligible"]]
    assert len(excluded) == 4
    assert all(r["language_reference"]["eligible"] is False for r in excluded)
    json.dumps(result)


def test_native_iso_without_glottocode_stays_on_its_source_object(foundation):
    from research_data.access import open_database

    with open_database("wals", root=foundation.root) as db:
        codes = dict(db.connection.execute(
            "SELECT language_id, iso639p3code FROM languages WHERE COALESCE(glottocode, '') = ''"
        ))
    objects = [item for item in foundation.objects(source="wals") if not item["glottocode"]]
    assert any(codes[item["source_id"]] for item in objects)
    assert any(not codes[item["source_id"]] for item in objects)
    for item in objects:
        native = codes[item["source_id"]]
        assert item["iso639_3_candidates"] == ({"wals": [native]} if native else {})
        assert item["glottolog_iso639_3"] is None
        assert not item["iso639_3_conflict"]


def test_original_numeric_reference_kinds_and_grafts(foundation):
    refs = foundation.references()
    kinds = {
        kind: next(r for r in refs if r["kind"] == kind)
        for kind in ("exact_leaf", "grafted_leaf", "group", "independent")
    }
    tree = foundation.phylogeny([r["reference_id"] for r in kinds.values()])
    graft = kinds["grafted_leaf"]
    node = next(n for n in tree["nodes"] if n["node_id"] == graft["node_id"])
    assert node["synthetic"] is True
    assert node["parent_id"] == graft["parent_id"]
    assert node["branch_length"] == graft["branch_length"]
    assert tree["group_references"] == [kinds["group"]]
    assert tree["independent_references"] == [kinds["independent"]]
    assert not {kinds[k]["reference_id"] for k in ("group", "independent")} & {
        leaf["reference_id"] for leaf in tree["leaves"]
    }
    json.dumps(tree)


def test_classification_and_provenance(foundation):
    nodes = foundation.classification_nodes()
    assert len(nodes) == 27254
    assert foundation.classification_nodes() is nodes
    tree = foundation.classification_subtree("nama1264")
    assert tree["selected_root_id"] == "nama1264"
    assert "nama1264" in {n["glottocode"] for n in tree["nodes"]}
    assert foundation.families()
    assert foundation.areas()
    provenance = foundation.provenance()
    assert provenance["language-society"]["seed"] == 0
    assert provenance["language-references"]["tree_id"] == "STATE_0"
    assert str(foundation.root) not in json.dumps(provenance)


def test_readers_do_not_modify_saved_assets(foundation):
    paths = list((foundation.root / "associations").glob("*/prepared/data.sqlite"))
    before = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in paths}
    foundation.attributes(["grambank:nama1264", "dplace:dplace-dataset-ea:Aa3"])
    foundation.profiles()
    foundation.provenance()
    assert before == {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in paths}


def test_every_fixed_assignment_against_its_current_source_population(foundation):
    """Check all source units even when their measurement values would be missing."""
    def point(obj):
        lat, lon = (math.radians(float(obj[k])) for k in ("latitude", "longitude"))
        return math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)

    def distance(a, b):
        # Independent of the reader's haversine expression.
        return 2 * 6371.0088 * math.asin(min(1.0, math.dist(point(a), point(b)) / 2))

    counts = Counter()
    ties = []
    for profile in foundation.profiles():
        result = foundation.matching(
            profile["language_source"], profile["collection_id"], include_candidates=False
        )
        by_code = defaultdict(list)
        for language in result["languages"]:
            if language["eligible"] and language["glottocode"]:
                by_code[language["glottocode"]].append(language)
        decisions = {r["society_object_id"]: r for r in result["matches"]}
        assert len(decisions) == len(result["matches"]) == len(result["societies"])
        for society in result["societies"]:
            key = society["object_id"]
            row = decisions[key]
            code = society["glottocode"]
            candidates = by_code[code]
            rule = "exact_glottocode"
            if not candidates and society["glottolog_level"] == "dialect":
                candidates = [
                    r for parent in society["language_level_glottocodes"] for r in by_code[parent]
                ]
                rule = "language_to_dialect"
            if not candidates:
                assert row["state"] == ("no_eligible_candidate" if code else "missing_glottocode")
                assert row["language_object_id"] is None and row["qualification"] is None
                assert row["distance_km"] is None and row["tie_count"] == 0
                counts[row["state"]] += 1
                continue
            distances = {r["object_id"]: distance(society, r) for r in candidates}
            nearest = min(distances.values())
            winners = {k for k, v in distances.items() if abs(v - nearest) <= 1e-9}
            assert row["state"] == "matched" and row["qualification"] == rule
            assert row["distance_km"] == pytest.approx(nearest, abs=1e-8)
            assert row["language_object_id"] in winners and row["tie_count"] == len(winners)
            if len(winners) > 1:
                ties.append((key, row["language_object_id"]))
            counts[rule] += 1
    assert counts == {
        "exact_glottocode": 2919, "language_to_dialect": 707,
        "no_eligible_candidate": 1570, "missing_glottocode": 2,
    }
    assert ties == [("dplace:dplace-dataset-ea:Ab18", "wals:shn")]


def test_unknown_objects_and_direct_candidates(foundation):
    with pytest.raises(KeyError, match="missing-id"):
        foundation.attributes(["grambank:missing-id"])
    result = foundation.candidates(
        "grambank", "dplace-dataset-ea", ["dplace:dplace-dataset-ea:Aa3"]
    )
    assert result
    assert {r["society_object_id"] for r in result} == {"dplace:dplace-dataset-ea:Aa3"}
