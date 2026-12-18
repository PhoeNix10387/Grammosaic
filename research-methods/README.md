# research-methods

Statistical tools for Python and R. Choose the sample, model and statistic to suit the research question. Each component can be used independently, from describing observations to checking predictions from a model fitted in another package.

| Available inputs | What you can do |
| --- | --- |
| Saved tables, fits, draws or other artifacts | [Describe individual results, their provenance and scoped diagnostics](docs/results.md) |
| Weighted observations or measurement columns | [Describe distributions, transform values and reduce dimensions](docs/measurements.md#description-transformation-and-dimension-reduction) |
| Tree paths, coordinates or multiple contributions per observation | [Build dependence structures and align observations](docs/dependence.md#phylogeny-space-and-observation-mapping) |
| A target average or contrast under repeated, related observations | [Inspect group concentration, crossed scores and covariance sensitivity](docs/dependence.md#uncertainty-at-a-fixed-target) |
| Posterior draws, thresholds or residual scales | [Calculate predictions, likelihoods and paired score differences](docs/prediction.md#posterior-draws-and-predictive-comparisons) |
| Replicated observations or pointwise log likelihoods | [Check a feature of the observed data or evaluate held-out prediction](docs/prediction.md#predictive-checks-and-held-out-evaluation) |
| A language-level response and predictor declarations | [Freeze and fit Bayesian regressions](docs/regression.md), including Bernoulli, Gaussian and ordinal outcomes |
| A numerical runner or saved artifact directory | [Run, seal and verify numerical jobs](docs/execution.md) |
| An eligible population or estimates from multiple imputations | [Examine sample selection and sensitivity to missing data](docs/measurements.md#sample-selection-and-missing-data) |
| A society-level gap or a sensitivity contrast | [Compare observed, reweighted and multiply completed estimates and check coverage](docs/completion.md) |
| A partially recorded mean or category share | [Generate supported donor completions and pool a fixed estimate](docs/imputation.md), then [validate the same imputer on held-out units](docs/imputation-validation.md) |
| Named samples with stable units, values and weights | [Compare estimates, support, replacement paths, repeated sampling and identification bounds](docs/sensitivity.md), then [compare joint source checks](docs/verification.md) |
| Known targets, auxiliary values and group labels | [Compare predictions on masked observations within groups and across families and areas](docs/masked-validation.md) |

Version 0.1.0 supports Python 3.12 and depends on NumPy, SciPy and Pydantic. For development, install with `pip install -e '.[dev]'` and run `pytest` and `ruff check .`. The R spatial routines use INLA, fmesher and Matrix. PSIS-LOO uses the R package loo.

Each scientific reference chapter identifies the published sources for its methods. In code, `research_methods.method_references.method_references(*keys)` returns the citation, canonical URL and supported methodological step for the requested entries in the [method reference catalogue](src/research_methods/method_references.json). Cite the applicable source beside the method in a research output and cite the study artifact for its empirical results.

## Quick start

```python
from research_methods import weighted_distribution

summary = weighted_distribution("continuous", [(2.0, 1.0), (5.0, 1.0)])
```

Each pair supplies a measured value and its weight. See [Bernoulli checks](docs/bernoulli.md) for shared event predictions and the conditional information diagnostic.
