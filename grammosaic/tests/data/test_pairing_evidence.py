"""Exercise focused evidence against the prepared public association snapshot."""

import json

import pytest

from grammosaic.research.pairing_evidence import read_pairing_evidence

STORE = "associations/language-society/prepared/data.sqlite"
PROFILE = "grambank:dplace-dataset-sccs"
SOCIETY = "dplace:dplace-dataset-sccs:SCCS83"
FIXED = "grambank:java1254"
RECORDED_ALTERNATIVE = "grambank:cire1240"
UNRECORDED_ALTERNATIVE = "grambank:abad1241"


@pytest.fixture
def root(public_data_root):
    root = public_data_root
    paths = [
        STORE,
        *(f"databases/{source}/prepared/data.sqlite" for source in ("dplace", "glottolog")),
    ]
    if not all((root / path).is_file() for path in paths):
        pytest.skip("Prepared association and original source snapshots are unavailable")
    return root


def test_evidence_pages_alternatives_without_changing_fixed_assignment(root):
    first = read_pairing_evidence(root, PROFILE, SOCIETY, limit=1)
    second = read_pairing_evidence(root, PROFILE, SOCIETY, offset=first["next_offset"], limit=1)

    assert first["total"] == second["total"] == 2
    assert second["next_offset"] is None
    assert first["fixed_assignment"] == second["fixed_assignment"]
    assert first["fixed_assignment"]["language_object_id"] == FIXED
    assert first["selected_language"]["object_id"] == FIXED
    assert first["society"]["collection_id"] == "dplace-dataset-sccs"
    assert first["society"]["time"]["status"] == "published_focal_year"
    assert isinstance(first["society"]["time"]["value"], int)
    assert first["source"]["inputs"]["glottolog"]["snapshot_commit"]

    (alternative,) = first["candidates"]
    assert alternative["language"]["object_id"] == RECORDED_ALTERNATIVE
    assert alternative["language"]["glottolog_level"] == "dialect"
    assert alternative["classification"]["closest_common_glottocode"] == "java1254"
    assert alternative["classification"]["classification_edge_distance"] == 2
    assert alternative["geography"]["basis"] == "recorded_pairing_distance"
    assert alternative["geography"]["distance_km"] > 0
    assert alternative["recorded_candidate"]["reason"] == "not_adopted"
    assert not alternative["fixed_adoption"]
    assert second["candidates"][0]["fixed_adoption"]
    json.dumps(first, allow_nan=False)


def test_unrecorded_alternative_has_evidence_without_adoption(root):
    evidence = read_pairing_evidence(
        root, PROFILE, SOCIETY, language_object_ids=[UNRECORDED_ALTERNATIVE]
    )
    (alternative,) = evidence["candidates"]
    assert evidence["fixed_assignment"]["language_object_id"] == FIXED
    assert alternative["recorded_candidate"] is None
    assert alternative["geography"]["basis"] == "original_source_points"
    assert alternative["geography"]["distance_km"] > 0
    assert alternative["language"]["time"]["status"] == "unknown"
    assert not alternative["fixed_adoption"]
    with pytest.raises(ValueError, match="wals:eng"):
        read_pairing_evidence(root, PROFILE, SOCIETY, language_object_ids=["wals:eng"])


def test_only_unrecorded_alternatives_use_the_store_radius(tmp_path, monkeypatch):
    from research_data.linking import open_language_society

    from tests.fixtures.data.code_foundation import make_sources

    assets, _ = make_sources(tmp_path)
    ids = ["grambank:l4", "grambank:l1"]

    def read():
        return read_pairing_evidence(
            assets.root, "grambank:sample", "dplace:sample:s2", language_object_ids=ids
        )

    original = read()

    def with_radius(*, root):
        reader = open_language_society(root=root)
        reader.metadata["earth_radius_km"] *= 2
        return reader

    monkeypatch.setattr("grammosaic.research.pairing_evidence.open_language_society", with_radius)
    result = read()
    alternative, recorded = result["candidates"]
    assert [row["language"]["object_id"] for row in result["candidates"]] == ids
    assert result["fixed_assignment"] == original["fixed_assignment"]
    assert recorded["fixed_adoption"] and recorded == original["candidates"][1]
    assert recorded["geography"]["distance_km"] > 0
    assert alternative["recorded_candidate"] is None
    baseline = original["candidates"][0]["geography"]["distance_km"]
    assert baseline > 0
    assert alternative["geography"]["distance_km"] == 2 * baseline


def test_missing_supplemental_sources_leave_time_and_classification_unknown(root, tmp_path):
    store = tmp_path / STORE
    store.parent.mkdir(parents=True)
    store.symlink_to(root / STORE)
    evidence = read_pairing_evidence(tmp_path, PROFILE, SOCIETY, language_object_ids=[FIXED])
    (selected,) = evidence["candidates"]
    assert selected["fixed_adoption"]
    assert selected["classification"]["status"] == "unknown"
    assert selected["geography"]["basis"] == "recorded_pairing_distance"
    assert evidence["society"]["time"]["status"] == "unknown"
    assert evidence["society"]["time"]["value"] is None


def test_unresolved_source_code_keeps_the_requested_language(tmp_path, monkeypatch):
    from tests.fixtures.data import code_foundation

    cldf = code_foundation.cldf

    def unresolved(directory, tables):
        if directory.name == "native-grambank":
            fields, rows = tables["languages.csv"]
            rows[-1][fields.index("Glottocode")] = "gone0001"
        return cldf(directory, tables)

    monkeypatch.setattr(code_foundation, "cldf", unresolved)
    assets, _ = code_foundation.make_sources(tmp_path)
    result = read_pairing_evidence(
        assets.root, "grambank:sample", "dplace:sample:s1", language_object_ids=["grambank:l4"]
    )
    (alternative,) = result["candidates"]
    assert result["selected_language"]["object_id"] == "grambank:l1"
    assert alternative["language"]["glottocode"] == "gone0001"
    assert alternative["language"]["exclusion_reason"] == "unresolved_glottocode"
    assert alternative["classification"]["status"] == "unknown"
    assert not alternative["fixed_adoption"]
    with pytest.raises(ValueError, match="typo"):
        read_pairing_evidence(
            assets.root, "grambank:sample", "dplace:sample:s1",
            language_object_ids=["grambank:l4", "grambank:typo"],
        )


def test_geographic_reading_preserves_both_coordinate_endpoints(root):
    if not (root / "associations/geographic-areas/prepared/data.sqlite").exists():
        pytest.skip("Area snapshot unavailable")
    evidence = read_pairing_evidence(
        root, "grambank:dplace-dataset-ea", "dplace:dplace-dataset-ea:Na3"
    )
    assert evidence["society"]["area_assignment"]["area"] == "Alaska-Oregon"
    assert evidence["selected_language"]["area_assignment"]["area"] == "E North America"
    for side in ("society", "selected_language"):
        obj = evidence[side]
        assert obj["area_assignment"]["coordinate_endpoint"] == obj["object_id"]
        assert obj["area_assignment"]["reference"] == "autotyp"
    javanese = read_pairing_evidence(root, PROFILE, SOCIETY)
    assert javanese["society"]["classification"]["level"] == "language"
    assert javanese["society"]["time"]["value"] == 1954
    assert {item["language"]["classification"]["level"] for item in javanese["candidates"]} == {
        "language",
        "dialect",
    }
    assert all(item["language"]["time"]["value"] is None for item in javanese["candidates"])
