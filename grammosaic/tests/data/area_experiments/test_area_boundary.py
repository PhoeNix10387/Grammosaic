"""Geometry uncertainty, source framing and frozen-comparison invariants."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from scripts.experiments.geographic_areas.coordinate_boundaries import (
    BOUNDARY_VERSION,
    CoordinateAreaDraft,
)
from scripts.experiments.geographic_areas.evaluate_coordinate_area import evaluate
from scripts.experiments.geographic_areas.evaluation_bundle import (
    content_hash,
    read_global_evaluation,
    write_evaluation,
)
from scripts.experiments.geographic_areas.global_evaluation import evaluate_global_areas
from scripts.experiments.geographic_areas.paper_nearest import PaperNearestArea


def draft():
    return {
        "version": BOUNDARY_VERSION,
        "source": {"size": [361, 301], "fixed_commit": "fixed"},
        "registration": {
            "x_intercept_px": 180,
            "x_slope_px_per_deg": 1,
            "y_intercept_px": 150,
            "y_slope_px_per_transformed_deg": -1,
        },
        "registration_band_px": 2,
        "tracing_allowance_px": 1,
        "areas": [area("West", [[100, 100], [180, 100], [180, 200], [100, 200]])],
    }


def area(name, polygon, **fields):
    return {
        "area": name,
        "polygons_px": [polygon],
        "evidence": "test outline",
        "unresolved_interior": False,
        "latitude_domain": None,
        **fields,
    }


def pixel_predict(engine, x, y):
    return engine.predict(*engine.unproject(x, y))


def test_closed_edges_screening_and_uncovered_are_distinct():
    engine = CoordinateAreaDraft(draft())
    assert pixel_predict(engine, 150, 150)["prediction_area"] == "West"
    edge = pixel_predict(engine, 180, 150)
    assert edge["prediction_area"] is None
    assert edge["prediction_state"] == "near_outline"
    assert edge["candidate_count"] == 1
    nearby = pixel_predict(engine, 182, 150)
    assert nearby["interior_count"] == 0
    assert nearby["prediction_state"] == "near_outline"
    assert pixel_predict(engine, 190, 150)["prediction_state"] == "uncovered"


def test_overlap_does_not_use_first_area_and_order_changes_nothing():
    definition = draft()
    definition["areas"].append(area("East", [[130, 100], [210, 100], [210, 200], [130, 200]]))
    fact = pixel_predict(CoordinateAreaDraft(definition), 150, 150)
    assert fact["prediction_state"] == "overlapping_outlines"
    assert fact["central_area"] is None
    definition["areas"].reverse()
    other = pixel_predict(CoordinateAreaDraft(definition), 150, 150)
    assert {c["area"] for c in fact["candidates"]} == {c["area"] for c in other["candidates"]}
    assert other["prediction_area"] is None


def test_occluded_interior_stays_candidate_even_away_from_outer_edge():
    definition = draft()
    definition["areas"][0]["unresolved_interior"] = True
    fact = pixel_predict(CoordinateAreaDraft(definition), 150, 150)
    assert fact["candidate_count"] == 1
    assert fact["prediction_state"] == "unresolved_interior"
    assert fact["central_area"] is None


@pytest.mark.parametrize(
    "latitude,longitude,state",
    [
        (None, 10, "point_missing"),
        (91, 10, "point_invalid"),
        (True, 10, "point_invalid"),
        (90, 0, "outside_map_frame"),
        (-90, 0, "outside_map_frame"),
        (89, 0, "outside_map_frame"),
    ],
)
def test_point_guards_and_clipped_map_do_not_extrapolate(latitude, longitude, state):
    fact = CoordinateAreaDraft(draft()).predict(latitude, longitude)
    assert fact["prediction_state"] == state
    assert fact["candidate_count"] == 0


def test_wrap_multipart_and_frame_uncertainty():
    definition = draft()
    definition["source"]["size"] = [371, 301]
    definition["registration"]["x_intercept_px"] = 190
    definition["areas"] = [area("Wrapped", [[0, 100], [20, 100], [20, 200], [0, 200]])]
    engine = CoordinateAreaDraft(definition)
    fact = engine.predict(0, 178)
    assert fact["central_area"] == "Wrapped"
    assert fact["prediction_state"] == "map_frame_edge"
    assert fact["candidates"][0]["longitude_wrap"] == -1
    definition["areas"][0]["polygons_px"].append([[40, 100], [60, 100], [60, 200], [40, 200]])
    engine = CoordinateAreaDraft(definition)
    assert pixel_predict(engine, 50, 150)["prediction_area"] == "Wrapped"


def test_literal_latitude_cut_has_two_candidates_on_line_and_no_region_guard():
    definition = draft()
    outer = definition["areas"][0]["polygons_px"][0]
    definition["areas"] = [
        area("North", outer, latitude_domain={"minimum": -18, "maximum": 90}),
        area("South", outer, latitude_domain={"minimum": -90, "maximum": -18}),
    ]
    engine = CoordinateAreaDraft(definition)
    assert engine.predict(-17.99, -30)["prediction_area"] == "North"
    assert engine.predict(-18.01, -30)["prediction_area"] == "South"
    assert engine.predict(-18, -30)["prediction_area"] is None
    assert {c["area"] for c in engine.predict(-18, -30)["candidates"]} == {"North", "South"}


def test_invalid_draft_rejected():
    for mutate in (
        lambda d: d.update(registration_band_px=-10),
        lambda d: d.update(version="unreviewed"),
        lambda d: d["areas"].append(deepcopy(d["areas"][0])),
        lambda d: d["areas"][0].update(polygons_px=[[[1, 1], [1, 1], [2, 2]]]),
    ):
        definition = draft()
        mutate(definition)
        with pytest.raises(ValueError):
            CoordinateAreaDraft(definition)


def baseline():
    societies = [
        {
            "ID": f"society{i}",
            "Contribution_ID": "ea",
            "type": "society",
            "Name": "Same code",
            "Glottocode": "code0001",
            "Latitude": 0,
            "Longitude": -30,
        }
        for i in range(2)
    ]
    result = evaluate_global_areas(
        societies,
        [{"Glottocode": "code0001", "Area": "West", "Latitude": 0, "Longitude": -30}],
        seed=0,
    )
    result["sources"] = {"autotyp": {"identity": {"version": "fixed"}}}
    result["id"] = content_hash(result)
    return result


def test_frozen_nearest_reused_without_rng_and_source_objects_never_expand(monkeypatch):
    frozen = baseline()
    original = deepcopy(frozen)

    def forbidden(*args, **kwargs):
        pytest.fail("Coordinate comparison must not run nearest sampling")

    monkeypatch.setattr(PaperNearestArea, "__init__", forbidden)
    result = evaluate(frozen, draft())
    assert frozen == original
    assert len(result["tables"]["boundary_locations"]) == 2
    assert len(result["tables"]["boundary_comparisons"]) == 2
    assert len(result["tables"]["predictions"]) == 8
    assert result["tables"]["nearest_neighbors"] == frozen["tables"]["nearest_neighbors"]
    assert result["baseline_id"] == frozen["id"]
    assert all(row["shared_reference_objects"] == 2 for row in result["tables"]["paired_metrics"])


def test_reference_labels_cannot_change_spatial_predictions():
    frozen = baseline()
    first = evaluate(frozen, draft())
    for target in frozen["tables"]["targets"]:
        target["reference_area"] = "Different label"
        target["source_region"] = "Different continent"
    second = evaluate(frozen, draft())
    assert first["tables"]["boundary_locations"] == second["tables"]["boundary_locations"]
    assert first["tables"]["boundary_candidates"] == second["tables"]["boundary_candidates"]


def test_version_conflict_and_broken_frozen_bundle_rejected(tmp_path):
    frozen = baseline()
    definition = draft()
    definition["source"]["fixed_commit"] = "different"
    with pytest.raises(ValueError, match="versions differ"):
        evaluate(frozen, definition)
    output = tmp_path / "frozen"
    write_evaluation(frozen, output)
    assert read_global_evaluation(output) == frozen
    with (output / "targets.csv").open("a") as handle:
        handle.write("changed\n")
    with pytest.raises(ValueError, match="checksum"):
        read_global_evaluation(output)


def test_actual_geometry_is_versioned_and_has_explicit_unresolved_three_way_division():
    definition = json.loads(
        Path(__file__).with_name("area-coordinate-draft.json").read_text()
    )
    engine = CoordinateAreaDraft(definition)
    assert len(engine.areas) == 24
    assert {row["area"] for row in engine.areas if row["unresolved_interior"]} == {
        "N Coast New Guinea",
        "Interior New Guinea",
        "S New Guinea",
    }
    assert engine.predict(-18, 133)["prediction_area"] is None
    assert engine.predict(78, -70)["prediction_state"] == "outside_map_frame"
