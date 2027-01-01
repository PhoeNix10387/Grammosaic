# research-methods

Statistical tools for Python and R. Choose the sample, model and statistic to suit the research question. Each component can be used independently, from describing observations to checking predictions from a model fitted in another package.

| Available inputs | What you can do |
| --- | --- |
| Saved tables, fits, draws or other artifacts | [Describe individual results, their provenance and scoped diagnostics](docs/results.md) |
| Weighted observations or measurement columns | [Describe distributions, transform values and reduce dimensions](docs/measurements.md#description-transformation-and-dimension-reduction) |
| Tree paths, coordinates or multiple contributions per observation | [Build dependence structures and align observations](docs/dependence.md#phylogeny-space-and-observation-mapping) |
| Fixed study sites and a proposed spatial range | [Check site variances and correlations as the mesh changes](docs/dependence.md#check-spatial-resolution-at-the-analysis-sites) and [compare spatial and tree covariance](docs/dependence.md#overlap-of-tree-and-spatial-covariance) |
| A target average or contrast under repeated, related observations | [Inspect group concentration, crossed scores and covariance sensitivity](docs/dependence.md#uncertainty-at-a-fixed-target) |
| Posterior draws, thresholds or residual scales | [Calculate predictions, likelihoods and paired score differences](docs/prediction.md#posterior-draws-and-predictive-comparisons) |
| Replicated observations or pointwise log likelihoods | [Check a feature of the observed data or evaluate held-out prediction](docs/prediction.md#predictive-checks-and-held-out-evaluation) |
| A language-level response and predictor declarations | [Freeze and fit Bayesian regressions](docs/regression.md), including Bernoulli, Gaussian and ordinal outcomes |
| A numerical runner or saved artifact directory | [Run, seal and verify numerical jobs](docs/execution.md) |
| An eligible population or estimates from multiple imputations | [Examine sample selection and sensitivity to missing data](docs/measurements.md#sample-selection-and-missing-data) |
| A society-level gap or a sensitivity contrast | [Compare observed, reweighted and multiply completed estimates and check coverage](docs/completion.md) |
| Entire groups missing a binary society measurement | [Find attainable shares and tipping counts, then assess supported group scenarios](docs/whole-groups.md) |
| A partially recorded mean or category share | [Generate supported donor completions and pool a fixed estimate](docs/imputation.md), then [validate the same imputer on held-out units](docs/imputation-validation.md) |
| Several records for one language, possibly in different groups | [Allocate contributions, restrict members and recover the rows behind a contrast](docs/sensitivity.md#allocating-contributions-and-estimating-a-contrast) |
| Multiple features with uneven coverage | [Recover each eligible set, their intersection and overlapping reasons for exclusion](docs/feature-support.md) |
| Named samples with stable units, values and weights | [Compare estimates, support and replacement paths](docs/sensitivity.md#a-fixed-statistic-on-aligned-records) and [inspect paired bootstrap results](docs/sensitivity.md#paired-language-bootstrap) |
| A sampling frame with repeated contributions | [Draw units, reuse selections across estimators and inspect unsuccessful draws](docs/sensitivity.md#stratified-random-draws) |
| A disputed coding or a conversion shared by several records | [Check a change in reading, omission or scope at each original decision](docs/sensitivity.md#checking-one-source-decision-at-a-time) |
| Competing links, incomplete observations or uncertain eligibility | [Propagate assignments](docs/sensitivity.md#linkage-with-incomplete-outcomes), [bound a quantity](docs/sensitivity.md#identification-with-unfinished-observations) and [compare joint source checks](docs/verification.md) |
| Known targets, auxiliary values and group labels | [Compare predictions on masked observations within groups and across families and areas](docs/masked-validation.md) |
| Alternative predictors for a specified event, with work identifiers | [Evaluate fixed, strict and fallback strategies on shared outer folds](docs/auxiliary-prediction.md) |

## Installation

Use Python 3.12. Install with `python -m pip install /path/to/research-methods` for Python and the packaged R sources. Python dependencies include NumPy, SciPy and Pydantic. For development, from the package directory install with `python -m pip install -e '.[dev]'` and run `python -m pytest` and `ruff check .`. Install pandas to include the optional data frame and nullable value tests.

The R spatial routines use INLA, fmesher and Matrix. PSIS-LOO uses the R package loo. Install jsonlite in R to read frozen regressions and the reference catalogue or to write result manifests.

Outside Grammosaic, locate the installed R files and reference catalogue from the same Python environment. Run the following in the shell that starts R to use the [result examples](docs/results.md#save-a-set).

```bash
methods_dir="$(python -c 'from importlib.resources import files; print(files("research_methods"))')"
export RESEARCH_RESULTS_R="$methods_dir/results.R"
export RESEARCH_REFERENCES="$methods_dir/method_references.json"
```

Other sources such as `validation.R` and `dependence/components.R` are relative to the same directory. Use the [method reference catalogue](src/research_methods/method_references.json) to cite published methods in [Python or R results](docs/results.md#method-references-in-python-and-r). Keep the evidence for study-specific assumptions and the empirical result with the analysis.

## Quick start

```python
from research_methods import weighted_distribution

summary = weighted_distribution("continuous", [(2.0, 1.0), (5.0, 1.0)])
```

Each pair supplies a measured value and its weight. See [Bernoulli checks](docs/bernoulli.md) for shared event predictions and the conditional information diagnostic.
