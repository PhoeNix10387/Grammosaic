"""Independent scientific examples for directional language–society pairing."""

import math
from contextlib import nullcontext
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

import pytest
from research_data.linking import language_society as pairing


@pytest.fixture
def synthetic(tmp_path, monkeypatch):
    root = tmp_path / "sources"
    nodes = []

    def node(code, level, ancestors=()):
        nodes.append(
            dict(
                glottocode=code,
                level=level,
                ancestors=list(ancestors),
                parent_id=ancestors[-1] if ancestors else None,
                name=code,
            )
        )

    node("fami0001", "family")
    node("aaaa0001", "language", ["fami0001"])
    node("dial0001", "dialect", ["fami0001", "aaaa0001"])
    node("dial0002", "dialect", ["fami0001", "aaaa0001"])
    node("bbbb0001", "language", ["fami0001"])
    for code in ["cent2060", "east2449", "ocea1241", "poly1242"]:
        node(code, "language")

    def language(identifier, code, lat=None, lon=None):
        return dict(
            language_id=identifier,
            name=identifier,
            glottocode=code,
            latitude=lat,
            longitude=lon,
            level="language",
        )

    languages = [
        language("a", "aaaa0001", "0.000", "0.000"),
        language("dialect", "dial0001"),
        language("family", "fami0001"),
        language("missing", None),
        language("unknown", "gone0001"),
    ]
    languages += [language(c, c) for c in ["cent2060", "east2449", "ocea1241", "poly1242"]]

    def society(identifier, code, collection="c", lat=None, lon=None):
        return dict(
            society_id=identifier,
            society_collection_id=collection,
            name=identifier,
            glottocode=code,
            latitude=lat,
            longitude=lon,
            xd_id="shared",
            language_level_glottocodes=["aaaa0001", "bbbb0001"],
        )

    societies = [
        society("exact", "aaaa0001"),
        society("dialect", "dial0001"),
        society("sibling", "dial0002"),
        society("family", "fami0001"),
        society("missing", None),
        society("unknown", "gone0001"),
        society("repeated", "aaaa0001", "other"),
    ]
    snapshots = {}
    for source in ["glottolog", "grambank", "wals", "dplace"]:
        path = root / "databases" / source / "prepared" / "data.sqlite"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"fixture source must remain unchanged")
        snapshots[path] = path.read_bytes()

    def open_fixture(source, **kwargs):
        reader = SimpleNamespace(
            path=root / "databases" / source / "prepared/data.sqlite",
            metadata={"source": {"synthetic": True}},
        )
        reader.nodes = lambda **kw: deepcopy(nodes)
        reader.languages = lambda **kw: deepcopy(languages)
        reader.societies = lambda **kw: deepcopy(societies)
        reader.datasets = lambda **kw: [
            dict(dataset_id=c, society_collection_id=c, name=c) for c in ["c", "other"]
        ]
        return nullcontext(reader)

    monkeypatch.setattr(pairing, "open_database", open_fixture)
    return root, languages, societies, snapshots


@pytest.fixture
def prepared(synthetic, tmp_path):
    root, _, _, _ = synthetic
    return pairing.prepare(root, tmp_path / "pairs", seed=42, language_sources=["grambank"]), root


def test_identity_primary_code_and_source_immutability(prepared, synthetic):
    path, _ = prepared
    _, _, societies, snapshots = synthetic
    with pairing.open_language_society(path=path) as db:
        assert {p["profile_id"] for p in db.profiles()} == {"grambank:c", "grambank:other"}
        objects = list(db.objects("grambank:c"))
        by_id = {r["object_id"]: r for r in objects}
        assert "grambank:a" in by_id and "dplace:c:exact" in by_id
        assert by_id["grambank:a"]["latitude"] == Decimal("0.000")
        society_rows = list(db.objects("grambank:c", side="society"))
        assert len(society_rows) == len([s for s in societies if s["society_collection_id"] == "c"])
        assert by_id["dplace:c:missing"]["glottocode"] is None
        assert by_id["dplace:c:exact"]["language_level_glottocodes"] == ["aaaa0001", "bbbb0001"]
        for identifier in ["missing", "unknown", "cent2060", "east2449", "ocea1241", "poly1242"]:
            assert not by_id["grambank:" + identifier]["eligible"]
    assert all(p.read_bytes() == data for p, data in snapshots.items())


def test_profile_lookup_requires_a_unique_source_and_collection(synthetic, tmp_path):
    root, *_ = synthetic
    path = pairing.prepare(root, tmp_path / "pairs", seed=42)
    with pairing.open_language_society(path=path) as db:
        for profile in db.profiles():
            assert db.profile_for(profile["language_source"], profile["collection_id"]) == profile
        with pytest.raises(ValueError, match="No unique profile"):
            db.profile_for(None, "c")
        with pytest.raises(ValueError, match="Unknown society collections"):
            db.profile_for("grambank", "absent")


