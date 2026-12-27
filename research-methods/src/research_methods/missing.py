"""Describe observed support and pool a shared estimand across multiple imputations."""

from math import inf, isfinite
from statistics import mean, variance

import numpy as np
from scipy.stats import t


def auxiliary_coverage(observed_target, eligible_missing_target, observed_by_auxiliary):
    """Count usable auxiliary units in two disjoint target populations.

    Inputs contain already aligned unit keys at the analysis grain. Repeated keys
    count once. Units outside the two target populations do not contribute.
    """
    observed = set(observed_target)
    missing = set(eligible_missing_target)
    if observed & missing:
        raise ValueError("A target unit cannot be both observed and eligible missing")
    by_auxiliary = {}
    for name, keys in observed_by_auxiliary.items():
        available = set(keys)
        by_auxiliary[name] = {
            "with_observed_target": len(observed & available),
            "with_missing_target": len(missing & available),
        }
    return {
        "observed_target_units": len(observed),
        "eligible_missing_target_units": len(missing),
        "by_auxiliary": by_auxiliary,
    }


def pool_scalar_estimates(estimates, variances, *, estimand, complete_df=inf, mass=0.95):
    """Rubin total variance and Barnard–Rubin finite-sample degrees of freedom.

    estimand names the actual target, population, units and contrast. Inputs must
    be on a common approximately normal analysis scale (e.g. log odds, not OR).
    complete_df is the complete-data residual degrees of freedom; infinity uses
    Rubin's large-complete-sample reference. This is not a posterior-draw merger.
    PCA axes must be aligned and given a defensible common target separately.
    """
    q, u = np.asarray(estimates, dtype=float), np.asarray(variances, dtype=float)
    if q.ndim != 1 or len(q) < 2 or u.shape != q.shape:
        raise ValueError("At least two paired estimates and variances are required")
    if not np.isfinite(q).all() or not np.isfinite(u).all() or np.any(u <= 0):
        raise ValueError("Estimates must be finite and complete-data variances positive")
    if not isinstance(estimand, str) or not estimand.strip():
        raise ValueError("Name the common estimand, population, units and contrast")
    if not 0 < mass < 1 or not (complete_df == inf or isfinite(complete_df) and complete_df > 0):
        raise ValueError("Invalid interval mass or complete-data degrees of freedom")
    m = len(q)
    # Equal estimates have zero between-set variation even if a naive sum drifts.
    within = mean(u.tolist())
    between = variance(q.tolist())
    total = within + (1 + 1 / m) * between
    missing_variance_share = (1 + 1 / m) * between / total
    inverse_df = missing_variance_share**2 / (m - 1)
    if complete_df != inf:
        # Use within / total directly. 1 - missing_variance_share loses small positive values.
        inverse_df += (complete_df + 3) / (complete_df + 1) / complete_df * (total / within)
    df = 1 / inverse_df if inverse_df else inf
    estimate, se = mean(q.tolist()), float(np.sqrt(total))
    half_width = float(t.ppf((1 + mass) / 2, df)) * se
    return {
        "estimand": estimand,
        "imputations": m,
        "estimate": estimate,
        "within_variance": within,
        "between_variance": between,
        "total_variance": total,
        "standard_error": se,
        "degrees_of_freedom": None if df == inf else df,
        "complete_degrees_of_freedom": None if complete_df == inf else complete_df,
        "interval_mass": mass,
        "interval": [estimate - half_width, estimate + half_width],
        "interval_kind": "Rubin_t_confidence_interval",
        "missing_variance_share": missing_variance_share,
        "assumptions": (
            "Proper compatible imputations; common estimand and scale; complete-data "
            "variance includes its analysis dependence structure."
        ),
    }


def compare_complete_and_imputed(complete_estimate, complete_variance, pooled, *, same_target):
    """Report a sensitivity difference without treating correlated fits as independent."""
    if not isfinite(complete_estimate) or not isfinite(complete_variance) or complete_variance <= 0:
        raise ValueError("Complete-case estimate and positive variance are required")
    if type(same_target) is not bool:
        raise ValueError("State whether both analyses address the same target population")
    return {
        "complete_case": {"estimate": complete_estimate, "standard_error": complete_variance**0.5},
        "multiple_imputation": pooled,
        "point_difference": pooled["estimate"] - complete_estimate,
        "same_target": same_target,
        "interpretation": (
            "Sensitivity contrast; changing support or missingness assumptions may change "
            "the target. No independent-fit difference interval is calculated."
        ),
    }
