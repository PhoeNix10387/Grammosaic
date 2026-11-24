"""Check replicated observations with a researcher-selected scalar statistic."""

import numpy as np

from .posterior import observation_draws


def summarize_draws(draws, observed=None):
    draws = np.asarray(draws, dtype=float)
    if draws.ndim != 1 or not draws.size or not np.isfinite(draws).all():
        raise ValueError("Expected one finite statistic per replication")
    if observed is not None and not np.isfinite(observed):
        raise ValueError("Observed statistic must be finite")
    low, q1, median, q3, high = np.quantile(draws, [0.025, 0.25, 0.5, 0.75, 0.975])
    return dict(
        draws=tuple(draws.tolist()), median=float(median),
        interval50=(float(q1), float(q3)), interval=(float(low), float(high)),
        observed=observed,
        fraction_at_or_below_observed=float(np.mean(draws <= observed))
        if observed is not None else None,
        fraction_at_or_above_observed=float(np.mean(draws >= observed))
        if observed is not None else None,
    )


def check_replications(observed, replicated, replication_keys, statistic):
    """Apply statistic to observed values (keyed mapping) and each replicate in that order.

    The mapping selects the target observations. Replication rows must represent
    jointly simulated outcomes. The statistic may use aligned groups or weights.
    """
    if not observed:
        raise ValueError("The check needs at least one observed unit")
    samples = observation_draws(replicated, replication_keys, list(observed))
    actual = statistic(np.asarray(list(observed.values())))
    return summarize_draws([statistic(row) for row in samples], float(actual))
