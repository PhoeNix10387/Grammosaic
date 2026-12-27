"""Work with draw-by-observation arrays from an existing fit, in its original draw order."""

import numpy as np
from scipy.special import expit, log_expit
from scipy.stats import norm

from .measurement_values import _cluster_key, _identifier, _native


def observation_draws(values, source_keys, requested_keys):
    """Select/reorder columns. Repeated requests refer to the same saved observation."""
    values = np.asarray(values)
    index = {_cluster_key(key): i for i, key in enumerate(source_keys)}
    if values.ndim != 2 or values.shape[1] != len(source_keys) or len(index) != len(source_keys):
        raise ValueError("Draw columns require one distinct source key per observation")
    try:
        indices = [index[_cluster_key(key)] for key in requested_keys]
    except KeyError as exc:
        raise ValueError(f"Observation missing from saved draws: {exc.args[0]!r}") from exc
    return values[:, indices]


def bernoulli_probability(eta):
    """Probability of the coded event under a logit link."""
    return expit(eta)


def _ordinal_log_probabilities(eta, thresholds):
    eta = np.asarray(eta, dtype=float)
    cuts = np.asarray(thresholds, dtype=float)
    if eta.ndim != 2 or cuts.ndim not in (1, 2) or not cuts.shape[-1]:
        raise ValueError("Expected draw-by-observation predictors and ordered thresholds")
    if cuts.ndim == 2 and cuts.shape[0] != eta.shape[0]:
        raise ValueError("Threshold draws must share the original predictor draw order")
    if not np.isfinite(cuts).all() or not np.isfinite(eta).all() or np.any(np.diff(cuts) <= 0):
        raise ValueError("Predictors and increasing thresholds must be finite")
    cuts = cuts.reshape(-1, 1, cuts.shape[-1])
    z = cuts - eta[:, :, None]
    # log(F(b)-F(a)) remains finite even when both CDFs round to one.
    middle = log_expit(z[..., 1:]) + log_expit(-z[..., :-1]) + np.log(-np.expm1(-np.diff(cuts)))
    return np.concatenate((log_expit(z[..., :1]), middle, log_expit(-z[..., -1:])), axis=-1)


def ordinal_probabilities(eta, thresholds):
    """P(Y=k), lowest to highest; logit P(Y<=k) = threshold[k] - eta."""
    return np.exp(_ordinal_log_probabilities(eta, thresholds))


def _observed_predictors(eta, observed, *, categorical=False):
    eta = np.asarray(eta, dtype=float)
    y = np.asarray(observed, dtype=object if categorical else None)
    if eta.ndim != 2 or y.shape != (eta.shape[1],) or not np.isfinite(eta).all():
        raise ValueError("Each finite predictor column needs one observed outcome")
    return eta, y


def bernoulli_log_likelihood(eta, observed):
    """Log predictive mass for each binary observation in each draw."""
    eta, y = _observed_predictors(eta, observed)
    if not np.isin(y, (0, 1)).all():
        raise ValueError("Event observations must be zero or one")
    return log_expit(np.where(y == 1, eta, -eta))


def gaussian_log_likelihood(mean, observed, *, sigma):
    """Gaussian log density with fixed or draw-specific residual SD."""
    mean, y = _observed_predictors(mean, observed)
    scale = np.asarray(sigma, dtype=float)
    if scale.shape not in ((), (len(mean),)) or not np.isfinite(scale).all() or np.any(scale <= 0):
        raise ValueError("Expected positive finite residual SD, fixed or one per draw")
    if not np.isfinite(y).all():
        raise ValueError("Gaussian observations must be finite")
    return norm.logpdf(y, loc=mean, scale=scale.reshape(-1, 1))


def _ordered_levels(levels, size):
    ordered = tuple(map(_native, levels)) if levels is not None else ()
    if len(ordered) != size or len(set(map(_identifier, ordered))) != size:
        raise ValueError("Supply one distinct ordered level per response category")
    return ordered


def ordinal_log_likelihood(eta, observed, *, thresholds, levels):
    """Log predictive mass in the observed category, with explicit ordered labels."""
    eta, y = _observed_predictors(eta, observed, categorical=True)
    logs = _ordinal_log_probabilities(eta, thresholds)
    levels = _ordered_levels(levels, logs.shape[-1])
    positions = {_identifier(level): i for i, level in enumerate(levels)}
    try:
        return logs[:, np.arange(len(y)), [positions[_identifier(level)] for level in y]]
    except KeyError as exc:
        raise ValueError(f"Unmapped ordered outcome: {exc.args[0]!r}") from exc
