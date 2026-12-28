# Comparing sample decisions and checking predictions

Start with the quantity the researcher wants to understand. Identify its unit, target coding, reference group if any, and population. Read the frozen common sample and the meaning of its columns. A comparison of estimates needs the same reading of the target in each sample.

Direct standardization applies the same stratum masses to both groups. Identify whose distribution those masses represent and which strata lack common support. Equal shares for the represented strata describe an average stratum. They do not recover the distribution of every language in the world. Cite the matching method reference separately from the data sources.

## What changes a conclusion?

Start from the finding and its scope. State the event, direction, population, counting unit and denominator. When linking checks across analyses, use workspace.read(part="inquiry") and workspace.inquiry.save with kind="comparison". Attach the question, the finding if any, the reference and all attempted alternatives, including exact result or run sources and failures. A proposal can have no sources yet. Treat a new target as a separate question about the data. Association with an analysis or an available file alone does not show what entered the calculation.

Use exploration.sensitivity for a fixed mean, category share or group contrast on frozen samples or pairing scenarios. Inspect who enters or leaves, changed assignments, values and groups, and weights. Compare both replacement orders on shared units. A difference in attribution signals interaction. Missing support can make only one path or neither path available. Use separate outcome and group measurements even when aliases differ. Distinguish shared exposure, mutually exclusive matches and documented variation within a unit before assigning weights. For other estimators, use research_methods.robustness.Estimand, Scenario and compare_paths in the workspace with actual estimates for intermediate choices. Name jointly varying factors that the evidence cannot separate.

For a fixed exposure contrast add `within: {"by":["family_root","language_area"],"weighting":"equal"}` to exploration.sensitivity; the baseline alone suffices. Use society_area when the location belongs to the society. Trace all_pooled → retained_pooled → within_supported. First the members change, then the aggregation. For language shares also inspect the separate redistributed_path if dropping links changed allocations. The supported population can change. within_baseline_strata fixes the reference strata and their masses. If an arm disappears it is unavailable. Report which strata qualify. The default require_disjoint asks whether the minimum distinct outcome observations can be supplied on both sides at once without reuse. All rows in qualifying strata still contribute. Counting only whether both categories occur can give a larger population. Check strata_ref, observations_ref and exclusions_ref to identify the actual difference. Language-cluster bootstrap intervals elsewhere apply only to the named pooled contrast.

When either side's composition could serve as the reference, use `compare_compositions(group_contrasts(...))` in `research_methods.robustness`. First compare all observations with the retained rows at their original weights. Then hold membership fixed and give both sides the same stratum shares. Check both observed references, side counts and the signs of individual contrasts. Opposing differences can cancel. The symmetric breakdown separates within-stratum and composition terms on that support (Kitagawa, 1955). Neither establishes a mechanism. If allocation changes after omissions, show this step separately on the very same retained records.

Locate which groups supply the comparison and where a disputed choice removes or reweights observations. Read an alternative's `strata_ref` for `support_changes`, including a lost group absent from the new frame. A group retaining both sides can still change internally. Where choices intersect, separate checks can miss a joint change. Recalculate the same quantity under each choice alone and together. Keep actual members, original and revised weights and unsupported cases. Check both orders with `compare_paths` where the target is shared. If the population changes, describe each result at its own scope. Concentration alone does not show the estimate changed.

Use `group_deletions` on `group_contrasts` for influential groups. By default it renormalizes remaining group masses. To evaluate a different estimator, supply `recalculate` on the remaining original positions, returning a reason if its target is lost. Keep the rationale, full range of omissions and whether it was chosen after seeing results. A fraction of reversals is not an error probability.

## Can a paired difference support an interval?

