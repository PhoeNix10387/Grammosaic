from functools import partial

import pytest

from research_methods.comparison import paired_elpd_difference as compare
from research_methods.comparison import same_observations

paired_elpd_difference = partial(
    compare,
    old_task="event",
    new_task="event",
    key="language_object_key",
    observation_unit="language",
)


def test_paired_scores_align_identity_and_keep_bad_diagnostics():
    old = [
        dict(language_object_key=k, y=y, elpd_loo=v, pareto_k=0.1)
        for k, y, v in [("a", 0, -3.0), ("b", 1, -5.0)]
    ]
    new = [
        dict(language_object_key="b", y=1, elpd_loo=-2.0, pareto_k=None),
        dict(language_object_key="a", y=0, elpd_loo=-4.0, pareto_k=1.1),
    ]
    result = paired_elpd_difference(old, new)
    assert result["score_semantics"] == {
        "unit": "log_predictive_density",
        "aggregation": "sum",
        "observation_unit": "language",
        "observations": 2,
        "direction": "new_minus_old",
        "uncertainty": "paired_standard_error_of_sum",
    }
    assert result["elpd_new_minus_old"] == 2
    assert result["paired_se"] == pytest.approx(4)
    assert result["pointwise"][0]["new_pareto_k"] == 1.1
    assert result["pointwise"][1]["new_pareto_k"] is None
    assert paired_elpd_difference(old[:1], new[1:])["paired_se"] is None
    with pytest.raises(ValueError, match="one contribution"):
        paired_elpd_difference(old + old, new)
    new[0]["y"] = 0
    with pytest.raises(ValueError, match="outcome"):
        paired_elpd_difference(old, new)


def test_observation_support_keeps_weights_and_source_identity():
    rows = [
        dict(language="a", society="s1", y=0, weight=0.5),
        dict(language="a", society="s2", y=0, weight=0.5),
    ]
    assert same_observations(rows, rows[::-1])
    assert not same_observations(rows, [dict(rows[0], weight=1.0)])


def test_loo_unit_follows_task_and_rejects_relabeling():
    from research_methods.evaluation import PredictionTask

    points = [dict(observation_key="s", y=1, elpd_loo=-1)]
    task = PredictionTask("y", "binary", "society", "leave_one_out", "eligible")
    for identity in (task, vars(task)):
        paired = partial(compare, points, points, old_task=identity, new_task=identity)
        assert paired()["score_semantics"]["observation_unit"] == "society"
        with pytest.raises(ValueError, match="unit"):
            paired(observation_unit="language")
