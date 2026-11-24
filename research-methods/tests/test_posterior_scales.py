import numpy as np
import pytest
from scipy.special import expit

from research_methods.comparison import paired_elpd_difference
from research_methods.posterior import (
    bernoulli_log_likelihood,
    gaussian_log_likelihood,
    observation_draws,
    ordinal_log_likelihood,
    ordinal_probabilities,
)


def test_same_draw_order_and_duplicate_requests():
    eta = np.arange(6).reshape(3, 2)
    np.testing.assert_equal(observation_draws(eta, ["b", "a"], ["a", "b", "a"]), eta[:, [1, 0, 1]])
    with pytest.raises(ValueError, match="missing"):
        observation_draws(eta, ["b", "a"], ["c"])


def test_ordinal_draw_specific_thresholds_and_stable_tail_scores():
    eta = np.array([[-1000, 0, 1000], [0, 2, 3]])
    cuts = np.array([[-1, 1], [0, 2]])
    p = ordinal_probabilities(eta, cuts)
    np.testing.assert_allclose(p.sum(axis=-1), 1)
    np.testing.assert_allclose(p[:, :, 0], expit(cuts[:, :1] - eta))
    ll = ordinal_log_likelihood(
        eta,
        ["mid", "low", "high"],
        thresholds=cuts,
        levels=["low", "mid", "high"],
    )
    assert np.isfinite(ll).all()
    np.testing.assert_allclose(np.exp(ll), p[:, [0, 1, 2], [1, 0, 2]])
    with pytest.raises(ValueError, match="increasing"):
        ordinal_probabilities(eta, [2, 1])


def test_gaussian_density_and_bernoulli_event_use_different_scales():
    eta = np.zeros((2, 2))
    ll = gaussian_log_likelihood(eta, [0.0, 1.0], sigma=[1, 2])
    np.testing.assert_allclose(ll[1, 0] - ll[0, 0], -np.log(2))
    np.testing.assert_allclose(ll[:, 1] - ll[:, 0], [-0.5, -0.125])
    np.testing.assert_allclose(
        bernoulli_log_likelihood(
            eta,
            [0, 1],
        ),
        -np.log(2),
    )


def test_continuous_scores_align_by_key_and_reject_different_tasks():
    a = [
        dict(observation_key="A", y=2.3, elpd_loo=-2),
        dict(observation_key="B", y=0.1, elpd_loo=-3),
    ]
    b = [dict(a[1], elpd_loo=-1), a[0]]
    assert paired_elpd_difference(a, b, old_task="same", new_task="same")["elpd_new_minus_old"] == 2
    with pytest.raises(ValueError, match="tasks"):
        paired_elpd_difference(a, b, old_task="leave one language", new_task="leave one family")
