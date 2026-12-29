# Estimating a quantity with missing society outcomes

Only impute eligible society measurements. Preserve language gaps, including in uploads, covariates and open code. For language targets use coverage, source checks, bounds or masking known values. `exploration.imputation` returns coverage alone for these targets even when asked to analyze.

Separate unrecorded applicable outcomes from structural inapplicability, unresolved eligibility, conflicting observations and scope exclusions. Use the frozen target and nominated columns under their intended scopes before intersecting complete rows. Check what a missing value would mean on the original unit.

When support is unclear, compare observed and missing targets with `mode=coverage`. Inspect group coverage and links behind consequential losses. Nominate auxiliaries with a plausible connection to the target or its documentation. Check definitions, periods and origins for equivalent coding, reverse derivation and information available only after observation (`materials/prediction-checks`). Compare defensible alternatives when periods or sources cannot be aligned.

To assess an auxiliary, align observed values on the intended units before intersection. `research_methods.missing.auxiliary_coverage(observed_target, eligible_missing_target, observed_by_auxiliary)` takes two disjoint collections of unit keys and a mapping from each auxiliary to its usable keys. It counts overlap separately for observed and eligible missing targets. Check source independence and support in the groups where the model would be used.

## Equal-society means and shares

`mode=analyze` makes repeated donor completions for a mean or the share at one substantive original `event` code. Preserve its scalar type. Keep ordinal labels unless equal intervals have independent support. Choose `donor_group` for matching and `variance_cluster` separately for dependence.

Use `prespecified` for a justified joint set of auxiliaries. With `training_ranked` a single addition competes with the baseline formed from `required_predictors` and the donor group. Check `supported_count` and `paired_loss` against `paired_baseline`. Winning requires improvement on at least two paired inner scores and complete baseline support. Failure to win may reflect limited support. `materials/auxiliary-prediction` covers nested event comparisons with fallback.

The bundled check masks known outcomes and relearns the procedure within each training fold. Inspect `prediction_check.purge_links` and `population.validation_links`. Shared languages or works on those axes exclude training records. Missing required links leave cases outside the test. Fold recipes reveal what the selection procedure used. Its score cannot be assigned to the single predictor chosen on all observations.

Compare donor and naive scores on identical held-out units, including within-family and held-out-family or area performance. Check denominators and probability calibration or numeric prediction interval coverage. Keep observed, tested, scored and completed populations separate. Good scores on known records cannot establish the mechanism for gaps.

Compare the observed estimate and denominator with the pooled estimate on observed plus supported missing units. Identify uncertainty and unsupported units even if little changes. Test plausible departures for missing cases via `sensitivity_shift` in numeric units or `sensitivity_log_odds` for an event. Donors cannot generate categories absent from their pool. A shift that cannot affect any recipient supplies no robustness evidence. Keep simulated values and donors in separate scenarios with the originals intact.

## Other comparisons in code

For a different estimand, weighting, joint missing outcomes or model, use the actual research inputs and hold the scientific target fixed across completions. For one society target mount a `prediction_frame` with `population=eligible`. In `grammosaic.research.completion_views` use `p = society_frame(record, kind=..., levels=...)` with original levels for discrete targets. Exclude `source_missing_markers`.

- `p.complete_case()` and `p.weighted(by=[...])` return individual scenarios. `p.donors(...)` and `p.conditional(...)` return sequences. For training-ranked donors, a `selection_design` of type `research_methods.holdouts.Holdout` can test the intended transfer using original group and link fields.
- For conditional models inspect `details.prediction_support` per unit. `support="marginal"` can relax joint coverage. A prediction outside the training row space separately needs `allow_prior_extrapolation=True` and a defensible prior. Compare that assumption with supported cases and report failures.
- Use `research_methods.completion_analysis.analyze(scenario, estimand=..., event=..., cluster=...)`. For a conditional share, retain a valid observed category marking inapplicability in the model. Specify original `event=[...]` and `inapplicable=[...]` codes for analysis. Recompute each side's denominator per completed set. Pool the individual estimates. Dividing averaged counts changes the estimand. A group contrast built into completion cannot independently confirm that relation.
- For fixed denominators use `attainable(analysis, assumptions=...)` from the same module for a share. Supply scientifically justified `limits` for a numeric mean. For variable applicability see `materials/missingness`. A fixed roster range and a sampling interval answer different questions.
- Compare scenarios on one original frame with `grammosaic.research.completion_views.write_completions(analyses, title=..., unit=..., bounds=..., notes=...)`. Distinguish observed counts, weight sums and simulated average event counts. Name the uncertainty source and cite the methods used.

