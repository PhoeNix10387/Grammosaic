"""Fixed-score comparisons, explicitly trained holdouts and prediction diagnostics."""

from dataclasses import replace
from statistics import mean

import numpy as np
import pytest
from scipy.stats import norm

from research_methods.diagnostics import inclusion_outcomes, replicate, replication_checks
from research_methods.evaluation import (
    PredictionTask,
    Scores,
    compare_scores,
    refit_folds,
    regroup_scores,
)

TASK = PredictionTask("case", "count", "language", "leave_one_out", "covered languages")


def saved(values, task=TASK, pareto=(0.4, 0.2, 0.6, 0.1)):
    return Scores.from_loo(
        dict(
            pareto_k_threshold=0.7,
            pointwise=[
                dict(observation_key=k, y=i, elpd_loo=v, pareto_k=p)
                for i, (k, v, p) in enumerate(zip("abcd", values, pareto, strict=True))
            ],
        ),
        task=task,
    )


def test_only_comparable_terms_have_differences_warning_on_the_correct_side():
    a = saved([-2] * 4, pareto=(0.85, None, 0.6, 0.2))
    b = saved([-1, -1, -1, -4])
    b.points.reverse()
    c = replace(b, task=replace(TASK, scale="log count"))
    d = replace(b, points=b.points[:3])
    e = replace(b, points=[p | dict(fold="test") for p in b.points])
    r = compare_scores(a, dict(best=b, logged=c, fewer=d, held=e))
    assert set(r["comparisons"]) == {"best"}
    assert r["side_by_side"]["logged"]["differences"] == ["scale"]
    assert r["side_by_side"]["held"]["differences"] == ["fold_members"]
    pair = r["comparisons"]["best"]
    assert pair["total"] == 1
    assert pair["review"] == {"baseline": ["a", "b"], "candidate": []}
    assert pair["pointwise"][1]["baseline_support"]["diagnostic"] == "diagnostic_unavailable"
    changed = regroup_scores(pair, dict(a="X", b="X", c="X", d="Y"))
    assert changed["operation"] == "resummarize_existing_scores"
    assert changed["equal_unit_mean"] == 0.25
    assert changed["equal_group_mean"] == -0.5
    assert changed["groups"]["Y"]["paired_se"] is None
    assert changed["groups"]["X"]["members"] == ["a", "b", "c"]
    with pytest.raises(ValueError, match="distinct key"):
        replace(a, points=a.points * 2).index()


def test_group_holdout_trains_per_actual_block_with_no_outcomes_in_test_rows():
    obs = dict(a=0, b=1, c=9, d=11, e=20)
    x = {k: dict(offset=0) for k in obs}
    groups = dict(a="east", b="east", c="north", d="north", e="south")
    trained = []

    def train(X, y):
        assert X.keys() == y.keys()
        trained.append(set(X))
        return mean(y.values())

    def predict(m, rows):
        assert not set(rows) & trained[-1]
        assert all(row == {"offset": 0} for row in rows.values())
        return {k: m for k in rows}

    score, folds = refit_folds(
        x,
        obs,
        groups,
        fit=train,
        predict=predict,
        log_score=lambda m, y: norm.logpdf(y, loc=m),
        task=replace(TASK, holdout="leave_area_out"),
    )
    assert trained == [set("cde"), set("abe"), set("abcd")]
    assert len(folds) == 3 and all(not (set(f["training"]) & set(f["held_out"])) for f in folds)
    assert score.index()["d"]["prediction"] == 7
    assert score.index()["d"]["log_score"] == pytest.approx(norm.logpdf(4))
    assert not compare_scores(score, dict(a=score))["comparisons"]["a"]["review"]["baseline"]


def test_discrepancy_can_be_invisible_in_the_aggregate_and_local_to_groups():
    observed = inclusion_outcomes("abcd", "ab")
    assert replication_checks(observed, None, "abcd") == dict(
        status="no_replicates", replications=0
    )
    groups = dict(a="east", b="east", c="west", d="west")
    loc = dict(a=[1, 179.8], b=[1, -179.9], c=[60, 2], d=[61, 2])
    simulated = np.array([[0, 1, 0, 1], [1, 0, 1, 0]] * 10)
    check = replication_checks(
        observed, simulated, "dcba", groups={"area": groups}, locations=loc, neighbors=1
    )
    overall = check["overall"]
    assert overall["observed"] == overall["distribution"]["median"] == 0.5
    spread = check["groups"]["area"]["between_group_variance"]
    assert spread["observed"] == 0.25 and spread["distribution"]["median"] == 0
    spatial = check["spatial"]
    assert spatial["observed"] == 1 and spatial["distribution"]["median"] == -1
    missing = replication_checks(observed, [[0, 0, 0, 0]], "abcd", locations=loc)
    assert missing["spatial"]["undefined_draws"] == 1
    assert missing["spatial"]["distribution"] is None
    subset = replication_checks(observed, simulated, "abcd", groups={"known": dict(b="K", d="K")})
    assert subset["groups"]["known"]["between_group_variance"] is None
    assert subset["groups"]["known"]["unclassified"] == ["a", "c"]
    with pytest.raises(ValueError):
        inclusion_outcomes("abc", "ax")


def test_response_simulation_draws_observations_and_respects_ordered_labels():
    latent = np.zeros((5000, 2))
    binary = replicate(latent, family="bernoulli", seed=14)
    assert binary.shape == latent.shape and abs(binary.mean() - 0.5) < 0.02
    numeric = replicate(latent, family="gaussian", seed=14, sigma=2)
    assert abs(numeric.std() - 2) < 0.05
    ordered = replicate(
        latent,
        family="ordinal",
        seed=14,
        thresholds=[-np.log(3), np.log(3)],
        levels=["a", "b", "c"],
    )
    assert set(np.unique(ordered)) == {"a", "b", "c"}
    assert abs((ordered == "b").mean() - 0.5) < 0.02
