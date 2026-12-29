# Choose a calculation for the question

Use an existing reading or workbench comparison if it answers the question. For authorized code, use the calls below directly when their assumptions fit, or use another library or a custom method. Keep the actual inputs and contributions with the result.

## Summaries and dependence

`research_methods.descriptive.weighted_distribution` takes (value, weight) rows. Use "continuous", "nominal" or "ordinal". Only `category_order` supplies a substantive order. In the same module, `weighted_contingency(rows, row_order, column_order)` takes (row code, column code, weight) triples.

For a mean or binary share, y, weights and group labels align by observation. Use unit weights for an unweighted mean. With independent clusters and fixed weights, pass already scaled influence contributions, one per observation. This changes the uncertainty while preserving the estimate.

```python
from math import sqrt
from research_methods.descriptive import weighted_distribution
from research_methods.dependence.inference import ClusterDesign

mean = weighted_distribution("continuous", list(zip(y, weights, strict=True)))["numeric"]["mean"]
total_weight = sum(weights)
scores = [w * (v - mean) / total_weight for v, w in zip(y, weights, strict=True)]
variance, df, reason = ClusterDesign(groups).variance(scores)
se = sqrt(variance) if variance is not None else None
```

Report an unavailable variance with its reason. Few or concentrated clusters can limit inference. For two crossed axes use `ClusterDesign(groups, second)`. See `analysis/design` for dependence, joint exposures, uncertain links and `variance_projection`. A different target weighting requires a separate estimate.

## Comparing saved predictions

For one observation held out at a time, verify the same outcome, scale, population, information and holdouts on both sides. Supply records with the unique key column, `y`, `elpd_loo` (log score of the realized outcome) and optional `pareto_k`. Each unit contributes once with weight one. Set key_column to the identifier field in both tables.

```python
from research_methods.evaluation import PredictionTask
from research_methods.comparison import paired_elpd_difference

task = PredictionTask(outcome, scale, observation_unit, "leave_one_out", population)
result = paired_elpd_difference(old_rows, new_rows, old_task=task, new_task=task, key=key_column)
difference, se = result["elpd_new_minus_old"], result["paired_se"]
```

Positive favors new. This SE concerns the sum and assumes independent observation differences. Retain diagnostic concerns. For actual grouped folds, use `research_methods.evaluation.compare_scores` with their assignments. See `analysis/diagnostics` for refits, PSIS and replication checks. In-sample log likelihoods do not measure held-out performance.

## Other components

- `research_methods.transforms` offers `numerical_value(kind, value, ...)`, `formula(expression, size)` and `composite_value(mode, values, weights=...)`. For PCA, MCA or FAMD, see `materials/transforms` and `research_methods.reduction` for `fit_reduction_values(columns, numeric, algorithm=...)` and `project_reduction_values(values, parameters)`.
- `research_methods.models.bayesian_regression.build_predictors` provides keys, scales, constraints and a language matrix for custom likelihoods. See `analysis/regression` for freezing inputs, R components and fitting. `research_methods.posterior.observation_draws(values, source_keys, requested_keys)` selects columns in draw order. Apply the appropriate link and any thresholds from the same draw.

## Did the comparison change, or the sample?

Check the saved membership, weights, event and reference conditions. Current adoptions may have changed. Where possible compare methods on common observations and hold the method fixed across samples. Inspect which groups still supply variation. For differing material selections use `exploration.compare`, for joint support `exploration.form`, for a fixed descriptive question across samples, links or weights see `materials/sample-sensitivity`. Preserve observation units and dependence in resampling.

## What can missing records support?

Separate structural gaps, missing sources or links and unobserved applicable values. Limit complete-case claims to their support unless assumptions justify extension (`analysis/inclusion`). For either side, mask known outcomes before selection, preprocessing or fitting. Compare to a training-only baseline under relevant holdouts (`materials/auxiliary-prediction`). Performance only addresses represented conditions.

Keep language measurements unfilled, including uploads and covariates in open code. For eligible society outcomes, see `materials/imputation` for auxiliary coverage before intersection, donor checks, other conditional models and pooling. Preserve original gaps and distinguish scenarios.

## Could a different reading change the claim?

Trace the disputed value to its definition, comment and cited passage. A zero can reflect a coding threshold, uncertainty or limited examples. Does the source explicitly rule out the construction in the relevant context? Numerical influence helps prioritize source reading. Only the source can establish what was reported.

Test the quantity at issue, including a difference between definitions when relevant. Depending on the concern, withhold a record, apply a defensible reading or change a shared conversion throughout its documented scope. Keep the original coding intact and label purely numerical stress tests. Start from all potential members and propagate each decision through every affected link. Rebuild support, weights and denominators for the definitions compared. Separate changes within comparable groups from changes in which groups qualify.

In `research_methods.identification`, use one `Unknown(key, kind, options, rows=...)` per decision. `one_at_a_time(unknowns, evaluate, baseline=original, target=..., assumptions=...)` passes complete assignments to an evaluator returning a scalar or a reason it is undefined. Inspect the baseline and attempts. For interacting decisions, `configurations` can reveal cancellation or amplification missed by single changes. Random exploration reports only the extrema seen. Cite the source for the reading and the applicable method references for the check.
