"""Paper sampling semantics, geographic distances and comparison denominators."""

import math
import random
from collections import Counter
from copy import deepcopy

import pytest

from scripts.experiments.geographic_areas.australia_pilot import evaluate_australia_societies
from scripts.experiments.geographic_areas.method_comparison import compare_area_methods
from scripts.experiments.geographic_areas.paper_nearest import EARTH_RADIUS_KM, PaperNearestArea


def source(code="aaaa0001", area="N Australia", lat=-16, lon=130, lid=1):
    return {
        "Glottocode": code,
        "Area": area,
        "Latitude": lat,
        "Longitude": lon,
        "LID": lid,
        "Language": "Language",
    }


def target(lat=-16, lon=130, code="aaaa0001"):
    return {"latitude": lat, "longitude": lon, "glottocode": code}


@pytest.mark.parametrize(
    "donor,point,angle",
    [
        ((0, 0), (0, 90), math.pi / 2),
        ((0, 179), (0, -179), math.pi / 90),
        ((0, 0), (0, 180), math.pi),
        ((0, 0), (0, 0), 0),
    ],
)
def test_spherical_distance_units_and_longitude_wrap(donor, point, angle):
    result = PaperNearestArea([source(lat=donor[0], lon=donor[1])], seed=0).predict(
        [target(*point)]
    )[0]
    assert result["distance_km"] == pytest.approx(EARTH_RADIUS_KM * angle, abs=1e-5)


def test_global_nearest_has_no_exact_code_or_australia_label_priority():
    rows = [source(lat=-40), source("bbbb0002", "Southeast Asia", lat=-16, lid=2)]
    result = PaperNearestArea(rows, seed=0).predict([target()])[0]
    assert result["donor_glottocode"] == "bbbb0002"
    assert result["prediction_area"] == "Southeast Asia"
    assert result["same_target_code"] is False


def test_holdout_removes_every_area_of_target_code():
    rows = [
        source(),
        source(area="S Australia", lat=-17, lid=2),
        source("bbbb0002", "Southeast Asia", lat=-20, lid=3),
    ]
    held_out = PaperNearestArea(rows, seed=0).predict([target()], exclude_target_code=True)[0]
    assert held_out["donor_glottocode"] == "bbbb0002"
    assert held_out["prediction_area"] == "Southeast Asia"
    empty = PaperNearestArea(rows[:2], seed=0).predict([target()], exclude_target_code=True)[0]
    assert empty["prediction_area"] is None
    assert empty["prediction_state"] == "no_reference_points"


def test_final_draw_uses_distinct_code_areas_even_if_point_area_differs():
    rows = [source(lid=i) for i in range(1, 101)] + [source(area="S Australia", lat=-40)]
    labels = set()
    for seed in range(30):
        sampler = PaperNearestArea(rows, seed=seed)
        result = sampler.predict([target()])[0]
        assert sampler.areas["aaaa0001"] == ["N Australia", "S Australia"]
        assert len(sampler.representatives) == 2
        assert result["donor_point_area"] == "N Australia"
        assert result["donor_area_candidate_count"] == 2
        labels.add(result["prediction_area"])
    assert labels == {"N Australia", "S Australia"}


def test_representative_draw_does_not_retry_invalid_group_member():
    rows = [source(), source(lat=None, lid=2)]
    outcomes = []
    for seed in range(20):
        sampler = PaperNearestArea(rows, seed=seed)
        assert len(sampler.representatives) == 1
        outcomes.append(sampler.predict([target()])[0]["prediction_state"])
    assert set(outcomes) == {"single", "no_reference_points"}


def test_final_area_lookup_includes_known_area_without_valid_representative():
    rows = [source(), source(area="S Australia", lat=None, lid=2)]
    result = [PaperNearestArea(rows, seed=seed).predict([target()])[0] for seed in range(20)]
    assert {row["prediction_area"] for row in result} == {"N Australia", "S Australia"}
    assert all(row["donor_point_area"] == "N Australia" for row in result)


def test_invalid_donors_stay_in_sampling_evidence_without_distance_eligibility():
    sampler = PaperNearestArea([source(code=None), source(area=None), source(lat=True)], seed=0)
    assert len(sampler.representatives) == 3
    assert not sampler.donors
    assert not any(row["distance_eligible"] for row in sampler.representatives)


def test_equal_distance_tie_preserves_first_ordered_group_and_diagnostics():
    rows = [source("bbbb0002", "S Australia"), source()]
    result = PaperNearestArea(rows, seed=0).predict([target()])[0]
    assert result["donor_glottocode"] == "aaaa0001"
    assert result["distance_tie_count"] == 2
    assert result["other_point_area_distance_km"] == result["distance_km"]
    assert result["distance_gap_km"] == 0


