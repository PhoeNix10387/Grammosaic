from collections import Counter
from statistics import mean

import pytest

from research_methods.imputation import donor_distribution, fit_donor_model, multiple_imputation


def _row(key, target, *, x=None, family=None, area=None):
    return {
        "unit_id": key,
        "target": target,
        "predictors": {"x": x},
        "family": family,
        "area": area,
    }


def test_numeric_overlap_and_training_identity():
    training = [_row(str(i), value, x=i) for i, value in enumerate([4, 9, 2, 3])]
    model = fit_donor_model(training, target_kind="numeric", predictor_kinds={"x": "numeric"})
    held_out = donor_distribution(model, _row("held", "ignored", x=0.5))
    assert held_out == {
        "status": "supported",
        "reason": None,
        "donors": [
            {"unit_id": "0", "value": 4.0, "probability": 0.5},
            {"unit_id": "1", "value": 9.0, "probability": 0.5},
        ],
    }
    assert donor_distribution(model, _row("held", None, x=1.5))["reason"] == (
        "outside_numeric_overlap"
    )
    assert donor_distribution(model, _row("0", None, x=0.5))["reason"] == (
        "target_already_in_training"
    )


def test_retains_scope_and_draw_identity_and_applies_shift_only_to_missing():
    rows = [
        _row("a", 2, x="known"),
        _row("b", 6, x="known"),
        _row("c", None, x="known"),
        _row("d", None, x="unseen"),
        _row("e", None),
    ]
    options = {"target_kind": "numeric", "predictor_kinds": {"x": "categorical"}, "seed": 921}
    result = multiple_imputation(rows, **options, sensitivity_shift=3)
    assert result == multiple_imputation(reversed(rows), **options, sensitivity_shift=3)
    baseline, shifted = result["scenarios"]
    assert result["support"]["unsupported_missing"] == [
        {"unit_id": "d", "reason": "insufficient_cell_donors"},
        {"unit_id": "e", "reason": "missing_predictor"},
    ]
    assert result["support"]["eligible_unit_count"] == 5
    assert result["support"]["supported_unit_count"] == 3
    assert result["complete_case"]["estimate"] == 4
    assert (
        baseline["scenario_id"]
        == multiple_imputation(rows, **options)["scenarios"][0]["scenario_id"]
    )
    assert shifted["pooled"]["estimate"] - baseline["pooled"]["estimate"] == pytest.approx(1)
    for raw, modified in zip(baseline["datasets"], shifted["datasets"], strict=True):
        assert raw["dataset_id"] != modified["dataset_id"]
        assert raw["draws"][0]["unit_id"] == modified["draws"][0]["unit_id"] == "c"
        assert raw["draws"][0]["donor_unit_id"] == modified["draws"][0]["donor_unit_id"]
        assert modified["draws"][0]["value"] == raw["draws"][0]["value"] + 3
    pooled = baseline["pooled"]
    assert pooled["between_variance"] > 0
    assert pooled["total_variance"] == pytest.approx(
        pooled["within_variance"] + (1 + 1 / 30) * pooled["between_variance"]
    )


def test_shared_donor_probability_and_type_sensitive_event_tilt():
    rows = [_row("a", True), _row("b", 1), _row("c", None), _row("d", None)]
    result = multiple_imputation(
        rows,
        target_kind="ordinal",
        predictor_kinds={},
        event=True,
        imputations=2600,
        seed=578,
        sensitivity_log_odds=2,
    )
    baseline, tilted = result["scenarios"]
    pairs = Counter(
        sum(draw["value"] is True for draw in sample["draws"]) for sample in baseline["datasets"]
    )
    # With a shared Beta(1, 1) event probability, K out of 2 is uniform on 0, 1, 2.
    assert all(pairs[key] / 2600 == pytest.approx(1 / 3, abs=0.035) for key in range(3))
    assert result["complete_case"]["estimate"] == 0.5
    assert mean(sample["estimate"] for sample in tilted["datasets"]) > 0.6