def test_directional_relationships_and_missing_coordinates(prepared):
    path, _ = prepared
    with pairing.open_language_society(path=path) as db:
        exact = db.assignment("grambank:c", "dplace:c:exact")
        assert exact["match"]["language_object_id"] == "grambank:a"
        dialect = db.assignment("grambank:c", "dplace:c:dialect")
        assert dialect["match"]["language_object_id"] == "grambank:dialect"
        # The sibling dialect has one eligible ancestor language; missing coordinates
        # cannot invalidate a unique scientific candidate.
        sibling = db.assignment("grambank:c", "dplace:c:sibling")
        assert sibling["match"]["language_object_id"] == "grambank:a"
        assert (
            db.assignment("grambank:c", "dplace:c:missing")["match"]["state"]
            == "missing_glottocode"
        )
        assert (
            db.assignment("grambank:c", "dplace:c:unknown")["match"]["state"]
            == "unresolved_glottocode"
        )
        family = db.assignment("grambank:c", "dplace:c:family")
        assert family["match"]["language_object_id"] == "grambank:family"
        candidates = list(db.candidates("grambank:c", society_object_ids=["dplace:c:exact"]))
        assert {r["language_object_id"] for r in candidates if r["eligible"]} == {"grambank:a"}
        assert (
            db.assignment("grambank:other", "dplace:other:repeated")["match"]["language_object_id"]
            == "grambank:a"
        )


def test_objects_filter_namespaced_ids_within_profile_and_side(prepared):
    path, _ = prepared
    with pairing.open_language_society(path=path) as db:
        rows = db.objects("grambank:c", object_ids=["grambank:a", "dplace:c:exact", "grambank:a"])
        assert {row["object_id"] for row in rows} == {"grambank:a", "dplace:c:exact"}
        assert len(rows) == 2
        assert db.objects("grambank:c", side="language", object_ids=[]) == []
        with pytest.raises(ValueError, match="dplace:other:repeated"):
            db.objects("grambank:c", object_ids=["dplace:other:repeated"])
        with pytest.raises(ValueError, match="grambank:a"):
            db.objects("grambank:c", side="society", object_ids=["grambank:a"])


def test_incident_matches_preserve_order_without_counting_both_endpoints_twice(prepared):
    path, _ = prepared
    with pairing.open_language_society(path=path) as db:
        keys = ["dplace:c:missing", "dplace:c:exact", "grambank:a", "grambank:a"]
        rows = db.matches("grambank:c")
        selected = db.incident_matches("grambank:c", keys)
        assert selected == [
            row for row in rows
            if row["language_object_id"] in keys or row["society_object_id"] in keys
        ]
        assert {r["society_object_id"] for r in selected} >= {
            "dplace:c:missing", "dplace:c:exact", "dplace:c:sibling",
        }
        assert db.incident_matches("grambank:c", []) == []
        assert db.incident_matches("grambank:c", None) == rows
        with pytest.raises(ValueError, match="Unknown object IDs"):
            db.incident_matches("grambank:c", [*keys, "dplace:other:repeated"])


def test_multiple_candidates_need_all_distances_and_nearest_is_selected(synthetic, tmp_path):
    root, languages, societies, _ = synthetic
    languages[:] = [
        dict(languages[0], language_id="near"),
        dict(languages[0], language_id="far", latitude="20"),
    ]
    societies[:] = [dict(societies[0], latitude="1", longitude="0")]
    path = pairing.prepare(root, tmp_path / "nearest", seed=9, language_sources=["wals"])
    with pairing.open_language_society(path=path) as db:
        assert (
            db.assignment("wals:c", "dplace:c:exact")["match"]["language_object_id"] == "wals:near"
        )
    languages[1]["latitude"] = None
    path = pairing.prepare(root, tmp_path / "missing-distance", seed=9, language_sources=["wals"])
    with pairing.open_language_society(path=path) as db:
        assignment = db.assignment("wals:c", "dplace:c:exact")["match"]
        assert assignment["language_object_id"] is None
        assert assignment["state"] == "coordinate_unresolved"


def test_ties_are_stable_under_input_order_and_collection_subset(synthetic, tmp_path):
    root, languages, societies, _ = synthetic
    languages[:] = [
        dict(languages[0], language_id="first", latitude="1"),
        dict(languages[0], language_id="second", latitude="-1"),
    ]
    societies[:] = [
        dict(societies[0], latitude="0", longitude="0"),
        dict(societies[-1], latitude="0", longitude="0"),
    ]
    path = pairing.prepare(root, tmp_path / "all", seed=17, language_sources=["wals"])
    with pairing.open_language_society(path=path) as db:
        expected = db.assignment("wals:c", "dplace:c:exact")["match"]["language_object_id"]
        assert expected in {"wals:first", "wals:second"}
    languages.reverse()
    societies.reverse()
    path = pairing.prepare(
        root, tmp_path / "subset", seed=17, language_sources=["wals"], collection_ids=["c"]
    )
    with pairing.open_language_society(path=path) as db:
        assert db.assignment("wals:c", "dplace:c:exact")["match"]["language_object_id"] == expected


