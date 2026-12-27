"""Distinguish raw support, group support and estimable prediction directions."""

import numpy as np
import pytest

from research_methods.completion import Population
from research_methods.completion_analysis import analyze


def _population(kind, training, gaps):
    levels = [] if kind == "numeric" else [0, 1] if kind == "binary" else [0, 1, 2]
    rows = [
        dict(unit_id=str(i), target=i % len(levels) if levels else 10 - 2 * (i % 2), **row)
        for i, row in enumerate(training)
    ]
    rows.extend(dict(unit_id=key, target=None, **r) for key, r in gaps.items())
    return Population.from_rows(rows, kind=kind, levels=levels)


@pytest.mark.parametrize("kind", ["numeric", "binary", "categorical", "ordinal"])
def test_square_changes_only_at_prediction_and_is_never_implicitly_deleted(kind):
    frame = _population(
        kind, [dict(x=x) for x in (-1, -1, 1, 1)], {"mid": dict(x=0), "edge": dict(x=1)}
    )
    cfg = dict(seed=5, squares=["x"], imputations=12)
    (base,) = frame.conditional({"x": "numeric"}, **cfg)
    assert base.unsupported == {"mid": "outside_training_row_space"}
    assert all(set(r.values) == {"edge"} for r in base.repetitions)
    assert base.details["columns"] == 3 and base.details["rank"] == 2
    assert base.details["omitted_columns"] == []
    square = base.details["design_columns"][2]
    assert square["training_constant"] and not square["identified"]
    check = base.details["prediction_support"]["mid"]
    assert check["predictor_issue"] is None and check["group_issue"] is None
    assert check["row_space_residual"] == pytest.approx(1)
    assert check["outside_terms"] == [dict(column=2, label="x²", component=-1)]
    assert not base.details["prediction_support"]["edge"]["outside_terms"]
    (explicit,) = frame.conditional({"x": "numeric"}, allow_prior_extrapolation=True, **cfg)
    assert explicit.details["extrapolation"] == {"mid": "outside_training_row_space"}
    assert explicit.details["design_columns"] == base.details["design_columns"]
    assert all(set(r.values) == {"mid", "edge"} for r in explicit.repetitions)
    square_index = 2 * (len(frame.levels) - 1) if kind == "categorical" else 2
    assert np.std(np.asarray(explicit.details["parameter_draws"])[:, square_index]) > 0
    if frame.levels:
        assert all(r.values["mid"] in frame.levels for r in explicit.repetitions)
    options = dict(estimand="mean", event=1 if frame.levels else None)
    assert analyze(base, **options).summary["status"] == "unsupported"
    assert analyze(base, allow_partial=True, **options).summary["restricted_support"]


def test_gaussian_prediction_propagates_the_unchanged_curvature_prior():
    frame = _population("numeric", [dict(x=x) for x in (-1, -1, 1, 1)], {"new": dict(x=0)})
    cfg = dict(seed=145, imputations=25000)
    (simple,) = frame.conditional({"x": "numeric"}, **cfg)
    (curved,) = frame.conditional(
        {"x": "numeric"}, squares=["x"], allow_prior_extrapolation=True, **cfg
    )
    # The centered square is zero on training rows and -1 at prediction.
    # Posterior E[sigma^2] is 1. The independent prior adds exactly 1.5^2.
    for s, extra in [(simple, 0), (curved, 1.5**2)]:
        draws = [r.values["new"] for r in s.repetitions]
        assert np.mean(draws) == pytest.approx(9, abs=0.04)
        assert np.var(draws) == pytest.approx(1 + 1 / (4 + 1 / 1.5**2) + extra, rel=0.05)


