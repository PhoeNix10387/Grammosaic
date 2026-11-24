"""Area pilot scientific boundaries, reference denominators and source preservation."""

import csv
import hashlib
import json
from copy import deepcopy

import pytest

from scripts.experiments.geographic_areas.australia_pilot import (
    area_reference,
    australia_location,
    compare_area_evidence,
    evaluate_australia_societies,
)
from scripts.experiments.geographic_areas.evaluation_bundle import content_hash, write_evaluation


def register(code="lang0001", area="N Australia", **fields):
    return {
        "Glottocode": code,
        "Area": area,
        "LID": 1,
        "Language": "Language",
        "Latitude": -16,
        "Longitude": 130,
        **fields,
    }


def society(identifier="native-1", code="lang0001", **fields):
    return {
        "ID": identifier,
        "Glottocode": code,
        "Contribution_ID": "dplace-dataset-ea",
        "type": "society",
        "region": "Australia",
        "Name": "Society",
        "Latitude": "-16",
        "Longitude": "130",
        "origLat": None,
        "origLong": None,
        **fields,
    }


@pytest.mark.parametrize(
    "matches,state,label",
    [
        ([], "not_matched", None),
        ([register(), register(LID=2)], "unique", "N Australia"),
        ([register(), register(area="S Australia", LID=2)], "ambiguous", None),
        ([register(area=None)], "source_area_missing", None),
        ([register(), register(area=None, LID=2)], "partial_area_missing", None),
    ],
)
def test_reference_keeps_incomplete_and_ambiguous_matches(matches, state, label):
    result = area_reference("lang0001", matches)
    assert (result["reference_state"], result["reference_area"]) == (state, label)


def test_reference_never_uses_different_or_parent_code():
    assert area_reference(None, [register(code=None)])["reference_area"] is None
    with pytest.raises(ValueError, match="exact original"):
        area_reference("dial0001", [register()])
    result = evaluate_australia_societies(
        [society(code="dial0001", Language_Level_Glottocodes=["lang0001"])], [register()]
    )
    assert result["tables"]["societies"][0]["reference_state"] == "not_matched"


@pytest.mark.parametrize(
    "lat,lon,state",
    [
        (None, "130", "point_missing"),
        ("-16", None, "point_missing"),
        (True, 130, "point_invalid"),
        ("NaN", "130", "point_invalid"),
        ("-16", "inf", "point_invalid"),
        ("-91", "130", "point_invalid"),
        ("-16", "-270", "point_invalid"),
        ("-16", "40", "outside_pilot_envelope"),
        ("-18", "130", "boundary"),
    ],
)
def test_missing_invalid_outside_and_on_boundary_are_not_forced(lat, lon, state):
    result = australia_location("Australia", lat, lon)
    assert result["spatial_state"] == state
    assert result["spatial_area"] is None


def test_pilot_eligibility_is_independent_of_labels_and_not_a_bounding_box():
    rows = [society(code="other001"), society("papua", region="Papuasia")]
    result = evaluate_australia_societies(rows, [register(code="other001", area="Oceania")])
    primary = [r for r in result["tables"]["locations"] if r["point_role"] == "source_adopted"]
    assert primary[0]["comparison_state"] == "disagree"  # Out-of-class labels are not dropped.
    assert primary[1]["spatial_state"] == "outside_pilot"
    assert result["collections"][0]["source_adopted"]["disagreements"] == 1


def test_tie_and_multiple_register_matches_do_not_expand_society_denominator():
    rows = [society(), society("on-line", Latitude="-18")]
    result = evaluate_australia_societies(rows, [register(), register(LID=2)])
    stats = result["collections"][0]["source_adopted"]
    assert stats["objects"] == 2 and stats["scored_objects"] == 1
    assert stats["agreements"] == 1 and stats["unique_glottocodes"] == 1
    assert stats["code_groups_with_unscored_objects"] == 1
    candidates = [
        r["area"] for r in result["tables"]["spatial_candidates"] if r["society_id"] == "on-line"
    ]
    assert candidates == ["N Australia", "S Australia"]
    assert len(result["tables"]["reference_candidates"]) == 4


