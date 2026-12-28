# What should the fitted model be able to explain?

Before interpreting the estimate, identify an observed pattern whose omission could change the answer. Check the question and relevant branches in `inquiry.questions`. Follow their `read` actions for findings and originals when needed. Respect corrections, pending reviews and the scope in which each finding was made. A distinction established earlier can matter even when the fit combines its categories or omits it entirely. A check chosen from the same data is exploratory evidence of fit.

## Can the calculation support this level of precision?

Locate warnings, retries and final status for the specific fit. Separate numerical approximation from finite simulation and posterior uncertainty. Near a consequential boundary, inspect unrounded estimates, the quantile convention and the precision of the reported endpoint. Compare a direct marginal when it represents the same quantity. A change in whether an interval includes the reference can leave the estimated direction unchanged. Attribute discrepancies only to factors isolated by the comparison.

For MCMC, preserve chains and draws after warmup. Check sampler warnings, chain agreement and simulation error for the reported contrast as well as the parameters. Evaluate tail precision at the actual interval endpoints. For a chain-by-draw NumPy array, ArviZ requires explicit probabilities, e.g. `az.ess(delta, method="tail", prob=(.025, .975))` for a central 95% interval. Effective draws measure simulation precision, separate from the study sample size.

## Does the model reproduce the relevant observations?

Use `code.artifact` to trace the saved fit to its units, outcome coding and results. Recompute the earlier pattern on the fitted members, with the relevant denominators and weights. Reuse saved joint replicate outcomes, checking their keys and order. For a new posterior replication include observation noise and the intended dependence. If only probabilities were saved, identify what can be checked in expectation. Replicated observations require a separate, authorized simulation.

Compare each side and their contrast within each replicate. Opposing discrepancies may cancel in totals. For dependence, consider residual clustering within lineages or locations. In Python, `check_replications(observed, replicated, replication_keys, statistic)` in `research_methods.predictive` accepts a keyed observed mapping and a draws-by-unit matrix. Its intervals describe replicated statistics. Preserve missing support and undefined statistics. A single interval has no simultaneous coverage guarantee across many groups.

Explain which claims the discrepancy limits. Distinguish an observed gap, a model-based average for a particular composition and its application to a subgroup. Assess whether that average relies on extrapolation or a mix of poorly described groups. A replication discrepancy alone cannot quantify bias in another estimand.

## What conditions does the check cover?

For prior checks, source Sys.getenv("RESEARCH_PRIOR_R") with the regression components. Use explicit prior scales and thresholds as appropriate. In Python research_methods.diagnostics supplies replicate, replication_checks, and inclusion_outcomes. Match group assignments and locations to the observed unit. A correct overall rate can conceal group-level failure. Preserve unclassified units and undefined statistics. State which assumptions an observed inclusion analysis cannot identify.

A prior check draws from the specified generative model before using responses to fit it. A prior on selected coefficients alone gives limited information about the full response distribution. For posterior checks compare like units and conditions. A fitted-sample replication with observed group effects answers a different question from prediction for a new family or location.

For out-of-sample prediction, specify what is held out and what information remains available. In R, source `Sys.getenv("RESEARCH_VALIDATION_R")` and call `psis_loo(log_lik, observation_keys, chain_id=...)` for MCMC or explicitly supply `r_eff` when justified by the draw mechanism. Use the fitted likelihood contributions for the intended holdout scheme. Keep observation keys and named efficiencies in likelihood column order. A correct total can hide swapped contributions. Inspect Pareto k before interpreting scores. If the approximation is unreliable, consider direct refits or grouped cross-validation where the predictive question warrants it. Compare scores only for the same outcome, units and predictive task.

For held-out categorical outcomes, distinguish the split design from the choice of probability score. If recommending both, cite the source for each choice. The Brier score evaluates predicted probabilities on the held-out cases.

### What would be new at prediction time?

Define the observation unit, the groups withheld together and which related records could still inform training. In `research_methods.holdouts`, `Holdout(name=..., blocks=["area"])` holds out whole areas. Adding a second blocked field also removes training rows sharing that field with the held-out area. `within=["area"]` instead needs peers in the same area. Use `audit` to measure overlap without requiring or forbidding it. Use `purge_links` for shared source IDs or multiple related units.

For authorized refits, pass `plan = split_records(rows, unit=..., target=..., design=..., audit=...)` directly to `research_methods.evaluation.refit_folds(X, y, plan, fit=..., predict=..., log_score=..., task=...)`. Key X and y by original unit. Learn preprocessing and selection inside fit on training data. Predict from test features alone. A fold label alone trains on the entire complement, losing extra exclusions. Check actual training, held-out and removed keys in the returned folds and unscored cases in `scores.refit_support["ineligible"]`. A split alone establishes no prediction performance. For independently isolated workers use materials/validation.

Compare the same outcome, scale, held-out members, available information and weighting. Compare candidates with a training-only baseline within each task. Use `research_methods.evaluation.compare_scores(baseline, candidates)` with a PredictionTask and saved Scores. It pairs one marginal log score per unit. `regroup_scores` contrasts equal-unit and equal-group means on fixed predictions. Explain which population each describes. In the workbench `grammosaic.research.prediction_views.write_score_comparison(result, baseline=..., title=...)` links results to contributions and available fold evidence. Keep different prediction tasks side by side.

For held-out log scores, explain which comparison the sign favors and what a larger score means under this scale. Keep uncertainty paired at the appropriate holdout unit and preserve dependency across its records. Reaggregating results by family after leave-one-language-out evaluation does not simulate withholding a family. Preserve problematic observations and state whether approximation warnings affect the conclusion.