def test_cluster_uncertainty_matches_cluster_scores_and_fails_closed():
    rows = [
        _row("a", 1, family="A", area="north"),
        _row("b", 3, family="A", area="south"),
        _row("c", 7, family="B", area="north"),
        _row("d", 9, family="B", area="south"),
        _row("missing", None, family="B", area="south"),
    ]
    options = {"target_kind": "numeric", "predictor_kinds": {}, "imputations": 3}
    valid = multiple_imputation(rows, **options, variance_cluster="family")
    assert valid["complete_case"]["estimate"] == 5
    assert valid["complete_case"]["within_variance"] == pytest.approx(9)
    assert valid["complete_case"]["independent_cluster_count"] == 2
    crossed = multiple_imputation(rows, **options, variance_cluster="family_area")
    assert crossed["complete_case"]["uncertainty_status"] == "insufficient_clusters"
    assert crossed["scenarios"][0]["pooled"]["estimate"] is not None
    assert crossed["scenarios"][0]["pooled"]["interval"] is None


def test_group_donor_sparse_cells_are_not_backfilled():
    rows = [_row("a", "yes", family="A"), _row("b", "no", family="B"), _row("c", None, family="A")]
    result = multiple_imputation(
        rows,
        target_kind="binary",
        predictor_kinds={},
        donor_group="family",
        event="yes",
        imputations=3,
    )
    assert result["support"]["unsupported_missing"] == [
        {"unit_id": "c", "reason": "insufficient_cell_donors"}
    ]
    assert result["support"]["same_units_as_complete_case"] is True
    assert result["status"] == "no_supported_missing"
    assert result["scenarios"] == []


def test_duplicate_keys_and_unsupported_empty_observations():
    with pytest.raises(ValueError, match="Duplicate original target unit"):
        fit_donor_model([_row("a", None)] * 2, target_kind="numeric", predictor_kinds={})
    result = multiple_imputation(
        [_row("a", None)],
        target_kind="numeric",
        predictor_kinds={},
        imputations=3,
    )
    assert result["support"]["unsupported_missing"] == [
        {"unit_id": "a", "reason": "no_training_donors"}
    ]
    assert result["complete_case"]["estimate"] is None
    assert result["scenarios"] == []


def test_joint_overlap_rejects_extrapolation_inside_marginal_ranges():
    def row(name, value, x, y):
        return {"unit_id": name, "target": value, "predictors": {"x": x, "y": y}}

    model = fit_donor_model(
        [
            row("a", 0, 0, 0),
            row("b", 10, 1, 1),
            row("c", 20, 2, 2),
            row("d", 30, 3, 3),
        ],
        target_kind="numeric",
        predictor_kinds={"x": "numeric", "y": "numeric"},
    )
    assert donor_distribution(model, row("inside", None, 0.5, 0.5))["status"] == "supported"
    assert donor_distribution(model, row("outside", None, 0.5, 0.7))["reason"] == (
        "outside_joint_numeric_overlap"
    )


def test_training_ranked_prefers_informative_predictor_and_audits_support():
    rows = [
        {
            "unit_id": str(index),
            "target": index % 2,
            "predictors": {"good": index % 2, "noise": index % 3, "unique": index},
        }
        for index in range(50)
    ]
    candidates = dict.fromkeys(("unique", "noise", "good"), "categorical")
    options = {
        "target_kind": "numeric",
        "predictor_kinds": candidates,
        "selection": "training_ranked",
    }
    model = fit_donor_model(rows, **options)
    assert model.predictor_kinds == (("good", "categorical"),)
    assert model.selection["selected_predictors"] == ["good"]
    assert model.selection["held_out_count"] == 10
    scores = {row["predictor"]: row for row in model.selection["candidate_scores"]}
    assert scores["good"]["loss"] == 0
    assert scores["unique"]["loss"] is None  # an unsupported candidate made no forecast
    assert scores["unique"]["supported_count"] == 0
    result = multiple_imputation(
        [*rows, {"unit_id": "new", "predictors": {"good": 1}}],
        **options,
    )
    assert result["selection"] == model.selection
    assert result["status"] == "imputed"


