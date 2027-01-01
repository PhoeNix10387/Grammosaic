import json

import numpy as np
import pytest
from research_methods.missing import (
    compare_complete_and_imputed,
    pool_scalar_estimates,
)
from scipy.stats import t

from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.analysis_runs import wait_for_code
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


def test_workbench_can_check_masked_values_and_pool_separate_completions(clients):
    client, _, config = clients
    study = create(client)
    owner = client.get("/api/auth/me").json()["id"]
    tools = ResearchTools(client.app.state.research, config)
    ctx = tools.begin(owner, study["id"])
    rng = np.random.default_rng(22)
    z = rng.normal(size=120)
    x = 3 * z + rng.normal(scale=0.15, size=len(z))
    rows = [{"z": v, "x": None if i % 5 == 0 else x[i]} for i, v in enumerate(z)]
    script = """import json
from pathlib import Path
import numpy as np
import pandas as pd
from statsmodels.imputation.mice import MICEData
from research_methods.missing import auxiliary_coverage, pool_scalar_estimates

np.random.seed(22)
data = pd.DataFrame(json.loads(Path('input.json').read_text())['rows'])
observed = data.x.dropna()
coverage = auxiliary_coverage(
    observed.index, data.index[data.x.isna()], {'z': data.z.dropna().index})
held = observed.iloc[::8]
masked = data.copy()
masked.loc[held.index, 'x'] = np.nan
validation = MICEData(masked, k_pmm=3)
predicted = np.mean([validation.next_sample().x.loc[held.index].to_numpy(copy=True)
                     for _ in range(12)], axis=0)
mae = (held - predicted).abs().mean()
baseline = (held - masked.x.median()).abs().mean()

imputer = MICEData(data.copy(), k_pmm=3)
estimates, variances = [], []
for _ in range(12):
    values = imputer.next_sample().x
    assert np.array_equal(values.loc[observed.index], observed)
    estimates.append(values.mean())
    variances.append(values.var() / len(values))
pooled = pool_scalar_estimates(estimates, variances, estimand='Mean x over the eligible units')
print(json.dumps([coverage, len(held), mae, baseline, pooled['between_variance']]))
"""
    try:
        result = tools.call(ctx, "code.execute", {
            "title": "Synthetic imputation check", "language": "python", "code": script,
            "inputs": [{"name": "rows", "value_json": json.dumps(rows)}],
        })
        assert result.status == "ok", result.error
        # On a cold installation importing the statistical stack may outlast the foreground.
        run = wait_for_code(
            (client.app.state.research, owner, study["id"]),
            result.data["value"]["id"], timeout=90,
        )
    finally:
        tools.close()
    assert run.status == "succeeded", (run.error, run.stderr)
    coverage, n_masked, mae, baseline, between = json.loads(run.stdout)
    assert coverage["by_auxiliary"]["z"] == {"with_observed_target": 96, "with_missing_target": 24}
    assert n_masked == 12 and mae < baseline
    assert between > 0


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