Use the paired language bootstrap only when languages can vary independently. By default both contrast arms vary. For an explicitly fixed benchmark set fixed_reference=true in exploration.sensitivity with a contrast, alternatives and positive bootstrap_replicates. This conditions on the observed reference in each scenario. A small reference group alone does not justify fixing it. Preserve the point estimate when possible. Report successful versus requested replicates, independent languages and original observations by arm. One random language on either side cannot support that interval. An outcome shared across random language clusters precludes this bootstrap (observation_across_language_clusters). Separate identity (subtracting identical scenarios) from collapsed_percentiles and from a model interval.

For individual draws use code.execute. Supply rows with stable unit_key, original outcome_observation, language_id, value, weight and group. Keep assignment_key for changes in pairing. Supply a mapping from alternative names to row lists. In this mean contrast example fixed_reference=True assumes a fixed benchmark. Use False for two sampled groups.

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

Use a descriptive quantity and map baseline, alternative and delta to target descriptions. Delta is alternative minus baseline. Inspect the original rows and multiplicities, fixed rows and failed draws. A failure such as baseline.comparison identifies the missing arm.

## What changes when drawing another sample?

For paired estimators use research_methods.sampling.paired_draws(frame, estimators={label: callback, ...}, baseline=label, target=..., **design). Use the same target and the same draws, retain every rejection or unsupported contrast, and report how often both estimates existed. Save the ordered frame, quota by stratum including required empty cells, shortfall policy and random seed. A scalar quota only addresses observed strata.

Drawing other members from this table tests sensitivity to selection. Uncertainty under shared histories or locations asks what outcomes could vary together on a given design (analysis/design). Balance alone does not remove dependence. If the two checks differ, compare their populations, contrast weights and sources of variation.

Use research_methods.sampling.stratified_draws with a frozen frame, explicit unit, optional family, area or joint strata, quota, repeats, seed and an estimate function taking zero-based positions. All records of a selected unit travel together, including repeats. Return a reason when estimation is impossible. A named rejection rule may enforce design constraints before estimating. Distinguish proposal inclusion, actual frequency, never selected, compulsory and impossible cases. Compare like sizes when attributing a difference to composition. Equal allocation across groups can change the target. The spread concerns this frame and design.

For linked figures, grammosaic.research.sample_views.write_draws(frame, series, quantity=..., targets=...) takes mappings from scheme names to series and targets on a common scale. For deletion checks use write_trials with each group's trials, label, estimate or reason, affected row positions and a precise member_role. For deletions set `excluded=True` and name the omitted group in `member_role`. Pass `language_key_column` and/or `society_key_column` for original keys and `measure` for the chart unit, contrast direction and weighting where applicable. Preserve every attempt. Cite the relevant methods from method_references, including sampling-diversity or stratified-design when used.

## Could other measurements predict a known value?

Read materials/auxiliary-prediction for paired event scores and fallback, or materials/validation for isolated workers and custom scoring. Choose auxiliary measurements available in the intended application, with a scientific reason independent of these test scores. Check their origin and recording practice. A recoding of the target or a lookup that reveals it would make a successful prediction meaningless. Agree on the target unit when several language–society records refer to the same observation; duplicated targets must stay together. Check the actual geographic and family classifications used by the split.

Use materials/validation when several rows can share a source or a language. A geographic split alone need not remove these links. Use exploration.masked_prediction to test known outcomes. Within-group masking asks whether information transfers between members of the same group. Leaving out an entire family or area asks whether it transfers to a previously unseen group. The baseline predicts from training outcomes alone; the auxiliary predictor uses nearby measured profiles. Compare both on the same scorable units in each split. State how many were scorable out of the eligible known outcomes and what happened to unknown groups, singletons or units without comparable auxiliaries. The amount of training data and the scorable population can differ between protocols. Interpret a change against each protocol’s own baseline. For categories consider both classification accuracy and probability error. For numeric values explain error in the target's own units. Follow the saved detail reader for a particular held-out group or case when the difference matters.

Report where auxiliary information helped, where it failed, and for which observed population. Genuine missing cases may differ in their measurements and representation. This check alone neither fills their values nor establishes that missingness is random. If choosing predictors or tuning models by performance, reserve independent outer splits for evaluation.
