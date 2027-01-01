# Comparing sample decisions

To test a finding, hold the target reading, observation unit, direction and intended population fixed. Explain who actually contributes to each estimate. A changed outcome or contrast answers a different question.

## Which choices matter?

Use `exploration.sensitivity` for a fixed mean, category share or group difference across frozen samples, pairing scenarios or weighting rules. Use distinct outcome and grouping measures even if their names differ. Check whether repeated links represent shared exposure, mutually exclusive matches or documented variation within a unit before assigning weights.

Trace entries, losses, changed assignments, values, groups and weights. Compare both replacement orders on shared units. Different attributions signal interaction. Missing support can leave only one path or neither. Where choices intersect, test each alone and together. Keep actual members, original and revised weights, and unsupported cases. For other estimators use `Estimand`, `Scenario` and `compare_paths` from `research_methods.robustness` with actual estimates at intermediate steps. Name any factors the evidence cannot separate.

When linking checks across analyses use `workspace.read(part="inquiry")` and `workspace.inquiry.save` with `kind="comparison"`. Link the question, finding if any, reference and attempted alternatives to their exact results or runs, including failures. A proposal may lack sources. File availability alone cannot establish use.

## Features with different coverage

For a multi-feature claim, keep a row per feature even when one side has no observation. Give each contrast its direction, raw numerators and denominators, relevant uncertainty and a way back to the examples. A category mean can hide cancellation or a single dominant comparison. Check whether the same group supplies both sides.

`research_methods.feature_support.feature_partitions` applies named exclusion rules to the original frame. Preserve source presence, observed codes and applicability as separate facts. Compare each feature on its own eligible rows, the intersection needed by the question, and the original rows it loses. Inspect joint reasons for losses. Reuse the positions in `group_contrasts` before changing weights. A different eligibility rule or a new target distribution can change the answer even with identical coding.

## Support and composition

For a fixed exposure contrast, add `"within":{"by":["family_root","language_area"],"weighting":"equal"}` to `exploration.sensitivity`. The baseline alone suffices. Choose `society_area` for a social location. Trace `all_pooled` → `retained_pooled` → `within_supported`. The first step changes membership and the second changes aggregation. Check `redistributed_path` separately when dropping links changes language shares.

By default `require_disjoint` tests whether the minimum distinct outcome observations can be supplied simultaneously on both sides without reuse. Mere presence of both categories can admit more strata. All rows in qualifying strata still contribute. `within_baseline_strata` holds the reference strata and masses fixed and can become unavailable if an arm disappears. Inspect `strata_ref`, `observations_ref` and `exclusions_ref`. An alternative's `support_changes` can include a lost group absent from its frame. A retained group may still change internally.

Direct standardization uses common stratum masses for both arms. Name the population they represent. Equal masses describe an average supported stratum. When either arm could be the reference, use `compare_compositions(group_contrasts(...))` in `research_methods.robustness`. Compare the full sample with retained rows at original weights, then standardize on that support. Check both observed compositions, arm sizes and individual contrasts. Opposing effects can cancel. The symmetric breakdown separates within-stratum and composition terms (Kitagawa, 1955). Neither establishes a mechanism. Show any reallocation after omissions on the same retained records.

For influential groups, use `group_deletions` on a `group_contrasts` result. By default it renormalizes remaining masses. For another estimator, `recalculate` takes remaining original positions and returns an estimate or failure reason. Report the rationale, full range of omissions and any selection after seeing results. A reversal fraction cannot estimate the probability of error.

## Paired language bootstrap

Use this interval for the named pooled comparison only when languages can vary independently. Both arms ordinarily vary. For a scientifically fixed benchmark set `fixed_reference=true` with a contrast, alternatives and positive `bootstrap_replicates`. This conditions on the observed reference in each scenario. Small size alone cannot justify fixing it.

Report successful and requested replicates, independent languages and original observations by arm. A single language in a resampled arm cannot support that interval. An outcome shared across random language clusters precludes this bootstrap (`observation_across_language_clusters`). Preserve supported point estimates. Distinguish identical scenarios, `collapsed_percentiles` and model intervals.

For individual draws, supply rows with stable `unit_key`, original `outcome_observation`, `language_id`, `value`, `weight` and `group`. Keep `assignment_key` for pairing changes. Map alternative names to row lists. This mean contrast assumes a fixed benchmark. Set `fixed_reference=False` for two sampled groups.

```python
from research_methods.sensitivity import compare_sensitivity
from grammosaic.research.sample_views import write_draws

result = compare_sensitivity(rows, alternatives, target_key=target,
    contrast=(reference, comparison), bootstrap_replicates=repeats,
    seed=seed, fixed_reference=True, keep_draws=True)
boot = result["alternatives"][name]["bootstrap"]
if "trace" in boot:
    trace = boot["trace"]
    write_draws(trace["frame"], trace["series"], quantity=quantity, targets=targets)
else:
    print(boot["status"])
```

Map `baseline`, `alternative` and `delta` to descriptive targets. Delta is alternative minus baseline. Inspect original rows, multiplicities, fixed rows and failed draws. A failure such as `baseline.comparison` identifies the missing arm.

When attributing a change to a group, state the comparison behind the number. A term in a decomposition of a joint change generally differs from removing that group alone and recomputing denominators. For a claim about removing particular groups, recompute that omission.

## Drawing other samples

`research_methods.sampling.stratified_draws` takes a frozen frame, explicit unit, optional family, area or crossed strata, quota, repeats, seed and an estimate function taking zero-based positions. All records of a selected unit travel together, including repeats. A named rejection rule can enforce design constraints. Return a reason for impossible estimates.

For paired estimators use `paired_draws(frame, estimators={label: callback, ...}, baseline=label, target=..., **design)` from the same module. Compare on common successful draws and report how often both estimates existed. Preserve rejected attempts and unsupported contrasts. Save the ordered frame, random seed, shortfall policy and quotas including required empty cells. A scalar quota covers only observed strata.

Distinguish proposed inclusion from actual frequency, including never selected, compulsory and impossible cases. Compare like sizes when attributing changes to composition. Equal allocation can change the target. This spread describes selection under the stated design. Shared histories and locations also induce dependence on a fixed design (`analysis/design`). Balance alone cannot remove it.

For linked figures, `grammosaic.research.sample_views.write_draws(frame, series, quantity=..., targets=...)` maps scheme names to series and targets on one scale. Use `write_trials` for deletion trials with group, label, zero-based rows, estimate or failure reason, `excluded=True` and a precise `member_role` naming the omitted group. Pass original `language_key_column` or `society_key_column` where available and `measure` for unit, direction and weighting. Cite the methods used, including sampling-diversity or stratified-design where relevant.
