# Prediction and evaluation

## Posterior draws and predictive comparisons

`research_methods.posterior.observation_draws(values, source_keys, requested_keys)` selects columns of a draws-by-observations array while preserving draw order. Repeated keys can reconstruct contribution rows. For language-level leave-one-out scoring, use one score per language. When combining draws across arrays, pair quantities from the same joint draw.

The same module provides the following scale-specific operations:

- `bernoulli_probability(eta)` maps a logit predictor to an event probability. With a Gaussian identity link, the predictor is already the conditional mean. Simulating a new observation also requires the residual scale.
- `ordinal_probabilities(eta, thresholds)` returns a draws-by-observations-by-categories array under the cumulative-logit convention `logit P(Y <= k) = threshold[k] - eta`. Thresholds can be fixed or draw-specific.
- `bernoulli_log_likelihood`, `gaussian_log_likelihood` and `ordinal_log_likelihood` return log likelihoods per draw and observation. The Gaussian helper takes a residual standard deviation. The ordinal helper uses thresholds and ordered labels. For other families, use the fitted model's likelihood. Held-out scores require an actual or approximate leave-out calculation.

`research_methods.comparison.paired_elpd_difference(old_points, new_points, old_task=..., new_task=...)` compares scores for the same predictive task. Each row supplies `observation_key`, observed `y`, `elpd_loo` and optionally Pareto k. Specify the outcome definition, scale, unit and holdout scheme in the task identities, and verify common support and weights. The result contains new-minus-old log predictive density differences by observation, their sum and a paired standard error of the sum. Pass the holdout unit in `observation_unit` (for example, `language`). The returned `score_semantics` records the aggregation, direction, unit, number of matched observations and uncertainty measure. With one matched observation the sum is defined and its paired standard error is unavailable. Dependence across observations can affect that standard error.

## Predictive checks and held-out evaluation

**Posterior predictive checks (Python).** `research_methods.predictive.check_replications(observed, replicated, replication_keys, statistic)` takes a keyed mapping of observed values, a draws-by-observations matrix of replicated outcomes from the model, its column keys and a scalar statistic. It selects and orders columns to match the observed mapping, then applies the same statistic to the observations and every replicate. Results include the observed statistic, its replicated values, their median and central 50% and 95% intervals, and the fractions at or below and at or above the observed statistic. These inclusive tail fractions are descriptive. Choose the statistic to capture the feature of interest, such as within-group dispersion.

**PSIS-LOO (R).** Source the packaged `validation.R`, or use `source(Sys.getenv("RESEARCH_VALIDATION_R"))` in the workbench. In `psis_loo(log_lik, observation_keys, chain_id=NULL, r_eff=NULL)`, each column contains the log likelihood contribution for one held-out unit. Supply chain IDs for MCMC draws or an explicit relative efficiency justified by the draw mechanism. The function returns a native loo object with held-out keys as pointwise row names and diagnostics including Pareto k. Prediction for an unseen family requires an evaluation design that holds out families.

The saved language-level diagnostic flags each non-finite Pareto k and each value at or above `min(1 - 1/log10(S), 0.7)` for `S` posterior draws. A flag on either side affects the reliability of the paired total. Inspect the affected language before interpreting the difference. See the [loo diagnostic guidance](https://mc-stan.org/loo/reference/pareto-k-diagnostic.html).

## Method references

Posterior predictive assessment compares selected observed features with replicated outcomes. The statistic and replication design specify what the check can detect. [Gelman, Meng & Stern (1996)](https://www3.stat.sinica.edu.tw/statistica/j6n4/j6n41/j6n41.htm), [Stan User’s Guide](https://mc-stan.org/docs/stan-users-guide/posterior-predictive-checks.html).

Pointwise leave-one-out scores support paired model comparisons for matching units and predictive targets. Pareto smoothing and its tail diagnostic concern the numerical reliability of importance sampling. [Vehtari, Gelman & Gabry (2017)](https://doi.org/10.1007/s11222-016-9696-4), [Vehtari et al. (2024)](https://www.jmlr.org/papers/v25/19-556.html).