def test_reverse_shared_and_family_relationships_are_audited_but_not_adopted(synthetic, tmp_path):
    root, languages, societies, _ = synthetic
    languages[:] = [languages[1], languages[2]]  # a dialect and a family
    societies[:] = [societies[0], societies[2]]  # its parent and sibling dialect
    path = pairing.prepare(root, tmp_path / "directional", seed=3, language_sources=["wals"])
    with pairing.open_language_society(path=path) as db:
        assert all(r["language_object_id"] is None for r in db.matches("wals:c"))
        candidates = list(db.candidates("wals:c"))
        assert candidates and not any(r["eligible"] for r in candidates)
        assert all(r["state"] == "no_eligible_candidate" for r in db.matches("wals:c"))


def test_prepare_refuses_overwrite_and_source_locations(prepared, synthetic):
    path, root = prepared
    before = path.read_bytes()
    with pytest.raises((ValueError, FileExistsError)):
        pairing.prepare(root, path.parent, seed=42, language_sources=["grambank"])
    assert path.read_bytes() == before
    for source in ["grambank", "dplace", "glottolog"]:
        with pytest.raises((ValueError, FileExistsError)):
            pairing.prepare(
                root,
                root / "databases" / source / "prepared",
                seed=42,
                language_sources=["grambank"],
            )
    assert all(p.read_bytes() == data for p, data in synthetic[3].items())



def _candidate(key, distance, relation="exact_glottocode"):
    return dict(candidate_id=key, language_object_id="wals:" + key, relationship=relation,
                eligible=relation in pairing.PRIORITIES, distance_km=distance, selected=False)


def _select(candidates, seed=1):
    society = {"object_id": "dplace:c:b", "exclusion_reason": None}
    return pairing._select("wals:c", "wals", society, candidates, seed)


def test_dateline_and_identity_precede_distance():
    distance = pairing.pairing_distance_km(
        {"latitude": 0, "longitude": -179}, {"latitude": 0, "longitude": 179}
    )
    assert distance == pytest.approx(222.39, abs=0.01)
    later = _candidate("less-precise", 1, "language_to_dialect")
    assert _select([later, _candidate("exact", distance)])["selected_candidate_id"] == "exact"
    assert later["reason"] == "lower_qualification"


def test_pairing_distance_respects_store_radius_and_geographic_limits():
    start = {"latitude": Decimal("20.000"), "longitude": 50}
    assert pairing.pairing_distance_km(start, start) == 0
    assert pairing.pairing_distance_km(start, {"latitude": 0}) is None
    assert pairing.pairing_distance_km(start, {"latitude": 0, "longitude": False}) is None
    near_antipode = {"latitude": -20.000001, "longitude": -130.000001}
    distance = pairing.pairing_distance_km(start, near_antipode)
    assert math.pi * pairing.EARTH_RADIUS_KM - 0.001 < distance <= math.pi * pairing.EARTH_RADIUS_KM
    quarter = pairing.pairing_distance_km(
        {"latitude": 0, "longitude": 0}, {"latitude": 90, "longitude": 0}, earth_radius_km=6000
    )
    assert quarter == pytest.approx(3000 * math.pi)


@pytest.mark.parametrize("lat", [None, True, float("inf"), float("nan"), -91, "?", 91])
def test_incomplete_top_layer_does_not_fall_back(lat):
    distance = pairing.pairing_distance_km(
        {"latitude": lat, "longitude": 0}, {"latitude": 1, "longitude": 0}
    )
    assert distance is None
    top = [_candidate("missing", distance), _candidate("known", 10)]
    later = _candidate("less-precise", 1, "language_to_dialect")
    result = _select([*top, later])
    assert result["state"] == "coordinate_unresolved" and result["language_object_id"] is None
    assert not any(item["selected"] for item in [*top, later])
    assert _select([top[0], later])["selected_candidate_id"] == "missing"


def test_seeded_lottery_cannot_choose_farther_or_lower_layer_or_change_global_state():
    import json
    import random

    candidates = [
        _candidate("a", 10), _candidate("b", 10), _candidate("far", 11),
        _candidate("less-precise", 1, "language_to_dialect"),
    ]
    before = random.getstate()
    selected = set()
    for seed in range(32):
        left = _select(json.loads(json.dumps(candidates)), seed)
        assert left == _select(deepcopy(candidates[::-1]), seed)
        assert left["tie_count"] == 2
        selected.add(left["selected_candidate_id"])
    assert selected == {"a", "b"}
    assert random.getstate() == before


@pytest.mark.parametrize("seed", [-1, True, 2.5, "3", None])
def test_invalid_lottery_seed_never_starts_preparation(tmp_path, seed):
    with pytest.raises(ValueError, match="seed"):
        pairing.prepare(tmp_path, seed=seed)
    assert not list(tmp_path.iterdir())
