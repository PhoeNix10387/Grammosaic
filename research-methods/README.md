# research-methods

Statistical tools for Python and R. Choose the sample, model and statistic to suit the research question. Each component can be used independently, from describing observations to checking predictions from a model fitted in another package.

| Available inputs | What you can do |
| --- | --- |
| Weighted observations or measurement columns | [Describe distributions, transform values and reduce dimensions](#description-transformation-and-dimension-reduction) |
| Tree paths, coordinates or multiple contributions per observation | [Build dependence structures and align observations](#phylogeny-space-and-observation-mapping) |
| Posterior draws, thresholds or residual scales | [Calculate predictions, likelihoods and paired score differences](#posterior-draws-and-predictive-comparisons) |
| Replicated observations or pointwise log likelihoods | [Check a feature of the observed data or evaluate held-out prediction](#predictive-checks-and-held-out-evaluation) |
| An eligible population or estimates from multiple imputations | [Examine sample selection and sensitivity to missing data](#sample-selection-and-missing-data) |

Version 0.1.0 supports Python 3.12 and depends on NumPy, SciPy and Pydantic. For development, install with `pip install -e '.[dev]'` and run `pytest` and `ruff check .`. The R spatial routines use INLA, fmesher and Matrix. PSIS-LOO uses the R package loo.

## Description, transformation and dimension reduction

Import these functions directly from `research_methods`. The caller defines eligibility, handles missing values and supplies weights with an explicit interpretation.

- `weighted_distribution(kind, rows, *, category_labels=None, display_order=(), category_order=None)` takes finite values with finite, nonnegative weights for continuous, ordinal or nominal data. It returns the measurement kind, valid unit count, total weight and applicable numeric, histogram or category summaries. The standard deviation describes the weighted population. Empty continuous samples have undefined summaries (`None`). Supply `category_order` for cumulative ordinal proportions. `display_order` controls presentation.
- `inverse_empirical_quantile(values, p)` returns the first observed value whose cumulative weight reaches the requested fraction, without interpolation. An empty input returns `None`.
- `weighted_contingency(rows, row_order, column_order)` takes triples of row category, column category and weight. It returns cell weights and joint, row-conditional and column-conditional proportions. Each proportion uses the corresponding total as its denominator. A zero denominator yields `None`.
- `numerical_value(kind, value, *, multiplier=1.0, offset=0.0, cutpoints=(), function='ln')` applies a fixed affine transformation, binning rule or numeric transformation (such as a logarithm). With `kind="bin"`, a value equal to a cutpoint goes into the lower bin. Bin codes are strings starting at `"1"`. Descriptive histograms use a square-root rule capped at ten bins, with interior boundaries assigned to the upper bin and the maximum included in the final bin.
- `formula(expression, size)` compiles arithmetic over constants and ordered inputs `x1` through `xN`. `composite_value(mode, values, *, weights=())` supports `sum`, `mean`, `weighted_mean`, `count`, `any` and `all`. Sums use `math.fsum`. The last three modes require binary inputs, and `any` and `all` return string codes.
- `fit_reduction_values(columns, numeric, *, algorithm, names=None, category_labels=None)` fits PCA, MCA or FAMD in the supplied column order. It gives each row equal weight and returns serializable encodings, population scales, loadings, inertia and warnings about adjacent tied eigenvalues. Standardization uses `ddof=0`. The largest absolute loading sets the positive direction of each axis. Directions within a tied eigenspace can vary across numerical environments.
- `project_reduction_values(values, parameters)` projects a complete observation with the saved encoding and loadings. Unknown categories and nonfinite projections raise `ValueError`.

## Phylogeny, space and observation mapping

In Python, `research_methods.dependence.phylogeny.bm_branch_basis(paths, depths, frame)` constructs a Brownian-motion basis from supplied tree paths and depths. In the same module, `foundation_bm_branch_basis(phylogeny, frame)` uses saved phylogenetic data. Both retain the fixed global root and original branch lengths with unit marginal variance normalization.

For R, source the packaged `dependence/components.R`. Inside Grammosaic use `source(Sys.getenv("RESEARCH_METHODS_R"))`.

- `spherical_spde(row_keys, latitude, longitude, mesh_globe, range_km, range_probability, sigma, sigma_probability, point_role=NULL)` takes coordinates in degrees and a distance prior in kilometres. It returns the mesh, SPDE, sparse projection matrix, original row keys and supplied coordinate role. Multiple observations may share a location. Use `project_spherical_points(mesh, latitude, longitude)` to reuse a mesh.
- `align_observations(B, source_keys, target_keys)` reorders or repeats rows of a saved basis. Keep its key table with the Matrix Market file, which stores matrix entries without observation identities.
- `observation_projection(object_keys, weights)` maps contribution rows to observations. It returns a sparse weight matrix, sorted object keys, the object index for each row and the first row for each object. Use it when the design calls for aggregation with those weights.

## Posterior draws and predictive comparisons

`research_methods.posterior.observation_draws(values, source_keys, requested_keys)` selects columns of a draws-by-observations array while preserving draw order. Repeated keys can reconstruct contribution rows. For language-level leave-one-out scoring, use one score per language. When combining draws across arrays, pair quantities from the same joint draw.

The same module provides the following scale-specific operations:

- `bernoulli_probability(eta)` maps a logit predictor to an event probability. With a Gaussian identity link, the predictor is already the conditional mean. Simulating a new observation also requires the residual scale.
- `ordinal_probabilities(eta, thresholds)` returns a draws-by-observations-by-categories array under the cumulative-logit convention `logit P(Y <= k) = threshold[k] - eta`. Thresholds can be fixed or draw-specific.
- `bernoulli_log_likelihood`, `gaussian_log_likelihood` and `ordinal_log_likelihood` return log likelihoods per draw and observation. The Gaussian helper takes a residual standard deviation. The ordinal helper uses thresholds and ordered labels. For other families, use the fitted model's likelihood. Held-out scores require an actual or approximate leave-out calculation.

`research_methods.comparison.paired_elpd_difference(old_points, new_points, old_task=..., new_task=...)` compares scores for the same predictive task. Each row supplies `observation_key`, observed `y`, `elpd_loo` and optionally Pareto k. Specify the outcome definition, scale, unit and holdout scheme in the task identities, and verify common support and weights. The result contains new-minus-old differences by observation, their sum and a paired standard error. Dependence across observations can affect that standard error.

## Predictive checks and held-out evaluation

**Posterior predictive checks (Python).** `research_methods.predictive.check_replications(observed, replicated, replication_keys, statistic)` takes a keyed mapping of observed values, a draws-by-observations matrix of replicated outcomes from the model, its column keys and a scalar statistic. It selects and orders columns to match the observed mapping, then applies the same statistic to the observations and every replicate. Results include the observed statistic, its replicated values, their median and central 50% and 95% intervals, and the fractions at or below and at or above the observed statistic. These inclusive tail fractions are descriptive. Choose the statistic to capture the feature of interest, such as within-group dispersion.

**PSIS-LOO (R).** Source the packaged `validation.R`, or use `source(Sys.getenv("RESEARCH_VALIDATION_R"))` in the workbench. In `psis_loo(log_lik, observation_keys, chain_id=NULL, r_eff=NULL)`, each column contains the log likelihood contribution for one held-out unit. Supply chain IDs for MCMC draws or an explicit relative efficiency justified by the draw mechanism. The function returns a native loo object with held-out keys as pointwise row names and diagnostics including Pareto k. Prediction for an unseen family requires an evaluation design that holds out families.

## Sample selection and missing data

Define the eligible population and inclusion event, then compare characteristics observed for both included and excluded units. Those comparisons can inform the choice of a selection model.

In `research_methods.missing`, `pool_scalar_estimates` applies Rubin's rules to estimates of the same scalar target across imputations. `compare_complete_and_imputed` supports comparison with a complete-case analysis. Choose the imputation model for the study and identify any change in the population represented by the estimates.

## Specialized executor

See the [binary language model reference](docs/binary-model.md) for design, input freezing, fitting, saved results and the scope of local information ESS.

## Bayesian regression predictors

Use `research_methods.models.bayesian_regression.build_predictors(terms, rows, intercept_prior=..., decomposition=None, family_roots=None)` on the eligible language sample. Each contribution row supplies `language_object_key`, optional `society_object_key`, and `values` keyed by the declared predictors. Supply numeric measurements or original category codes. Each language contributes total weight one. The returned contribution keys, weights, language keys, design columns, constraints, contrasts and resolved scales travel with the matrices. Inspect `issues` before using `design`. Category contrast priors use `CenteredIndexPrior(pairwise_sd=...)` on the linear predictor scale. Outcome mapping, likelihood, identifiability of outcome-specific parameters and response-scale summaries belong to the fit.

The public R helper `family_predictor_basis(family_root, design, columns, term=NULL, intercept=TRUE)` in `dependence/components.R` accepts the family IDs aligned with the design rows, column names and an optional resolved focal term. It returns the ordered families, intercept basis Z and slope basis D for the selected components. The existing BM and spherical spatial components can be used alongside these bases.

### Freeze and fit an outcome

Import `freeze_regression_input`, `BernoulliLogit`, `GaussianIdentity` or `OrdinalLogit` from the same module. Pass a new file path, the outcome declaration, an `outcomes` mapping keyed by language, eligible `rows`, `terms`, and an `intercept_prior` for the Bernoulli or Gaussian intercept. For example, `GaussianIdentity(variable_id="length", unit="mm")` uses the original numeric values. Bernoulli takes a source-code-to-0/1 mapping. Ordinal takes source codes ordered low to high and estimates cutpoints, with logit P(Y ≤ k) = threshold[k] − η. The INLA POM backend requires each declared level to occur. An absent or null language outcome leaves before centering and weighting. An undeclared category raises an error.

Optional `phylogeny` and `language_references` freeze the normalized EDGE branch basis in likelihood order. Optional `spatial` settings (mesh_globe, range_km, range_probability, sigma, sigma_probability, point_role) and `coordinates` freeze the mesh recipe and latitude/longitude in degrees. With society points, key coordinates by (language, society). With language points, key them by language. Relative to its language each eligible contribution receives equal weight. The R reader projects the individual points onto the mesh before combining their spatial basis rows. One response per language enters the likelihood.

Source `dependence/components.R` and `models/bayesian_regression/regression_input.R`. Use `z <- read_regression_input(path)` and `r <- fit_regression_input(z)`. Optional INLA hyperparameter lists supplied at freeze time as `bm_hyper` and `likelihood_hyper` control branch precision and family-specific hyperparameters. Omitting them uses installed INLA defaults; sphere range and variance priors are explicit. Gaussian estimates residual precision unless fixed. For joint posterior inference, map draws of `coef_id` back to declared coefficients via `r$prior_mean + r$coefficient_transform %*% draw`. Read the Gaussian mean, Bernoulli event probability or ordered category probabilities on the appropriate response scale.

### Summarize fitted outcomes and paired profile differences

`regression_responses(r, profiles=list(observed=NULL), reference=NULL, n=1000L, seed=1L)` summarizes the mean response across the fitted languages from joint INLA posterior draws. Use a named list of replacement fixed-design matrices for comparisons. Keep the exact axes of `r$observed_design`, the original units after their declared scaling, and valid joint coding of category indicators. For each draw, the function retains the fitted dependence effects. It averages event probabilities, Gaussian conditional means, or each ordered category probability across languages. Supply a profile name as the reference to obtain within-draw differences. The returned tables use posterior medians and 95% equal-tail credible intervals. Probabilities and probability differences are fractions in the methods package. Marginal posterior medians of different category probabilities may sum to a value slightly different from one.
