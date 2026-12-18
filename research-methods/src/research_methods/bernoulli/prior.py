"""Evaluate a single Gaussian prior on a logit scale."""

import math


def prior_probability_summary(mean: float, variance: float):
    """Exact one-point Gaussian-logit prior facts, not fitted probabilities or calibration."""
    if not math.isfinite(mean) or not math.isfinite(variance) or variance < 0:
        raise ValueError("Finite mean and nonnegative prior variance required")

    def logistic(value):
        if value >= 0:
            return 1 / (1 + math.exp(-value))
        exp_value = math.exp(value)
        return exp_value / (1 + exp_value)

    sd = math.sqrt(variance)
    if sd:
        cutoff = math.log(99)
        extreme = (
            math.erfc((cutoff + mean) / (math.sqrt(2) * sd))
            + math.erfc((cutoff - mean) / (math.sqrt(2) * sd))
        ) / 2
    else:
        extreme = float(logistic(mean) < 0.01 or logistic(mean) > 0.99)
    return dict(
        log_odds_mean=mean,
        log_odds_variance=variance,
        probability_q025=logistic(mean - 1.959963984540054 * sd),
        probability_median=logistic(mean),
        probability_q975=logistic(mean + 1.959963984540054 * sd),
        probability_outside_001_099=extreme,
        scope="conditional_one_point_gaussian_prior",
        fitted=False,
    )