@pytest.mark.parametrize(
    "lat,lon,state",
    [
        (None, 0, "point_missing"),
        (0, None, "point_missing"),
        (True, 0, "point_invalid"),
        (91, 0, "point_invalid"),
        (0, 181, "point_invalid"),
        (float("nan"), 0, "point_invalid"),
        (0, "inf", "point_invalid"),
    ],
)
def test_target_point_failures_are_retained(lat, lon, state):
    result = PaperNearestArea([source()], seed=0).predict([target(lat, lon)])[0]
    assert result["prediction_state"] == state
    assert result["prediction_area"] is None
    assert result["distance_km"] is None


def test_reproducible_local_rng_does_not_mutate_sources_or_global_rng():
    rows = [source(), source(lat=-17, lid=2), source(area="S Australia", lat=-40)]
    points = [target(), target(-30)]
    original = deepcopy((rows, points))
    state = random.getstate()
    first = PaperNearestArea(rows, seed=7).predict(points)
    assert first == PaperNearestArea(rows, seed=7).predict(points)
    assert (rows, points) == original
    assert random.getstate() == state


@pytest.mark.parametrize("seed", [True, "0", 0.0])
def test_seed_requires_integer(seed):
    with pytest.raises(ValueError, match="integer"):
        PaperNearestArea([], seed=seed)


def comparison_fixture():
    def society(identifier, collection, code):
        return {
            "ID": identifier,
            "Name": identifier,
            "type": "society",
            "region": "Australia",
            "Contribution_ID": collection,
            "Glottocode": code,
            "Latitude": -16,
            "Longitude": 130,
            "origLat": None,
            "origLong": None,
        }

    rows = [source(), source(lid=2)]
    societies = [
        society("one", "dplace-dataset-ea", "aaaa0001"),
        society("two", "dplace-dataset-ea", "aaaa0001"),
        society("three", "dplace-dataset-ea", "zzzz0009"),
        society("one", "dplace-dataset-sccs", "aaaa0001"),
    ]
    baseline = evaluate_australia_societies(societies, rows)
    baseline.update(id="test-baseline", sources={}, definitions=[])
    return baseline, rows


def test_comparison_keeps_native_units_collections_and_unscored_expansion():
    baseline, rows = comparison_fixture()
    original = deepcopy((baseline, rows))
    result = compare_area_methods(baseline, rows, seeds=[0, 1, 2])
    metrics = result["tables"]["method_metrics"]
    ea = {
        row["method"]: row
        for row in metrics
        if row["collection_id"] == "dplace-dataset-ea" and row["point_role"] == "source_adopted"
    }
    assert ea["exact_glottocode"]["objects"] == 3
    assert ea["exact_glottocode"]["assigned"] == 2
    assert ea["exact_glottocode"]["agreements"] == 2  # Two LIDs never double this.
    assert ea["paper_nearest"]["assigned"] == 3
    assert ea["paper_nearest"]["scored_objects"] == 2
    assert ea["paper_nearest_excluding_target_code"]["assigned"] == 1
    empty = [row for row in metrics if row["collection_id"] == "dplace-dataset-wnai"]
    assert all(row["coverage"] is None and row["reference_agreement_rate"] is None for row in empty)
    register = [row for row in metrics if row["scope"] == "register_diagnostic"]
    assert all(row["objects"] == 2 for row in register)
    targets = result["tables"]["targets"]
    assert all(type(row["object_id"]) is str for row in targets)
    assert {row["object_id_type"] for row in targets} == {"string", "integer"}
    assert {row["object_id"] for row in targets if row["scope"] == "register_diagnostic"} == {
        "1",
        "2",
    }
    assert (baseline, rows) == original


def test_comparison_keeps_missing_original_points_and_seed_denominators():
    baseline, rows = comparison_fixture()
    result = compare_area_methods(baseline, rows, seeds=[0, 1, 2])
    predictions = result["tables"]["predictions"]
    orig = [
        row
        for row in predictions
        if row["scope"] == "society"
        and row["point_role"] == "original_place"
        and row["method"] == "paper_nearest"
    ]
    assert len(orig) == 4
    assert all(row["prediction_state"] == "point_missing" for row in orig)
    counts = Counter()
    for row in result["tables"]["prediction_frequencies"]:
        counts[row["target_id"], row["method"]] += row["runs"]
    assert set(counts.values()) == {3}
    assert all(row["seed"] is None for row in predictions if row["method"] == "exact_glottocode")


@pytest.mark.parametrize("seeds", [[], [0, 0], [True], ["0"]])
def test_comparison_rejects_invalid_sensitivity_seeds(seeds):
    baseline, rows = comparison_fixture()
    with pytest.raises(ValueError, match="distinct integer"):
        compare_area_methods(baseline, rows, seeds=seeds)
