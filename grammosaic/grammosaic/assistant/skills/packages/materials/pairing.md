# Investigating language–society correspondences

A recorded decision, a correspondence in scope and a pair with all required values have different denominators. Count source objects at their published levels (`language_object_levels`). A stable total can hide a language leaving and a dialect entering.

For multiple links ask what repeats. Joint environments may call for a justified exposure summary. Competing assignments call for alternative links and a sensitivity comparison. Within-language heterogeneity requires local evidence for the varieties and periods compared. Keep plausible readings open when records cannot distinguish them. Splitting a language's weight limits repetition but cannot supply independent local outcomes. Check social collections separately. In diagnostic groups `dplace_xd_id` is a cross-reference, not proof of identity. Compare `dplace_focal_year` with the measured value's `observation_time` before claiming contemporaneity.

## Inspect the frozen assignment

Use `exploration.pairing` with the full paired `sample_ref`.

- `view=quality` identifies the matching source, society collection and table. Find a `society_key` by `search` or `quality_group`.
- `view=evidence` with that key distinguishes the frozen `sample_member.language_key`, `chosen_language` and `sample_member.fixed_match` from the installed `selected_language` and candidate `fixed_adoption`. A sample can choose a different language or withhold a link. An incomplete candidate page cannot settle the assignment. Compare the society's classification, candidate relationships, distances between published locations, `society_record._source_row` and `glottocode_comment`.
- `view=languages` compares `baseline` and `selected` society keys for each object. Supply `selected_scenario` for an alternative, including one adopted for this question. Restrict `codes` to anchor language columns to include unpaired objects of a category. `language_group=lost_some` retains a link, `lost_last` loses all links, and `lost_joint` loses the last usable pair even if links remain. See `unavailable` for reasons.

In `measurement_evidence.materials[column_id]` check object keys and exclusions. `no_corresponding_object` means the link supplied no object. `no_observation` means the object lacked that measurement. A recorded unknown still has a row. Follow `candidate_read` for formation or `observations` for source version, table, `location.ordinal`, observation ID, notes and period. A society's focal year, observation period and publication year can differ. A shared work key within a snapshot can signal shared documentation across pages. For a variety outside joint support use `exploration.sample` with the full sample, `view=observations` and original `object_key`.

## Hold links fixed or test an alternative

When changing measurements, `matching_language_source` chooses Grambank or WALS among selected sources. The default prefers Grambank when both are present. To reuse decisions, pass `pairing_from={"sample_ref":"…"}` to `exploration.form` or inside `exploration.read`'s `query`. Add `scenario_ref` there for a saved alternative from the same sample. Keep the same society collection and language source, with a selected column from that source. Across releases the workbench verifies the links and candidates used. New societies outside the saved table remain unassigned. Compare a fresh matching separately if its domain or basis changed.

Previously missing values do not erase decisions. `matching.retained_decisions` counts decisions in the new scope, including withheld links. Societies `outside_table` remain unassigned. Eligibility, values and joint membership are evaluated anew.

Use `exploration.pairing_compare` to test exact assignments alone or simultaneous reasoned changes to named societies. `language_key=null` withholds a link. `based_on` carries forward other edits from an alternative of the same sample for a targeted comparison. Distinguish changing the join source from changing the assigned language or its contribution. Competing assignments represent one society.

Only the researcher can adopt a question's alternative. Check `view=alternatives` on the original sample for adopted, deferred, rejected and tested alternatives. Further comparisons leave the decision intact. Withdrawing the active alternative restores the original assignment. Resolve keys from records. Ask about unresolved linguistic judgments that would change the interpretation.

With the `scenario_ref` inspect changes, group coverage and reweighting of other societies sharing a language. `view=impacts` traces affected work. Distinguish affected and restored uses. Sharing a file or profile alone cannot show an estimate changed. For a fixed share, mean or group difference use `exploration.sensitivity` (`materials/sample-sensitivity`). For other calculations mount `pairing_scenario` in `code.execute`. Each non-null `member` on either side contains its values and weight. Retain the original result when recalculating a current claim.

## Evaluate combinations in code

Mount the full `common_sample` with `members` or `equal_language` weighting. Use `grammosaic.research.pairing_trials.PairingTrials(sample, choices, scenarios=[alt], forbidden=[({"A":"x","B":"y"},reason)])` with actual names and incompatible combinations. A choice maps options to simultaneous edits, for example `{"A":{"original":{},"alternative":alt["changed_links"],"withhold":{society:None}}}`. Keep edits to a given society in one choice. Withhold existing members directly. For new endpoints supply mounted scenarios once per proposed alternative.

Call `trials.compare(lambda view: statistic(view["members"]), target=..., assumptions=...)`. Rebuild groups and both denominators from each reweighted view. Return a reason string for unsupported contrasts. Each `result.cases` entry gives options in choice order, state, reason and value. Recover feasible rows with `trials.view(trials.plan.assignment(dict(zip(choices,case.options))))`. Keep evidence and counts per case. Using `draws` and `seed` explores possibilities without guaranteeing bounds. Averaging requires a justified joint probability law and reliability assessment.

For an uncertain social field form the base without requiring it. Mount eligible originals separately, match by society, measurement, period and observation, and verify versions. In `trials.propagate(resolve, target=..., assumptions=...)` return a `research_methods.identification` range for the same target, for example from `configurations`, or a reason. Include only uncertainties active under each assignment. Recompute eligibility, weights and geographic support per completion. Preserve trials, inner cases and failures. Use `research_methods.robustness.compare_paths` with actual intermediate calculations. `materials/prediction-checks` covers common masked tests across assignments.