def test_extreme_odds_tilt_is_finite_and_audits_when_event_can_move():
    result = multiple_imputation(
        [
            _row("a", "yes", x="vary"),
            _row("b", "no", x="vary"),
            _row("c", "no", x="fixed"),
            _row("d", "no", x="fixed"),
            _row("vary", None, x="vary"),
            _row("fixed", None, x="fixed"),
        ],
        target_kind="categorical",
        predictor_kinds={"x": "categorical"},
        event="yes",
        sensitivity_log_odds=1e308,
        imputations=3,
    )
    assert result["support"]["missing_with_both_event_states_unit_ids"] == ["vary"]
    assert all(
        [draw["value"] for draw in dataset["draws"]] == ["no", "yes"]
        for dataset in result["scenarios"][1]["datasets"]
    )


def test_ranked_inner_folds_remove_duplicate_sources_and_never_inspect_recipients():
    from research_methods.holdouts import Holdout

    rows = [
        dict(
            unit_id=str(i),
            target=i % 2,
            family=f"f{i // 4}",
            refs=[f"work-{i}", f"duplicate-{i % 8}"],
            predictors=dict(base=1, related=i % 2, rare=99 if i == 5 else i % 2),
        )
        for i in range(16)
    ]
    options = dict(
        target_kind="numeric",
        predictor_kinds=dict.fromkeys(("base", "rare", "related"), "categorical"),
        required_predictors=["base"],
        selection="training_ranked",
        selection_design=Holdout(name="family", blocks=["family"], purge_links=["refs"]),
    )
    selected = fit_donor_model(rows, **options).selection
    assert selected["folds"] == [dict(train=8, held_out=4, purged=4)] * 4
    assert selected["baseline_supported_count"] == 16 and selected["baseline_loss"] == 0.5
    assert selected["selected_predictors"] == ["base", "related"]
    rare, signal = selected["candidate_scores"]
    assert signal["loss"] == signal["paired_loss"] == 0
    assert rare["supported_count"] == 15 and rare["loss"] is None
    assert rare["paired_loss"] == 0 and rare["paired_baseline"] == pytest.approx(7 / 15)
    recipient = dict(unit_id="unobserved", predictors=dict(base=1, related=0, rare=100))
    assert fit_donor_model([recipient, *reversed(rows)], **options).selection == selected
    assert multiple_imputation([*rows, recipient], **options)["selection"] == selected
    with pytest.raises(ValueError, match="inner holdout"):
        fit_donor_model(rows, **(options | {"selection": "prespecified"}))


def test_ranked_inner_folds_require_training_support_and_fit_numeric_hulls_locally():
    rows = [
        dict(
            unit_id=str(i),
            target=i,
            family=f"group-{i // 4}",
            refs=[f"src-{i}"],
            predictors=dict(ordered=i),
        )
        for i in range(12)
    ]
    options = dict(
        target_kind="numeric",
        predictor_kinds={"ordered": "numeric"},
        selection="training_ranked",
        selection_design=dict(name="family", blocks=["family"], purge_links=["refs"]),
    )
    selected = fit_donor_model(rows, **options).selection
    assert selected["held_out_count"] == 12
    assert selected["candidate_scores"][0]["supported_count"] <= 4
    assert selected["selected_predictors"] == []
    # No baseline predictions are possible when every label comes from one book.
    stranded = fit_donor_model([r | dict(refs=["single"]) for r in rows], **options).selection
    assert stranded["baseline_supported_count"] == 0
    assert stranded["baseline_loss"] is None and stranded["selected_predictors"] == []