### Other completion models and scalar pooling

For other estimands or models, consider substantive predictors, the outcome where appropriate for inference, interactions, dependence and categorical support. For a numeric target, `statsmodels.imputation.mice.MICEData` offers chained equations with predictive mean matching. Missingness tied to unobserved values needs an explicit sensitivity assumption. Explain how varying it affects the answer.

For Rubin pooling, estimate the same scalar in each completed dataset on a common approximately normal scale and retain its within-dataset variance. In `research_methods.missing`, use `pool_scalar_estimates(estimates, variances, estimand=target, complete_df=df)` with finite complete-data degrees of freedom when available. `compare_complete_and_imputed(complete_estimate, complete_variance, pooled, same_target=...)` keeps the complete-case and pooled estimates distinct. Check whether the populations differ and report within- and between-imputation uncertainty. Pooling cannot choose a missingness model or reconcile unrelated targets, differently oriented PCA axes, marginal interval endpoints or individual posterior draws.

## Wholly missing society groups

For a binary event with fixed eligibility use `event_frontier(p, event=event, threshold=.5)` from `research_methods.completion_groups`. Report the observed numerator and denominator, attainable limits and additional events needed to reach and to exceed the threshold. Null means impossible. Weighting within a wholly missing group has no support. Downstream clustering cannot restore shared variation lost by individual donor draws.

Where extrapolation is justified, state why the groups are exchangeable and choose pre-outcome strata constant within each group. Otherwise retain the bounds. The example assumes a binary society frame `p`, groups nested in regions, complete work and language links, one typed event and a justified correlation. Use actual fields and assumptions, a nonnegative integer seed and descriptive strings for `rationale`, `quantity` and `title`.

```python
from research_methods.completion_groups import group_scenarios, validate_groups
from research_methods.completion_analysis import analyze
from grammosaic.research.completion_views import write_completions

options = dict(group="group", strata=["region"], event=event, rationale=rationale,
               correlation=.25, sensitivity_log_odds=1, seed=71, imputations=50)
checks = validate_groups(p, purge_links=["source_works", "linked_languages"], **options)
model, whole, shifted = group_scenarios(p, **options)
individual, = p.donors({"region": "categorical"}, event=event, seed=71, imputations=50)
arms = [p.complete_case(), p.weighted(by=["region"]), individual, model, whole, shifted]
results = {s.method: analyze(s, event=event, cluster="group", estimand=quantity) for s in arms}
write_completions(results, title=title, unit="share", threshold=.5, group_validation=checks)
```

The multilevel beta-binomial model assumes noninformative group size and a fixed intraclass correlation. Vary the correlation and missing-group log odds. A zero shift returns two scenarios. Whole donors require exchangeable member positions and at least two same-size training groups per cell. Both procedures require groups to be wholly observed or wholly missing. Report unsupported groups and preserve the event type and direction across procedures.

Use the same frame, including exclusions and missing groups, for bounds and holdouts. Only recorded groups supply scores. Verify shared links before omitting any purge field. A held-out group can lose training groups through shared evidence.

## Calibration with known truth

Use independent simulated frames with the generating mechanism, target and procedure settings documented. For a single method pass `calibration_by_method={label: calibration(pairs, estimand=quantity)}` to the writer with the exact analysis label. Import `calibration` from `research_methods.calibration`. Each pair holds truth and an intact `analysis.summary`, including failures. Keep each method, event direction and sensitivity setting separate. `paired_calibration` compares procedures on matching replications.

Compare bias, interval width, failures, conditional coverage and coverage across all attempts. Include Monte Carlo error. Vary group size, dependence and missingness mechanisms. A single roster or held-out prediction score cannot establish interval coverage. Keep simulation evidence distinct from scientific adoption.
