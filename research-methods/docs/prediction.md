# Prediction and evaluation

## Posterior draws and predictive comparisons

`research_methods.posterior.observation_draws(values, source_keys, requested_keys)` selects columns of a draws-by-observations array while preserving draw order. Repeated keys can reconstruct contribution rows. For language-level leave-one-out scoring, use one score per language. When combining draws across arrays, pair quantities from the same joint draw.

The same module provides the following scale-specific operations:

- `bernoulli_probability(eta)` maps a logit predictor to an event probability. With a Gaussian identity link, the predictor is already the conditional mean. Simulating a new observation also requires the residual scale.
- `ordinal_probabilities(eta, thresholds)` returns a draws-by-observations-by-categories array under the cumulative-logit convention `logit P(Y <= k) = threshold[k] - eta`. Thresholds can be fixed or draw-specific.
- `bernoulli_log_likelihood`, `gaussian_log_likelihood` and `ordinal_log_likelihood` return log likelihoods per draw and observation. The Gaussian helper takes a residual standard deviation. The ordinal helper uses thresholds and ordered labels. For other families, use the fitted model's likelihood. Held-out scores require an actual or approximate leave-out calculation.

`research_methods.comparison.paired_elpd_difference(old_points, new_points, old_task=..., new_task=...)` compares unit-weighted leave-one-out scores for the same predictive task. Each row supplies `observation_key`, observed `y`, `elpd_loo` and optionally Pareto k. Specify the outcome definition, scale, unit and holdout scheme in the task identities, and verify common support and weights. The result contains new-minus-old log predictive density differences by observation, their sum and a paired standard error of the sum. The comparison uses the task’s `observation_unit`. If you pass it separately, it must agree with the task. The returned `score_semantics` records the aggregation, direction, unit, number of matched observations and uncertainty measure. With one matched observation the sum is defined and its paired standard error is unavailable. Dependence across observations can affect that standard error.

For a verified common task with one observation left out at a time, use the actual key column on both sides. Row order is immaterial. If the input records include `fold`, each test fold must identify a single observation. Shared test folds and training exclusions require their actual assignments and support in the evaluation interface below.

```python
from research_methods.comparison import paired_elpd_difference
from research_methods.evaluation import PredictionTask

task = PredictionTask(outcome, scale, observation_unit, "leave_one_out", population)
result = paired_elpd_difference(old_rows, new_rows, old_task=task, new_task=task, key=key_column)
difference, se = result["elpd_new_minus_old"], result["paired_se"]
```

## Predictive checks and held-out evaluation

**Posterior predictive checks (Python).** `research_methods.predictive.check_replications(observed, replicated, replication_keys, statistic)` takes a keyed mapping of observed values, a draws-by-observations matrix of replicated outcomes from the model, its column keys and a scalar statistic. It selects and orders columns to match the observed mapping, then applies the same statistic to the observations and every replicate. Results include the observed statistic, its replicated values, their median and central 50% and 95% intervals, and the fractions at or below and at or above the observed statistic. These inclusive tail fractions are descriptive. Choose the statistic to capture the feature of interest, such as within-group dispersion.

**PSIS-LOO (R).** Source the packaged `validation.R`, or use `source(Sys.getenv("RESEARCH_VALIDATION_R"))` in the workbench. In `psis_loo(log_lik, observation_keys, chain_id=NULL, r_eff=NULL)`, each column contains the log likelihood contribution for one held-out unit. Supply chain IDs for MCMC draws or an explicit relative efficiency justified by the draw mechanism. The function returns a native loo object with held-out keys as pointwise row names and diagnostics including Pareto k. Prediction for an unseen family requires an evaluation design that holds out families.

Use nonmissing observation keys that remain unique and nonblank when converted to text. If the matrix has column names, the keys must match them in order. Only an unnamed matrix takes keys by position. For `r_eff`, supply one unnamed positive finite number for all observations or one per column in matrix order. Named efficiencies must have exactly the column names in that order. For example, after selecting columns with `L <- log_lik[, ids, drop=FALSE]`, supply `psis_loo(L, ids, r_eff=efficiency[ids])` for a named efficiency vector.

