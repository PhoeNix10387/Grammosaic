# What claim does this check address?

Consider the observed patterns a fit might obscure. In `inquiry.questions`, the relevant findings and their `read` actions can reveal a correction, a pending objection or an important distinction omitted from the predictors. A check suggested by the same data is exploratory evidence of fit. Assess existing checks before deciding whether any new calculation is needed and authorized.

## Can the calculation support this precision?

Locate warnings, retries and final status for the fit. Distinguish numerical approximation, finite simulation error and posterior uncertainty. Near a consequential boundary, inspect the unrounded estimate, quantile convention and endpoint precision. A direct marginal can help when it represents the same quantity. A change in whether an interval includes the reference can leave the estimated direction unchanged.

For MCMC, preserve post-warmup draws by chain. Check warnings, chain agreement and simulation error for the reported contrast as well as the parameters. Evaluate tail precision at the actual endpoints. For a chain-by-draw NumPy array and a central 95% interval use `az.ess(delta, method="tail", prob=(.025, .975))` in ArviZ. Effective draws describe simulation precision independently of the study sample size.

## Does the model reproduce the observations?

Compare a group's effect with the overall effect to identify a reversal. A deviation from a fitted expectation may instead reinforce the overall direction. Show both sides of the comparison where the distinction matters.

Compare like units, coding, denominators and weights. If earlier findings used a wider sample, check whether the pattern holds on fitted members before attributing a discrepancy to the model. Use `code.artifact` for missing details. Saved probabilities allow comparisons in expectation. Only simulated outcomes support a claim about replicated observations.

- A prior predictive check uses the generative model before fitting to responses. Priors on selected coefficients alone describe only part of that model. With the R components from `analysis/regression`, `source(Sys.getenv("RESEARCH_PRIOR_R"))` provides `regression_prior_draws(z, n, seed, ...)`. Specify scales and ordered thresholds as needed.
- For posterior checks reuse saved joint replicates, verifying keys and order. A new authorized replication must include observation noise and the intended dependence. In Python, `research_methods.diagnostics.replicate` expects joint draws of the linear predictor that already include latent dependence. `replication_checks` can examine groups, locations or inclusion indicators (see `analysis/inclusion`). Retain unclassified units and identify undefined statistics.
- `research_methods.predictive.check_replications(observed, replicated, replication_keys, statistic)` takes a keyed observed mapping, a draws-by-unit matrix with its column keys and a finite scalar statistic. Its intervals describe replicated statistics. An individual interval offers no simultaneous coverage guarantee across many groups.

Opposing discrepancies can cancel in totals. For a contrast, examine both sides and their difference within each replicate. Residual clustering by lineage or location may matter. Explain whether a discrepancy limits the fitted average, its application to a subgroup or a broader inference. Consider the contribution of poorly described groups and extrapolation. A discrepancy alone cannot quantify bias in another estimand.

## What would be new at prediction time?

Distinguish replication with fitted group effects from prediction for an unseen family or location. Define the unit, the groups withheld together and the information available for training. Choose the score for the quantity predicted. For example, the Brier score evaluates held-out categorical probabilities. Cite the sources for the split and the score separately when recommending both.

### Leave-one-out approximation

Use likelihood contributions for the intended holdout unit. For the shared R regression, `regression_log_likelihood(draws)` gives one column per language. After `source(Sys.getenv("RESEARCH_VALIDATION_R"))`, call `psis_loo(log_lik, observation_keys, chain_id=...)` for MCMC or supply `r_eff` instead when justified by the draw mechanism. Align observation keys and named efficiencies with the columns. A correct total can hide swapped contributions. Inspect Pareto k and explain the effect of problematic observations. If the approximation is unreliable, consider direct refits or grouped validation where the predictive question warrants them.

### Explicit holdouts

In `research_methods.holdouts`, `Holdout(name=..., blocks=["area"])` holds out whole areas. A second blocked field removes training rows sharing that field with the held-out units. A design using `within=["area"]` requires training peers in the same area. Use `audit` to measure overlap without imposing a restriction and `purge_links` for shared sources or related units.

For authorized refits, pass `plan = split_records(rows, unit=..., target=..., design=..., audit=...)` directly to `research_methods.evaluation.refit_folds(X, y, plan, fit=..., predict=..., log_score=..., task=...)`. Fold labels alone train on the entire complement and lose extra exclusions. Key X and y by original unit. Learn preprocessing and selection inside fit on training data. Predict from test features alone. Inspect the returned folds for training, held-out and removed keys and `scores.refit_support["ineligible"]` for unscored cases. See `materials/assessment-code` for process isolation. A split alone establishes no predictive performance.

For each fitted fold, check actual IDs with `audit_holdout(rows, unit=..., design=..., train=..., tuning=..., test=...)`. Supply `tuning=[]` only when there was no tuning. Include anyone used to learn transformations or select features. Compare `planned_train` and `planned_test` separately. Use `audit_links` to inspect shared sources without declaring them forbidden. A group label in the test set can be unseen even though its source informed training. Missing rosters leave leakage unresolved. Matching rosters cannot detect preprocessing performed on future outcomes.

Check which keys identify works, passages and observations. For a CLDF Source cell, `research_data.citations.cited_works(cell)` returns local bibliography IDs without page locators. Use the same bibliography or reconcile identities first. Retain raw passages. For multiple required sources preserve unresolved links, even alongside known ones. Shared works flag possible dependence. Different IDs or missing references cannot establish independence.

### Comparing predictions

For aligned pointwise leave-one-out rows, see the direct `paired_elpd_difference` call in `analysis/methods`. For grouped tests keep each actual `fold` with `key`, `y` and `log_score` in `Scores(task, points, method)`. A split by group tests transfer to unseen groups. Even a split with one row per group does not establish independent observation-level uncertainty.

Compare with a training-only baseline on the same outcome, scale, held-out members, information and weighting. `research_methods.evaluation.compare_scores(baseline, candidates)` pairs one marginal log score per unit using saved Scores and their PredictionTask. A larger log predictive density favors the model assigning more density to the observation. State the subtraction direction. Keep uncertainty paired at the appropriate holdout unit, respecting dependence among its records. Present incompatible tasks separately.

`regroup_scores` contrasts equal-unit and equal-group means on fixed predictions. Reweighting language holdouts by family cannot simulate withholding a family. Explain which population each average represents. For a workbench comparison, `grammosaic.research.prediction_views.write_score_comparison(result, baseline=..., title=...)` links results to contributions and available fold evidence.
