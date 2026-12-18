import pytest

from research_methods import imputation_validation
from research_methods.imputation import donor_distribution, fit_donor_model
from research_methods.imputation_validation import validate_imputation


def _row(unit_id, target, family, area, **predictors):
    return {
        "unit_id": unit_id,
        "target": target,
        "family": family,
        "area": area,
        "predictors": predictors,
    }


def _group(result, protocol, group):
    return next(item for item in result["protocols"][protocol]["groups"] if item["group"] == group)


def test_held_out_scores_use_the_production_donor_distribution_and_training_only(monkeypatch):
    train = [_row(f"a{i}", i, "a", "east", x=i) for i in range(8)]
    test = [
        _row("b1", 2, "b", "west", x=2.5),
        _row("b2", 30, "b", "west", x=3.25),
        _row("b3", 4, "b", "west"),
    ]
    missing = _row("b4", None, "b", "west", x=10000)
    model_options = {"target_kind": "continuous", "predictor_kinds": {"x": "numeric"}}
    model = fit_donor_model(train, **model_options)
    expected = donor_distribution(model, test[0])
    seen = []

    def capture(fitted, row):
        assert row["target"] is None
        distribution = donor_distribution(fitted, row)
        if row["unit_id"] == "b1":
            seen.append(distribution)
        return distribution

    monkeypatch.setattr(imputation_validation, "donor_distribution", capture)
    result = validate_imputation([*train, *test, missing], **model_options)
    assert seen.count(expected) == 2
    assert result["missing_target_units"] == 1
    group = _group(result, "held_out_family", "b")
    assert group["masked_units"] == group["baseline_scored_units"] == 3
    assert group["paired_scored_units"] == 1
    assert group["unsupported_units"] == 2
    assert group["unsupported_reasons"] == {
        "missing_predictor": 1,
        "outside_numeric_overlap": 1,
    }
    assert group["paired_donor"] == {"units": 1, "mae": 1, "predictive_coverage": 1}
    assert group["paired_baseline"] == group["paired_donor"]
    assert group["baseline_on_all_supported"]["predictive_coverage"] == pytest.approx(2 / 3)
    assert _group(result, "held_out_area", "west")["paired_donor"] == group["paired_donor"]


def test_categorical_reliability_and_set_coverage_distinguish_typed_categories():
    train = [
        *[_row(f"a{i}", True, "a", "east") for i in range(18)],
        _row("a18", 1, "a", "east"),
        _row("a19", "other", "a", "east"),
    ]
    test = [
        _row("b1", True, "b", "west"),
        _row("b2", 1, "b", "west"),
        _row("b3", "unseen", "b", "west"),
    ]
    result = validate_imputation([*train, *test], target_kind="binary", predictor_kinds={}, event=1)
    score = _group(result, "held_out_family", "b")["paired_donor"]
    assert score["accuracy"] == score["predictive_coverage"] == pytest.approx(1 / 3)
    assert score["brier_score"] == pytest.approx(((0.815 + 1 - 1.8) + 1.715 + 1.815) / 3)
    assert score["event_brier_score"] == pytest.approx((0.05**2 + 0.95**2 + 0.05**2) / 3)
    assert score["top_label_reliability"][0]["mean_probability"] == pytest.approx(0.9)
    assert score["top_label_reliability"][0]["observed_frequency"] == pytest.approx(1 / 3)
    assert score["event_reliability"] == [
        {
            "lower": 0,
            "upper": 0.1,
            "units": 3,
            "mean_probability": pytest.approx(0.05),
            "observed_frequency": pytest.approx(1 / 3),
        }
    ]


def test_singletons_unknown_groups_and_incompatible_holdouts_stay_in_denominators():
    rows = [
        _row("a", 0, "a", "east"),
        _row("b", 1, "b", "east"),
        _row("c", 2, None, "west"),
        _row("d", 3, "b", None),
        _row("e", None, "b", "west"),
    ]
    options = {"target_kind": "numeric", "predictor_kinds": {}, "donor_group": "family", "seed": 3}
    result = validate_imputation(rows, **options)
    assert validate_imputation(reversed(rows), **options) == result
    within = result["protocols"]["within_family"]
    assert within["known_target_units"] == 4
    assert within["excluded_unknown_group_unit_ids"] == ["c"]
    assert within["masked_units"] == within["unsupported_units"] == 3
    assert within["unsupported_fold_count"] == within["fold_count"] == 3
    assert _group(result, "within_family", "a")["unsupported_reasons"] == {"no_training_donors": 1}
    families = result["protocols"]["held_out_family"]
    assert families["paired_donor"] is families["paired_baseline"] is None
    assert families["baseline_on_all_supported"]["units"] == 3
    areas = result["protocols"]["held_out_area"]
    assert areas["excluded_unknown_group_unit_ids"] == ["d"]


def test_duplicate_original_units_are_rejected():
    row = _row("x", 1, "a", "west")
    with pytest.raises(ValueError, match="Duplicate original target unit"):
        validate_imputation([row, row], target_kind="numeric", predictor_kinds={})


def test_ranked_auxiliaries_are_selected_from_each_outer_training_fold():
    train = [_row(f"a{i}", i % 2, "a", "east", x=i % 2, z=0) for i in range(30)]
    test = [_row(f"b{i}", i % 2, "b", "west", x=0, z=i % 2) for i in range(60)]
    options = {
        "target_kind": "binary",
        "predictor_kinds": {"x": "categorical", "z": "categorical"},
        "selection": "training_ranked",
    }
    for held_out_rows in (test, [{**row, "target": 1 - row["target"]} for row in test]):
        result = validate_imputation([*train, *held_out_rows], **options)
        folds = result["protocols"]["held_out_family"]["folds"]
        assert {fold["group"]: fold["selected_predictors"] for fold in folds} == {
            "a": ["z"],
            "b": ["x"],
        }


def test_link_purge_respects_shared_work_in_all_outer_and_inner_donor_checks():
    rows = [
        dict(
            _row(str(i), i % 2, f"f{i // 6}", f"z{i % 3}", x=i % 2),
            works=[f"local{i}", f"replica{i % 12}"],
            langs=[str(i % 18)],
        )
        for i in range(24)
    ]
    rows += [
        dict(_row("unknown", 1, "f0", "z1", x=1), works=[], langs=["a"]),
        _row("missing", None, "f1", "z2", x=1),
    ]
    options = dict(
        target_kind="binary",
        predictor_kinds={"x": "categorical"},
        selection="training_ranked",
        purge_links=["works", "langs"],
    )
    result = validate_imputation(iter(rows), **options)
    assert result["known_target_units"] == 25 and result["missing_target_units"] == 1
    for name, p in result["protocols"].items():
        assert p["known_target_units"] == 25 and p["masked_units"] == 24
        assert p["unknown_links"] == {"unknown": ["works"]}
        assert p["excluded_unknown_link_units"] == 1
        for fold in p["folds"]:
            assert fold["selection"]["design"]["purge_links"] == ["works", "langs"]
            assert fold["selection"]["held_out_count"] == fold["train_units"]
            if name == "held_out_family":
                held = {int(k) for k in fold["test_unit_ids"]}
                expected = {
                    str(j)
                    for i in held
                    for j in range(24)
                    if i != j and (i % 12 == j % 12 or i % 18 == j % 18)
                }
                assert set(fold["purged_unit_ids"]) == expected
                assert fold["train_units"] == 24 - len(held) - len(expected)
    with pytest.raises(ValueError, match="respect all outer links"):
        validate_imputation(rows, **options, selection_design={"name": "unblocked", "folds": 2})