For a portable score table, `loo_scores(log_lik, observations, observation_unit, chain_id=NULL, r_eff=NULL)` requires named likelihood columns and responses named by those same keys. Supply either chain IDs or relative efficiencies as above. Use the resulting `pointwise` entries and diagnostic threshold with `Scores.from_loo` below.

The saved diagnostic flags each non-finite Pareto k and each value at or above `min(1 - 1/log10(S), 0.7)` for `S` posterior draws. A flag on either side affects the reliability of the paired total. Inspect the affected held-out unit before interpreting the difference. See the [loo diagnostic guidance](https://mc-stan.org/loo/reference/pareto-k-diagnostic.html).

## Score a common task without fitting it again

Use `research_methods.evaluation.PredictionTask(outcome, scale, observation_unit, holdout, population)` to state what is to be predicted, including the event and measurement scale, the population, and the information withheld together. For different measurement definitions or prediction targets, construct separate tasks. `Scores.from_loo(result, task=task, key=...)` reads a dictionary of pointwise leave-one-out log scores. Its `pointwise` entries identify the observation, its observed `y`, `elpd_loo` and any `pareto_k` and `psis_ess` values. Pass the actual `pareto_k_threshold` for these draws. Missing diagnostics stay unresolved.

For external scores use `Scores(task, points, method)`. Each point has `key`, `y`, `fold`, `log_score` and any available `diagnostic`. `compare_scores(baseline, candidates)` accepts a mapping from names to available candidates. It pairs observations by key after checking their responses, task and test partition, even when fold labels change. It preserves both sides of every subtraction, including unresolved diagnostics. For explicit splits it also checks training membership, including any outcomes used only for training, and the blocked, required and purged axes. Keep the original `Scores.refit_support` when saving scores. A test-fold label cannot establish that an additional exclusion was respected.

The total is a sum of one marginal natural log score per unit. A positive candidate-minus-baseline difference favors the candidate. A joint group density requires a different scoring function and an explicit group as the observation. Incompatible tasks, unverifiable pairings of explicit with unaudited scores, non-unit weights and absent evaluations appear under `side_by_side` without a difference. A missing total is not a score of zero. For pointwise leave-one-out, the standard error of the sum assumes independent contributions. Shared ancestry, spatial dependence and overlapping training sets can invalidate that interpretation. Grouped refits omit the observation-level standard error even if every group happens to contain a single observation.

Keys, responses and folds must be known scalar values or nonempty tuples of known values. Blank strings, missing table values and nonfinite numbers fail validation. The comparison preserves string, integer, floating and boolean codes, including their NumPy equivalents. Python dictionaries merge keys such as `1` and `True` before a function can inspect them. Use unambiguous observation identifiers from the start. Assign a common coding explicitly if two response scales are equivalent.

### Refit with explicit training data

Use `research_methods.holdouts.split_records` once for each [prediction design](masked-validation.md#defining-an-application-independently-of-the-algorithm). Supply the returned `Splits` as the third argument, keeping predictors and responses keyed by the same original identities. Row order in those mappings is immaterial.

```python
from research_methods.holdouts import Holdout, split_records
from research_methods.evaluation import PredictionTask, refit_folds

plan = split_records(
    rows, unit="id", target="event",
    design=Holdout(name="new area and family", blocks=["area", "family"]),
)
task = PredictionTask("event", "binary", "society", "new area and family", "survey")
scores, folds = refit_folds(
    {r["id"]: r["x"] for r in rows}, {r["id"]: r["event"] for r in rows},
    plan, fit=fit, predict=predict, log_score=log_score, task=task,
)
```

Here each test fold holds out one whole area. A society outside that area sharing a family with any original test member is removed from training. Blocking on area alone allows that overlap. Use `audit=["family"]` to measure it. In contrast, `within=["area"]` requires a training peer from the same area. A plain mapping from unit to fold label is suitable only when every non-test unit is allowed to train. With this mapping each unit needs a known fold label.

The caller supplies `fit(training_features, training_outcomes)`, `predict(model, test_features)` returning one forecast per test key, and `log_score(forecast, observed)`. Fit preprocessing, feature selection and any imputation inside training. Keep outcomes out of predictors and callbacks' captured state. For separately isolated training and prediction see [masked validation](masked-validation.md#an-externally-scored-prediction-procedure).

Each fold records actual `training`, `held_out` and, for explicit designs, `purged`, `no_training_peer` and `shared` keys. A fold lacking training data or supported test cases invokes neither callback. Inspect `status`, `scores.refit_support["ineligible"]` and `training_only`. A unit with no peers in its own fold can still be a training observation elsewhere. For completely skipped folds, `training_candidates` identifies potential sources, not actual training records. In the workbench, `observation_json` preserves key, response and fold types in pointwise CSVs. The folds file stores each distinct design and its membership once.

`regroup_scores(comparison, groups)` takes one paired comparison and a unit-to-group mapping. It returns the ordinary unit mean and the mean of the group means on exactly the same forecasts. Changing the weighting leaves training sets unchanged. To evaluate transfer under different information, refit both the baseline and candidate within each design. Keep tuning and independent evaluation distinct.

## Diagnose the process and the outcome

Use `research_methods.diagnostics.inclusion_outcomes(eligible_keys, included_keys)` to record who entered among known eligible units. Predict inclusion only from information available for that target population. Selection on unobserved values cannot be identified by a model of observed predictors alone.

`replicate(eta, family=..., seed=...)` simulates observations conditional on joint predictors. Supply residual SD for Gaussian observations and ordered thresholds and labels for ordinal observations. `replication_checks(observed, replicated, keys, groups=..., locations=..., neighbors=...)` compares a numeric response or a declared event across replications. It reports overall averages, group averages, size-weighted dispersion of group means and directed nearest-neighbor Moran's I with equal weights per neighbor. Keys align columns, groups and latitude/longitude in degrees. Coordinates are ordered by great-circle proximity with key order breaking ties. Report unclassified units and undefined spatial statistics. For ties, sparse sampling or location uncertainty, vary the neighborhood definition or use a separate statistic. Saved probabilities alone do not contain simulated observations.

In R, source `models/bayesian_regression/prior.R` with the [regression components](regression.md). `regression_prior_draws(z,n,seed)` samples the declared coefficient prior and any varying effects and spatial field before observing responses. Give explicit SD draws for unsupported BM or Gaussian precision priors. Ordered responses require declared threshold draws. Fixed threshold or scale scenarios are conditional checks. Keep them separate from the fitted posterior. The prior and posterior objects share response-profile operations and record their origin. Draw-level transformed expectations are distinct from replicated observations.

Use `loo_scores(log_lik, observations, observation_unit, chain_id=NULL, r_eff=NULL)` in `validation.R` to retain aligned pointwise scores, relative efficiencies, effective sample sizes and Pareto diagnostics. Supply named observations and columns with the same keys. The function looks up observed responses by name, so they may be in a different order. Include the task definition and draw provenance with the exported result. `Scores.from_loo` reads this table. Missing Pareto values remain unavailable. Values at or above the sample-dependent threshold warrant a check, for example an explicit leave-out refit. Changing only the aggregation of saved scores does not perform such a refit.

## Method references

Choose splits to match the intended transfer task and audit training information at the time of prediction. [Roberts et al. (2017)](https://doi.org/10.1111/ecog.02881), [Kapoor & Narayanan (2023)](https://doi.org/10.1016/j.patter.2023.100804). For proper probability scores see [Gneiting & Raftery (2007)](https://doi.org/10.1198/016214506000001437).

Posterior predictive assessment compares selected observed features with replicated outcomes. The statistic and replication design specify what the check can detect. [Gelman, Meng & Stern (1996)](https://www3.stat.sinica.edu.tw/statistica/j6n4/j6n41/j6n41.htm), [Stan User’s Guide](https://mc-stan.org/docs/stan-users-guide/posterior-predictive-checks.html).

Pointwise leave-one-out scores support paired model comparisons for matching units and predictive targets. Pareto smoothing and its tail diagnostic concern the numerical reliability of importance sampling. [Vehtari, Gelman & Gabry (2017)](https://doi.org/10.1007/s11222-016-9696-4), [Vehtari et al. (2024)](https://www.jmlr.org/papers/v25/19-556.html).
