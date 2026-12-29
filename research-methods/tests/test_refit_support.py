"""External folds, callback axes and imported score tables use the same identities."""

import math
from dataclasses import asdict, replace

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
from research_methods.holdouts import Holdout, split_records

LOO = PredictionTask("y", "coded", "society", "leave_one_out", "observed")
BLOCK = replace(LOO, holdout="leave_area_out")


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


def test_original_key_axis_preserves_training_removals_across_mapping_orders():
    outcomes = dict(AX=1, AY=1, BX=0, BZ=1, CW=0, CV=0)
    rows = [dict(id=k, area=k[0], family=k[1], y=v) for k, v in outcomes.items()]
    design = Holdout(name="new area", blocks=["area"])

    def plan(data):
        return split_records(data, unit="id", target="y", design=design, audit=["family"])

    ordinary = plan(rows)
    design.blocks.append("family")
    strict = plan(rows)
    trained = []

    def fit(x, y):
        assert x.keys() == y.keys()
        trained.append(set(y))
        return y

    first, _ = refit(outcomes, ordinary, order=outcomes, task=BLOCK)
    score, log = refit(outcomes, strict, order=reversed(outcomes), task=BLOCK, fit=fit)
    twin, _ = refit(outcomes, plan(rows[::-1]), order=outcomes, task=BLOCK)
    assert first.refit_support["design"]["blocks"] == ["area"]
    assert {f["fold"]: keys for f, keys in zip(log, trained, strict=True)} == {
        "A": {"BZ", "CW", "CV"},
        "B": {"AY", "CW", "CV"},
        "C": {"AX", "AY", "BX", "BZ"},
    }
    assert {f["fold"]: f["purged"] for f in log} == {"A": ["BX"], "B": ["AX"], "C": []}
    assert not any(f["shared"]["family"] for f in log)
    log[0]["training"].clear()
    assert score.refit_support["folds"][0]["training"]
    result = compare_scores(score, {"same": twin, "other": first})
    assert result["comparisons"]["same"]["paired_se"] is None
    assert set(result["side_by_side"]["other"]["differences"]) == {
        "information",
        "training_members",
    }
    with pytest.raises(ValueError, match="evaluation units"):
        refit(outcomes, strict, order=[*outcomes, "new"], task=BLOCK)


@pytest.mark.parametrize("local", [True, False])
def test_prediction_sees_local_peers_only_in_stratified_folds(local):
    y = dict(AX=1, AY=0, BX=1, BZ=0, CW=0, CV=1)
    rows = [dict(id=k, y=v, area=k[0]) for k, v in y.items()]

    design = (
        Holdout(name="within", within=["area"])
        if local
        else Holdout(name="transfer", blocks=["area"])
    )
    task = replace(BLOCK, holdout=design.name)
    split = split_records(rows, unit="id", target="y", design=design, audit=["area"])

    def predict(observed, x):
        seen = {k[0] for k in observed}
        assert all((k[0] in seen) == local for k in x)
        return dict.fromkeys(x, 0.5)

    scores, folds = refit(y, split, order=y, task=task, predict=predict)
    assert set(scores.index()) == set(y)
    assert sum(len(f["shared"]["area"]) for f in folds) == (6 if local else 0)


def test_no_peer_is_local_and_changes_to_training_only_responses_are_visible():
    def trial(c):
        outcomes = dict(a=0, b=0, c=c, d=None)
        rows = [
            dict(id=k, y=v, area=k, family="X" if k in "ab" else "Y") for k, v in outcomes.items()
        ]
        plan = split_records(
            rows,
            unit="id",
            target="y",
            design=Holdout(
                name="known family",
                blocks=["area"],
                within=["family"],
            ),
        )
        return refit(outcomes, plan, order=outcomes, task=BLOCK)

    scores, folds = trial(1)
    assert scores.index().keys() == {"a", "b"}
    assert scores.refit_support["training_only"] == [{"key": "c", "y": 1}]
    assert scores.refit_support["ineligible"] == [
        {"key": "c", "reason": "no_training_peer"},
        {"key": "d", "reason": "target_unobserved"},
    ]
    assert {f["fold"]: f["training"] for f in folds} == {
        "a": ["b", "c"],
        "b": ["a", "c"],
        "c": [],
    }
    alternate, _ = trial(0)
    side = compare_scores(scores, {"changed": alternate})["side_by_side"]
    assert side["changed"]["differences"] == ["observations"]