@pytest.mark.parametrize("kind", ["numeric", "binary", "categorical", "ordinal"])
def test_confounded_group_and_fixed_effect_require_two_explicit_choices(kind):
    training = [dict(g="A", x=0), dict(g="B", x=1)] * 2
    gaps = {"cross": dict(g="A", x=1), "known": dict(g="B", x=1), "new": dict(g="C", x=1)}
    frame = _population(kind, training, gaps)

    def fit(**kw):
        return frame.conditional({"x": "numeric"}, groups={"g": 1.5}, seed=9, **kw)[0]

    base = fit()
    assert base.unsupported == {"cross": "outside_group_hull", "new": "no_observed_group"}
    assert base.details["rank"] == 2 and base.details["columns"] == 4
    assert base.completed_keys == ("known",)
    check = base.details["prediction_support"]["cross"]
    assert check["predictor_issue"] is None and check["group_issue"] == "outside_group_hull"
    assert check["row_space_residual"] == pytest.approx(np.sqrt(4 / 3))
    assert {t["label"] for t in check["outside_terms"]} == {"x", "g['A']", "g['B']"}
    assert fit(support="marginal").unsupported["cross"] == "outside_training_row_space"
    assert fit(allow_prior_extrapolation=True).unsupported == base.unsupported
    inferred = fit(support="marginal", allow_prior_extrapolation=True)
    assert inferred.unsupported == {"new": "no_observed_group"}
    assert inferred.details["extrapolation"] == {"cross": "outside_group_hull"}
    assert all(set(r.values) == {"cross", "known"} for r in inferred.repetitions)


def test_new_group_profile_can_be_estimable_and_interpolation_need_not_match_an_observed_row():
    training = [dict(g=g, h=h, x=x) for g, h in ("Aa", "Ba", "Bb") for x in (0, 2)]
    gaps = {"inside": dict(g="A", h="a", x=1), "new_pair": dict(g="A", h="b", x=1)}
    frame = _population("numeric", training, gaps)
    cfg = dict(predictors={"x": "numeric"}, groups={"g": 1.5, "h": 1}, seed=4)
    (base,) = frame.conditional(**cfg)
    assert base.completed_keys == ("inside",)
    assert base.unsupported == {"new_pair": "unseen_group_combination"}
    (borrowed,) = frame.conditional(**cfg, support="marginal")
    assert borrowed.details["extrapolation"] == base.unsupported
    assert not borrowed.details["prediction_support"]["new_pair"]["outside_terms"]
    assert borrowed.completed_keys == ("inside", "new_pair")
    assert borrowed.details["rank"] < borrowed.details["columns"]


def test_interaction_in_a_numeric_hull_and_redundant_columns_are_distinguished():
    training = [dict(x=x, y=y, c=0.1) for x, y in [(0, 1), (0, -1), (1, 0), (-1, 0)]]
    gaps = {"gap": dict(x=0.25, y=0.25, c=0.1)}
    cfg = dict(
        predictors={"x": "numeric", "y": "numeric", "c": "numeric"},
        seed=3,
        interactions=[("x", "y"), ("c", "x")],
        squares=["c"],
    )
    for rows in (training, training[::-1]):
        (result,) = _population("numeric", rows, gaps).conditional(**cfg)
        check = result.details["prediction_support"]["gap"]
        assert check["predictor_issue"] is None
        assert [t["label"] for t in check["outside_terms"]] == ["x × y"]
        assert result.unsupported == {"gap": "outside_training_row_space"}
        assert {c["label"] for c in result.details["omitted_columns"]} == {"c", "c²", "c × x"}


def test_a_varying_square_can_be_aliased_with_another_predictor():
    rows = [dict(x=x, y=x * x) for x in (-1, 0, 1)] * 2
    frame = _population("numeric", rows, {"gap": dict(x=0, y=1)})
    (result,) = frame.conditional({"x": "numeric", "y": "numeric"}, squares=["x"], seed=2)
    check = result.details["prediction_support"]["gap"]
    assert check["predictor_issue"] is None
    assert {term["label"] for term in check["outside_terms"]} == {"x²", "y"}
    assert result.unsupported == {"gap": "outside_training_row_space"}


def test_prior_extrapolation_requires_a_boolean():
    frame = _population("numeric", [{}, {}], {"gap": {}})
    with pytest.raises(ValueError, match="boolean"):
        frame.conditional({}, seed=3, allow_prior_extrapolation="false")


def test_training_zero_has_no_projection_uncertainty_even_for_a_tiny_change():
    gap = dict(x=np.nextafter(-1.0, 0.0))
    for xs in [(-1, -1, 1, 1), (1, 1, -1, -1)]:
        frame = _population("numeric", [dict(x=x) for x in xs], {"new": gap})
        (result,) = frame.conditional({"x": "numeric"}, squares=["x"], seed=18)
        assert result.unsupported == {"new": "outside_training_row_space"}
        assert [
            t["label"] for t in result.details["prediction_support"]["new"]["outside_terms"]
        ] == ["x²"]
