import json

import pytest

from research_methods import masked_validation
from research_methods.masked_validation import compare_masked_predictions


def _row(unit_id, target, predictor, family="f1", area="a1"):
    return {
        "unit_id": unit_id,
        "target": target,
        "predictors": {"x": predictor},
        "family": family,
        "area": area,
    }


def _compare(rows, *, target_kind="numeric", predictor_kind="numeric", **kwargs):
    return compare_masked_predictions(
        rows, target_kind=target_kind, predictor_kinds={"x": predictor_kind}, **kwargs
    )


def _training(protocol, fold):
    if protocol["training_membership"] == "other_partition_same_group":
        eligible = [
            other
            for other in protocol["folds"]
            if other["group"] == fold["group"] and other["partition"] != fold["partition"]
        ]
    else:
        eligible = [other for other in protocol["folds"] if other["group"] != fold["group"]]
    return {unit_id for other in eligible for unit_id in other["test_unit_ids"]}


def test_numpy_observations_score_as_their_native_scalars():
    import numpy as np

    rows = [
        _row(str(i), np.int64(i % 2), np.float32(i), f"f{i % 2}", f"a{i % 3}")
        for i in range(24)
    ]
    plain = [_row(str(i), i % 2, float(i), f"f{i % 2}", f"a{i % 3}") for i in range(24)]
    output = _compare(rows, seed=17, target_kind="categorical")
    assert output == _compare(plain, seed=17, target_kind="categorical")
    json.dumps(output, allow_nan=False)


def test_seeded_membership_is_order_independent_at_target_grain():
    rows = [_row(str(i), i, 2 * i, f"f{i % 2}", f"a{i % 3}") for i in range(24)]
    rows += [rows[0], _row("unobserved", None, 1), _row("no-family", 2, 2, None)]
    result = _compare(rows, seed=27)
    assert result == _compare(reversed(rows), seed=27)
    assert result["input_rows"] == 27
    assert result["target_units"] == 26
    assert result["known_target_units"] == 25
    assert result["missing_target_unit_ids"] == ["unobserved"]
    assert result["protocols"]["held_out_family"]["excluded_unknown_group_unit_ids"] == [
        "no-family"
    ]
    assert (
        result["protocols"]["within_group"]["folds"]
        != _compare(rows, seed=28)["protocols"]["within_group"]["folds"]
    )
    for protocol in result["protocols"].values():
        tested = set()
        for fold in protocol["folds"]:
            training = _training(protocol, fold)
            assert fold["train_unit_count"] == len(training)
            assert not training.intersection(fold["test_unit_ids"])
            assert not tested.intersection(fold["test_unit_ids"])
            assert "unobserved" not in training
            tested.update(fold["test_unit_ids"])
            assert all(
                neighbor["unit_id"] in training
                for prediction in fold["predictions"]
                for neighbor in prediction["neighbors"]
            )
        assert protocol["masked_units"] == len(tested)
        assert len(tested) + protocol["excluded_unknown_group_units"] == 25
    json.dumps(result, allow_nan=False)


def test_group_holdout_models_and_preprocessing_use_training_values_only():
    base = [
        _row("masked", 45, 9, "held", "a1"),
        *[_row(str(i), 5 * i, i, "training", "a2") for i in range(10)],
    ]

    def fold(rows):
        return _compare(rows)["protocols"]["held_out_family"]["folds"][0]

    prediction = fold(base)["predictions"][0]
    changed = fold(
        [
            _row("masked", 1234, 9, "held", "a1"),
            _row("additional-mask", 19, 1000, "held", "a1"),
            *base[1:],
        ]
    )
    altered_prediction = next(
        case for case in changed["predictions"] if case["unit_id"] == "masked"
    )
    assert prediction["baseline"]["value"] == 22.5
    assert prediction["informative"]["value"] == 35
    assert prediction["neighbors"] == altered_prediction["neighbors"]
    assert prediction["baseline"] == altered_prediction["baseline"]
    assert prediction["informative"] == altered_prediction["informative"]
    assert altered_prediction["observed"] == 1234


def test_categorical_scores_unseen_outcome_and_keeps_unsupported_denominators():
    rows = [
        _row("novel-target", "unseen", "yes", "held"),
        _row("missing-x", "no", None, "held"),
        _row("unseen-x", "no", "unseen", "held"),
        *[_row(f"yes-{i}", True, "yes", "train") for i in range(5)],
        *[_row(f"no-{i}", 1, "no", "train") for i in range(5)],
    ]
    result = _compare(rows, target_kind="categorical", predictor_kind="categorical")
    fold = result["protocols"]["held_out_family"]["folds"][0]
    assert fold["baseline_scored_units"] == 3
    assert fold["paired_scored_units"] == 1
    assert fold["unsupported_reasons"] == {"no_comparable_predictors": 2}
    assert fold["paired_baseline"] == {"accuracy": 0, "brier_score": 1.5}
    assert fold["paired_informative"] == {"accuracy": 0, "brier_score": 2}
    assert result["protocols"]["held_out_area"]["unsupported_fold_count"] == 1


def test_empty_folds_and_invariant_predictors_are_reported():
    rows = [_row("a", 1, 2), _row("b", 1, 2), _row("c", 3, 2, "f2")]
    protocols = _compare(rows)["protocols"]
    within = protocols["within_group"]
    assert within["fold_count"] == within["unsupported_fold_count"] == 3
    assert within["baseline_scored_units"] == 2
    assert within["unsupported_reasons"] == {
        "no_comparable_predictors": 2,
        "no_training_targets": 1,
    }
    assert within["paired_baseline"] is None
    assert within["paired_informative"] is None
    assert within["baseline_on_all_supported"] == {"mae": 0}
    assert _compare([])["protocols"]["held_out_area"]["folds"] == []


def test_conflicting_duplicate_units_rejected_even_for_equal_python_values():
    with pytest.raises(ValueError, match="Conflicting inputs for target unit 'a'"):
        _compare([_row("a", True, 1), _row("a", 1, 1)], target_kind="categorical")


def test_compact_predictions_preserve_ties_and_reuse_identical_profiles(monkeypatch):
    rows = [_row(str(i), str(i % 3), bool(i % 2), f"f{i // 20}", f"a{i // 10}") for i in range(60)]
    options = {"target_kind": "categorical", "predictor_kind": "categorical"}
    detailed = _compare(rows, **options)
    nearest = masked_validation._nearest
    calls = 0

    def count_calls(*args):
        nonlocal calls
        calls += 1
        return nearest(*args)

    monkeypatch.setattr(masked_validation, "_nearest", count_calls)
    compact = _compare(rows, include_neighbors=False, **options)
    assert calls == 2 * sum(p["fold_count"] for p in compact["protocols"].values())
    for protocol in detailed["protocols"].values():
        for fold in protocol["folds"]:
            for case in fold["predictions"]:
                neighbors = case.pop("neighbors")
                assert case["neighbor_count"] == len(neighbors)
                assert case["neighbor_distance_cutoff"] == max(n["distance"] for n in neighbors)
    detailed["include_neighbors"] = False
    assert compact == detailed
    assert (
        compact["protocols"]["held_out_family"]["folds"][0]["predictions"][0]["neighbor_count"]
        == 20
    )


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), "3", False])
def test_numeric_contract_requires_finite_numbers(bad_value):
    with pytest.raises(ValueError, match="target must contain finite numbers"):
        _compare([_row("a", bad_value, 1)])
