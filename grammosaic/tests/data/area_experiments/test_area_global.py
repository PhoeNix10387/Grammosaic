"""Global single-realization scope, original identity and comparison denominators."""

from copy import deepcopy

import pytest

from scripts.experiments.geographic_areas import global_evaluation as area_global
from scripts.experiments.geographic_areas.global_evaluation import evaluate_global_areas


def source(code="code0001", area="Europe", **fields):
    return {
        "LID": 1,
        "Glottocode": code,
        "Area": area,
        "Language": "Language",
        "Latitude": 50,
        "Longitude": 10,
        **fields,
    }


def society(identifier="native", collection="dplace-dataset-ea", code="code0001", **fields):
    return {
        "ID": identifier,
        "Contribution_ID": collection,
        "Name": "Society",
        "type": "society",
        "Glottocode": code,
        "region": "Europe",
        "Latitude": "50",
        "Longitude": "10",
        "origLat": 0,
        "origLong": 0,
        **fields,
    }


def metrics(result, collection="dplace-dataset-ea", method="paper_nearest"):
    return next(
        row
        for row in result["tables"]["collection_metrics"]
        if row["collection_id"] == collection and row["method"] == method
    )


def test_global_targets_are_not_selected_by_australia_scope_or_reference_labels():
    societies = [
        society(),
        society("unconnected", code="code9999", region=None),
        society("missing-code", code=None),
        society("classification", type="language"),
        society("binford", collection="dplace-dataset-binford"),
        society("ccmc", collection="dplace-dataset-ccmc"),
    ]
    result = evaluate_global_areas(societies, [source(), source(LID=2)], seed=0)
    assert len(result["tables"]["targets"]) == 4
    assert len(result["tables"]["reference_candidates"]) == 6
    assert result["tables"]["exclusions"][0]["society_id"] == "missing-code"
    assert metrics(result, "dplace-dataset-binford")["targets"] == 1
    assert metrics(result, "dplace-dataset-ccmc")["targets"] == 1
    nearest = metrics(result)
    assert (nearest["native_societies"], nearest["missing_code_exclusions"]) == (3, 1)
    assert (nearest["targets"], nearest["assigned"], nearest["scored_objects"]) == (2, 2, 1)
    boundary = metrics(result, method="reviewed_coordinate_boundary")
    assert boundary["assigned"] == 0
    assert boundary["reference_agreement_rate"] is None
    assert {
        row["prediction_state"]
        for row in result["tables"]["predictions"]
        if row["method"] == "reviewed_coordinate_boundary"
    } == {"rule_unavailable"}


def test_single_realization_calls_paper_predict_once_without_code_exclusion(monkeypatch):
    calls = []
    parent = area_global.PaperNearestArea

    class ObservedSampler(parent):
        def __init__(self, rows, *, seed):
            calls.append(("construct", seed))
            super().__init__(rows, seed=seed)

        def predict(self, targets, **kwargs):
            calls.append(("predict", len(targets), kwargs))
            return super().predict(targets, **kwargs)

    monkeypatch.setattr(area_global, "PaperNearestArea", ObservedSampler)
    result = evaluate_global_areas([society()], [source()], seed=7)
    assert calls == [("construct", 7), ("predict", 1, {})]
    assert result["rules"]["realizations"] == 1
    assert result["rules"]["seed"] == 7
    assert not {"seed_metrics", "sampling_sensitivity", "prediction_frequencies"} & set(
        result["tables"]
    )


def test_no_original_point_fallback_and_no_invalid_point_exclusion():
    result = evaluate_global_areas([society(Latitude=None, Longitude=None)], [source()], seed=0)
    target = result["tables"]["targets"][0]
    assert target["point_state"] == "missing"
    assert target["latitude"] is None
    assert result["tables"]["nearest_neighbors"][0]["prediction_state"] == "point_missing"
    assert metrics(result)["coverage"] == 0
    assert metrics(result, method="exact_glottocode")["assigned"] == 1


def test_native_societies_do_not_expand_by_register_matches_or_merge_by_code():
    societies = [society("one"), society("two"), society("one", collection="dplace-dataset-sccs")]
    result = evaluate_global_areas(societies, [source(), source(LID=2)], seed=0)
    assert len(result["tables"]["targets"]) == 3
    assert len(result["tables"]["reference_candidates"]) == 6
    assert len({row["target_id"] for row in result["tables"]["targets"]}) == 3
    assert metrics(result)["targets"] == 2
    assert metrics(result)["unique_glottocodes"] == 1
    assert metrics(result, "dplace-dataset-sccs")["targets"] == 1


def test_multi_area_original_reference_remains_ambiguous_and_candidates_retained():
    rows = [source(), source(area="Inner Asia", Latitude=55, LID=2)]
    result = evaluate_global_areas([society()], rows, seed=0)
    assert result["tables"]["targets"][0]["reference_state"] == "ambiguous"
    assert metrics(result)["assigned"] == 1
    assert metrics(result)["scored_objects"] == 0
    assert metrics(result)["reference_agreement_rate"] is None
    assert len(result["tables"]["donor_area_candidates"]) == 2
    assert sum(row["selected"] for row in result["tables"]["donor_area_candidates"]) == 1


def test_reviewed_coordinate_boundary_is_not_extrapolated_globally():
    societies = [
        society("europe"),
        society("australia", region="Australia", Latitude=-16, Longitude=130, code="code0002"),
    ]
    rows = [source(), source("code0002", "N Australia", Latitude=-16, Longitude=130, LID=2)]
    result = evaluate_global_areas(societies, rows, seed=0)
    boundary = metrics(result, method="reviewed_coordinate_boundary")
    assert boundary["assigned"] == 1
    assert boundary["scored_objects"] == 1
    assert boundary["agreements"] == 1


def test_input_preservation_and_raw_coordinate_types():
    societies, rows = [society()], [source()]
    original = deepcopy((societies, rows))
    result = evaluate_global_areas(societies, rows, seed=0)
    target = result["tables"]["targets"][0]
    assert target["source_latitude"] == "50"
    assert target["source_latitude_type"] == "string"
    assert target["latitude"] == 50.0
    assert (societies, rows) == original


def test_missing_code_only_collection_retains_coverage_denominator():
    result = evaluate_global_areas([society(code=None)], [source()], seed=0)
    nearest = metrics(result)
    assert nearest["native_societies"] == 1
    assert nearest["targets"] == 0
    assert nearest["coverage"] is None
    assert nearest["reference_agreement_rate"] is None


def test_repeated_native_identity_rejected():
    with pytest.raises(ValueError, match="Repeated native"):
        evaluate_global_areas([society(), society()], [source()], seed=0)