def test_wholly_unsupported_folds_retain_the_reason_and_never_call_fit():
    outcomes = dict(a=1, b=0, c=1)
    rows = [dict(id=k, y=v, family="X", area=k) for k, v in outcomes.items()]
    for within, reason in [([], "no_training"), (["family"], "no_training_peer")]:
        rows2 = [dict(r, works=["shared"]) for r in rows]
        plan = split_records(
            rows2,
            unit="id",
            target="y",
            design=Holdout(
                name="new sources",
                blocks=["area"],
                within=within,
                purge_links=["works"],
            ),
        )
        scores, folds = refit(outcomes, plan, task=BLOCK, fit=lambda *_: pytest.fail("empty fit"))
        assert not scores.points and len(folds) == 3
        for f in folds:
            assert f["status"] == reason and not f["training"]
            assert set(f["purged"]) == outcomes.keys() - {f["fold"]}
        r = compare_scores(scores, {"other": scores})
        assert r["baseline_total"] is None
        assert r["side_by_side"]["other"]["differences"] == ["no_evaluation"]


def test_saved_scores_cannot_silently_drop_weights_leakage_or_grouped_design():
    a = dict(observation_key="a", y=0, elpd_loo=-1.2)

    def read(**kw):
        return Scores.from_loo(dict(pointwise=[dict(a, **kw)]), task=LOO)

    r = compare_scores(read(training_units=3), {"a": read(weight=0.5), "b": read(training_units=4)})
    assert r["side_by_side"]["a"]["differences"] == ["weights"]
    assert r["side_by_side"]["b"]["differences"] == ["training_members"]
    with pytest.raises(ValueError, match="disjoint"):
        read(train_test_overlap=1)
    with pytest.raises(ValueError, match="weighted"):
        paired_elpd_difference([a], [dict(a, weight=0.2)], old_task=LOO, new_task=LOO)
    with pytest.raises(ValueError, match="training counts"):
        paired_elpd_difference(
            [dict(a, training_units=3)], [dict(a, training_units=4)], old_task=LOO, new_task=LOO
        )
    for incompatible in ({"test_units": 2}, {"purged_units": 1}):
        with pytest.raises(ValueError, match="actual training"):
            read(**incompatible)
        with pytest.raises(ValueError, match="actual training"):
            paired_elpd_difference([a], [dict(a, **incompatible)], old_task=LOO, new_task=LOO)
    for task in (BLOCK, asdict(BLOCK)):
        with pytest.raises(ValueError, match="grouped"):
            paired_elpd_difference([a], [a], old_task=task, new_task=task)


def test_imported_leave_one_out_keeps_real_fold_labels_and_rejects_a_shared_test_fold():
    rows = [
        dict(observation_key="a", fold="west", y=0, elpd_loo=-1),
        dict(observation_key="b", fold="east", y=1, elpd_loo=-2),
    ]
    saved = Scores.from_loo(dict(pointwise=iter(rows)), task=LOO)
    assert saved.index()["b"]["fold"] == "east"
    relabelled = [dict(row, fold=i) for i, row in enumerate(reversed(rows))]
    paired = paired_elpd_difference(rows, relabelled, old_task=LOO, new_task=LOO)
    assert paired["paired_se"] == 0

    together = [dict(row, fold="west") for row in rows]
    with pytest.raises(ValueError, match="shared test fold"):
        Scores.from_loo(dict(pointwise=together), task=LOO)
    with pytest.raises(ValueError, match="shared test fold"):
        paired_elpd_difference(together, together, old_task=LOO, new_task=LOO)


def test_leave_one_out_uses_the_eligible_sample_and_never_reintroduces_missing_targets():
    y = dict(a=0, b=1, c=None)
    split = split_records(
        [dict(unit=k, y=v) for k, v in y.items()],
        unit="unit",
        target="y",
        design=Holdout(name="observed"),
    )
    scores, steps = refit(y, split)
    assert set(scores.index()) == {"a", "b"}
    assert all(set(step["held_out"] + step["training"]) == {"a", "b"} for step in steps)
    assert scores.refit_support["ineligible"] == [dict(key="c", reason="target_unobserved")]


def test_grouped_evaluation_keeps_uncertainty_unavailable_even_with_singletons():
    score, _ = refit(dict(a=1, b=0, c=0), dict(a="east", b="west", c="south"), task=BLOCK)
    result = compare_scores(score, {"same": score})
    assert result["comparisons"]["same"]["total"] == 0
    assert result["comparisons"]["same"]["paired_se"] is None
    assert result["paired_se_assumption"] is None
