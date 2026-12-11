import numpy as np
import pytest
from scipy.stats import t

from research_methods.missing import (
    auxiliary_coverage,
    compare_complete_and_imputed,
    pool_scalar_estimates,
)


def test_auxiliary_coverage_uses_separate_target_denominators_and_unique_units():
    summary = auxiliary_coverage(
        ["a", "b", "c"], ["d", "e"],
        {"first": ["a", "b", "d", "d", "out_of_scope"], "second": ["c", "e"], "empty": []},
    )
    assert summary == {
        "observed_target_units": 3, "eligible_missing_target_units": 2,
        "by_auxiliary": {
            "first": {"with_observed_target": 2, "with_missing_target": 1},
            "second": {"with_observed_target": 1, "with_missing_target": 1},
            "empty": {"with_observed_target": 0, "with_missing_target": 0},
        },
    }
    assert auxiliary_coverage([], [], {"none": []})["eligible_missing_target_units"] == 0
    with pytest.raises(ValueError, match="both observed"):
        auxiliary_coverage(["a"], ["a"], {})


def test_rubin_variance_preserves_between_imputation_uncertainty():
    result = pool_scalar_estimates(
        [1.0, 2.0, 3.0], [4.0, 4.0, 4.0], estimand="Mean X in population P"
    )
    assert result["estimate"] == 2
    assert result["between_variance"] == 1
    assert result["total_variance"] == pytest.approx(16 / 3)
    assert result["degrees_of_freedom"] == pytest.approx(32)
    assert result["interval"][1] == pytest.approx(2 + t.ppf(0.975, 32) * np.sqrt(16 / 3))
    assert result["standard_error"] > 2


def test_finite_complete_data_df_and_degenerate_between_variation():
    result = pool_scalar_estimates(
        [2.0, 2.0, 2.0], [4.0, 4.0, 4.0], estimand="Mean X", complete_df=19
    )
    assert result["total_variance"] == 4
    assert result["degrees_of_freedom"] == pytest.approx(19 * 20 / 22)
    assert (
        pool_scalar_estimates([2.0, 2.0], [4.0, 4.0], estimand="Mean X")["degrees_of_freedom"]
        is None
    )


def test_synthetic_missing_covariate_recipe_keeps_completed_datasets_separate():
    # A proper normal regression imputation for X given a fully observed auxiliary
    # variable, then complete-data mean/variance on each completed dataset.
    rng = np.random.default_rng(104)
    z = rng.normal(size=160)
    x = 0.7 + 1.4 * z + rng.normal(size=160)
    observed = rng.uniform(size=160) > 0.35
    design = np.column_stack([np.ones(observed.sum()), z[observed]])
    covariance = np.linalg.inv(design.T @ design)
    beta = covariance @ design.T @ x[observed]
    residual = x[observed] - design @ beta
    df = observed.sum() - 2
    completed, estimates, variances = [], [], []
    for _ in range(30):
        sigma2 = (residual @ residual) / rng.chisquare(df)
        draw = rng.multivariate_normal(beta, sigma2 * covariance)
        values = x.copy()
        values[~observed] = (
            draw[0]
            + draw[1] * z[~observed]
            + rng.normal(scale=np.sqrt(sigma2), size=(~observed).sum())
        )
        completed.append(values)
        estimates.append(values.mean())
        variances.append(values.var(ddof=1) / len(values))
    result = pool_scalar_estimates(
        estimates,
        variances,
        estimand="Mean X in the original 160-object population",
        complete_df=159,
    )
    comparison = compare_complete_and_imputed(
        float(x[observed].mean()),
        float(x[observed].var(ddof=1) / observed.sum()),
        result,
        same_target=True,
    )
    assert result["between_variance"] > 0
    assert result["total_variance"] > result["within_variance"]
    assert all(np.array_equal(v[observed], x[observed]) for v in completed)
    assert not np.array_equal(completed[0][~observed], completed[1][~observed])
    assert comparison["same_target"]
    assert "difference_interval" not in comparison


@pytest.mark.parametrize(
    "q,u", [([1], [1]), ([1, 2], [1, -1]), ([1, float("nan")], [1, 1]), ([1, 2], [1])]
)
def test_invalid_analysis_inputs_are_explicit(q, u):
    with pytest.raises(ValueError):
        pool_scalar_estimates(q, u, estimand="Mean X")