def test_all_collections_are_separate_and_classification_nodes_are_excluded():
    rows = [
        society(),
        society(Contribution_ID="dplace-dataset-sccs"),
        society("binford", Contribution_ID="dplace-dataset-binford"),
        society("ccmc", Contribution_ID="dplace-dataset-ccmc"),
        society("catalog", type="language"),
    ]
    result = evaluate_australia_societies(rows, [register()])
    assert len(result["collections"]) == 4
    assert [r["pilot_societies"] for r in result["collections"]] == [1, 1, 1, 1]
    assert len(result["tables"]["societies"]) == 4
    with pytest.raises(ValueError, match="Repeated native"):
        evaluate_australia_societies([society(), society()], [])


@pytest.mark.parametrize(
    "matches,latitude,combination",
    [
        ([register()], "-16", "agreement"),
        ([register()], "-22", "conflict"),
        ([register()], None, "record_only"),
        ([], "-16", "spatial_only"),
        ([register(), register(area="S Australia")], "-16", "spatial_supports_candidate"),
        ([register(area="Oceania"), register(area="S Australia")], "-16", "candidate_conflict"),
        ([], None, "unresolved"),
    ],
)
def test_combination_reports_evidence_without_selecting_a_final_area(
    matches, latitude, combination
):
    reference = area_reference("lang0001", matches)
    result = compare_area_evidence(
        reference, australia_location("Australia", latitude, 130), matches
    )
    assert result["combined_evidence_state"] == combination
    assert set(result) == {"comparison_state", "combined_evidence_state"}


def test_original_point_is_separate_and_source_inputs_stay_unchanged():
    rows = [society(origLat="-22", origLong="130")]
    matches = [register()]
    before = deepcopy((rows, matches))
    result = evaluate_australia_societies(rows, matches)
    locations = result["tables"]["locations"]
    assert locations[0]["source_latitude"] == "-16"
    assert locations[0]["source_latitude_type"] == "string"
    assert locations[0]["comparison_state"] == "agree"
    assert locations[1]["comparison_state"] == "disagree"
    assert result["collections"][0]["point_sensitivity"]["changed_side"] == 1
    assert (rows, matches) == before


def test_register_point_diagnostic_does_not_inflate_society_evaluation():
    matches = [register(Latitude=-20), register(code="lang0002", Latitude=-18)]
    result = evaluate_australia_societies([society()], matches)
    assert result["collections"][0]["source_adopted"]["agreements"] == 1
    assert result["register_point_diagnostic"]["disagreements"] == 1
    assert result["register_point_diagnostic"]["spatial_states"]["boundary"] == 1


def test_bundle_binds_source_cells_and_preserves_new_output(tmp_path):
    result = evaluate_australia_societies([society(Name="\\N", Longitude="130")], [register()])
    result["version"] = "area-spatial-evaluation-v1"
    result["id"] = content_hash(result)
    output = tmp_path / "result"
    write_evaluation(result, output)
    manifest = json.loads((output / "manifest.json").read_text())
    for name, checksum in manifest["files"].items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == checksum
    with (output / "locations.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["evaluation_id"] == result["id"]
    assert rows[0]["source_latitude"] == "-16"
    assert rows[0]["source_latitude_type"] == "string"
    assert rows[0]["society_name"] == "\\\\N"
    assert rows[1]["source_latitude"] == "\\N"
    assert rows[1]["source_latitude_type"] == "null"
    with pytest.raises(FileExistsError):
        write_evaluation(result, output)
    result["tables"]["societies"][0]["glottocode"] = "changed1"
    with pytest.raises(ValueError, match="content changed"):
        write_evaluation(result, tmp_path / "mutated")
    assert not (tmp_path / "mutated").exists()


def test_non_scalar_failure_never_leaves_a_partial_export(tmp_path):
    result = evaluate_australia_societies([society()], [])
    result["tables"]["societies"][0]["society_name"] = ["nested"]
    result["version"] = "area-spatial-evaluation-v1"
    result["id"] = content_hash(result)
    with pytest.raises(ValueError, match="scalars"):
        write_evaluation(result, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()
    assert not list(tmp_path.glob(".area-pilot-*"))
