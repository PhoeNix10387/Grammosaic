"""External folds, callback axes and imported score tables use the same identities."""

import math
from dataclasses import replace

import numpy as np
import pytest

from research_methods.comparison import paired_elpd_difference
from research_methods.evaluation import (
    PredictionTask,
    Scores,
    compare_scores,
    refit_folds,
    regroup_scores,
)

LOO = PredictionTask("y", "coded", "society", "leave_one_out", "observed")


def refit(outcomes, folds, *, order="abc", task=LOO, **overrides):
    callbacks = dict(
        fit=lambda x, y: y,
        predict=lambda model, rows: {k: model.get(k, 0.5) for k in rows},
        log_score=lambda p, y: math.log(p if y else 1 - p),
    )
    return refit_folds(
        dict.fromkeys(order, 0), outcomes, folds, task=task, **(callbacks | overrides)
    )


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        "",
        "  ",
        math.nan,
        np.float32("nan"),
        math.inf,
        np.datetime64("NaT", "D"),
        (),
        ("region", float("nan")),
        ("cluster", " "),
        [1],
    ],
)
@pytest.mark.parametrize("field", ["key", "fold", "y"])
def test_invalid_labels_never_reach_training_or_saved_scores(field, invalid):
    record = dict(key="b", y=1, fold=2, log_score=-0.1)
    record[field] = invalid
    with pytest.raises(ValueError):
        Scores(LOO, [record], "import")
    if field == "key" and isinstance(invalid, list):
        return
    keys = ["a", record["key"], "c"]
    with pytest.raises(ValueError):
        refit(
            dict(zip(keys, [0, record["y"], 1], strict=True)),
            dict(zip(keys, [1, record["fold"], 3], strict=True)),
            order=keys,
            fit=lambda *_: pytest.fail("invalid record reached the training procedure"),
        )


def test_imported_nan_folds_and_edited_saved_scores_are_rejected_before_use():
    table = np.genfromtxt(["1,", "0,1", "1,"], delimiter=",")
    folds = dict(zip("abc", table[:, 1], strict=True))
    with pytest.raises(ValueError, match="fold"):
        refit(dict(a=1, b=0, c=1), folds, fit=lambda *_: pytest.fail("reached fit"))
    saved = Scores(LOO, [dict(key="a", y=0, fold=1, log_score=-1)], "import")
    saved.points[0]["fold"] = math.nan
    with pytest.raises(ValueError, match="fold"):
        compare_scores(saved, {})
    with pytest.raises(ValueError, match="response"):
        Scores.from_loo(
            dict(pointwise=[dict(observation_key="a", y=math.nan, elpd_loo=0)]), task=LOO
        )


@pytest.mark.parametrize("order", ["abc", "cab"])
def test_one_test_per_unit_and_no_label_in_training_even_for_numeric_fold_aliases(order):
    observed = dict(a=1, b=0, c=1)
    labels = dict(a=1, b=np.bool_(True), c=1.0)
    fitted = []

    def remember(features, y):
        assert features.keys() == y.keys() and len(y) == 2
        fitted.append(set(y))
        return y

    scores, partitions = refit(observed, labels, order=order, fit=remember)
    assert len(fitted) == len(partitions) == 3
    for fold, trained in zip(partitions, fitted, strict=True):
        assert set(fold["training"]) == trained == observed.keys() - set(fold["held_out"])
        (key,) = fold["held_out"]
        assert scores.index()[key]["log_score"] == pytest.approx(-math.log(2))
        assert scores.index()[key]["fold"] is labels[key]
    assert sorted(k for fold in partitions for k in fold["held_out"]) == list("abc")


def test_grouped_folds_keep_typed_blocks_and_allow_relabelling_without_refits():
    task = replace(LOO, holdout="block")
    observed = dict(a=1, b=0, c=1)
    baseline, parts = refit(
        observed, dict(a=("x", 1), b=("x", np.int64(1)), c=("x", True)), task=task
    )
    assert [p["held_out"] for p in parts] == [["a", "b"], ["c"]]
    alternate, _ = refit(observed, dict(a=1, b=1, c=2), task=task, order="cab")
    other, _ = refit(observed, dict(a=1, b=True, c=1), task=task)
    checked = compare_scores(baseline, dict(renamed=alternate, changed=other))
    assert checked["comparisons"]["renamed"]["total"] == 0
    assert checked["side_by_side"]["changed"]["differences"] == ["fold_members"]
    groups = dict(a=0, b=1, c=0, unscored=None)
    assert regroup_scores(checked["comparisons"]["renamed"], groups)["equal_group_mean"] == 0
    for groups in [dict(a=0, b=None, c=0), dict(a=0, b=np.nan, c=0), dict(a=1, b=True, c="a")]:
        with pytest.raises(ValueError):
            regroup_scores(checked["comparisons"]["renamed"], groups)


def test_typed_units_and_responses_align_across_callbacks_and_both_score_adapters():
    with pytest.raises(ValueError, match="evaluation units"):
        refit({True: 1, 2: 0}, {1: "a", 2: "b"}, order=[1, 2])
    with pytest.raises(ValueError, match="Predictions"):
        refit({1: 1, 2: 0}, {1: "a", 2: "b"}, order=[1, 2], predict=lambda *_: {True: 1})
    a = dict(observation_key=1, y=0, elpd_loo=-1)
    old = Scores.from_loo(dict(pointwise=[a]), task=LOO)
    for b, mismatch in [
        (dict(a, observation_key=True), "members"),
        (dict(a, y=0.0), "observations"),
    ]:
        new = Scores.from_loo(dict(pointwise=[b]), task=LOO)
        assert compare_scores(old, {"b": new})["side_by_side"]["b"]["differences"] == [mismatch]
        with pytest.raises(ValueError):
            paired_elpd_difference([a], [b], old_task=LOO, new_task=LOO)
    for b in [dict(a, observation_key=np.nan), dict(a, y=np.nan)]:
        with pytest.raises(ValueError):
            paired_elpd_difference([a], [b], old_task=LOO, new_task=LOO)
    typed = dict(a, observation_key=np.int64(1), y=np.int32(0))
    assert (
        paired_elpd_difference([a], [typed], old_task=LOO, new_task=LOO)["elpd_new_minus_old"] == 0
    )
