# Diagnosing sample losses

Preserve gaps in language measurements, including uploads and predictors used to study societies. Use observed values, bounds or source evidence. Only eligible society measurements can be imputed.

## Explain the selected loss

For a missingness chart, use `exploration.missing_records` with the exact `selection_ref`. Count selected candidates, distinct identified languages, societies and links on the displayed population. Several societies can share one language. Losing one link need not remove that language. A society without an assignment cannot identify a lost language.

Use `view=members` for names or `view=records` for original observations when the cause needs checking. Preserve competing records for ambiguous identities. Distinguish absent rows, blanks, structural inapplicability, unresolved keys, missing correspondences, undefined transformations and scope exclusions. If the source only records “unknown”, the cause remains unknown. Count members once per joint combination. Affected columns and distinct reasons are different counts, and marginal causes can overlap.

For group losses, use `view=groups`. Reconstruct the chart from `displayed_comparison` within each family or area. `selected_not_included / eligible` measures complete loss in the wider population. A selected link can disappear while other societies still contribute for that language. Use `sample_record_read` to follow a selected member back to the frozen sample. Name the classification and keep unassigned members visible where relevant. A high rate in a tiny group is weak evidence of a general difference. Coverage alone cannot establish a missingness mechanism.

## What could still change the judgment?

Represent each uncertain fact once across all occurrences, including shared language values. A recorded range may settle a coarser question. Preserve equality at thresholds where possible. Distinguish uncertain applicability, genuine absence, conflicting evidence and disputed links. Separate unlisted objects from uncertainty inside the frame. Explain where a defensible frame or domain is lacking. Observed extrema need not be physical or definitional limits.

Choose a method in `research_methods.identification` for the target and restrictions.

- `configurations` enumerates finite alternatives, including joint restrictions. Rebuild membership, weights and denominators whenever they depend on the assignment.
- `linear_bounds` gives exact extrema for a linear quantity with independent interval limits. `ratio_bounds` needs additive contributions by choice with nonnegative denominator contributions.
- Keep feasible but undefined cases separate. Random draws describe only the assignments tried. State which restrictions allow a reversal. Cite the methods used. `grammosaic.research.identification_views.write_ranges(frame, labelled_results, title=..., unit=...)` links extremes and alternatives to original positions without changing observations.

For a discrete society target use an eligible `prediction_frame` and `society_frame` (`materials/imputation`). Check `audit.summary.original_target_audit` and the definitions. A recorded absence of an institution may be a valid code outside a conditional denominator. Distinguish event, other eligible categories, inapplicable codes, scope exclusions and unresolved eligibility.

On one `Population` call `event_bounds(event=[...], inapplicable=[...], members=unit_ids, missing_applicability="unknown", target=..., assumptions=...)` per group. Use `"known"` for established eligibility or supply the unresolved keys. `ratio_difference(reference=..., comparison=..., target=..., assumptions=...)` requires independent choices across arms. Shared uncertainty needs joint calculations. Retain both fractions at attainable endpoints. The direction can be settled while the magnitude remains uncertain.

## Which source check could resolve the question?

Trace the code back to what could actually be observed. Look at positive examples, explicit denials and gaps where they distinguish readings. Preserve the construction, variety, period, edition and search scope. An inaccessible work, no example found in a passage and an explicit grammatical restriction support different claims. If an editor groups them together, test the reading on the original units. See `analysis/inclusion` for predictions under rival recording processes.

Choose cases for the question. A targeted counterexample can settle an absolute claim. Its frequency in a purposive search cannot estimate the population error rate. For that aim define the population at risk, audit criterion and chance of selection before inspecting answers. Retain every sampled unit, including inaccessible or inconclusive checks. Explain coverage, nonresponse and any adjustment assumptions. Never silently replace failures with available items.

For a probability sample, `plan = research_methods.sampling.draw_units(frame, unit=..., strata=..., quota=..., repeats=1, seed=...)` draws whole units. Save the selection before checking sources with `grammosaic.research.sample_views.write_review_draw(frame, plan, target=..., purpose=...)`. Join later evidence by the text key `unit` in `review.units.csv`. Use `inclusion`, not proposal chances or realized frequencies. Blank means unknown, zero means no chance. Keep answers and evidence separate from the draw.

Compare single and joint checks on the same remaining possibilities. Consider which answers narrow the range, settle an open direction or distinguish explanations. Include effort, access, overlapping facts and relevant groups. Frequencies require an explicit joint model to represent probabilities.

For full enumeration or exact ratio bounds, use `study = Verification(domain)` and `study.assess(*checks)` from `research_methods.verification`. A `Check(name, keys, cost, access, group)` can resolve several facts. For ratios the solver enumerates only the queried answers and reoptimizes the rest. Keep the queried set tractable. Save label-to-tuple plans with `grammosaic.research.verification_views.write_checks(frame, study, plans, title=..., unit=..., cost_unit=...)`.

Check the original edition, wording, variety, example and coding conditions. `study.revise(Finding(source, status, note, facts, check=...))` returns a new state. Only documented facts adopted in the study qualify for `status="adopted"`. The calculation cannot confer adoption. `unavailable`, `uncertain`, `conflict` and `proposed` preserve findings without narrowing the set. Compare the trajectory, preserve earlier results and reassess the remaining checks. Rebuild the frame or domain if eligibility changes.

For fallible lookups and a fully enumerated, defined target, `study.uncertain(model=..., weight=...)` starts a hypothetical plan. Use `SourceModel(check, availability, accuracy)` with defensible retrieval and joint correctness assumptions. `plan.assess(source)` compares expected squared error reduction and cost. `plan.suppose(source, answer)` updates only that scenario. The model assumes independent retrieval, conditionally independent sources and uniform errors among other joint replies. Vary uncertain rates and account for common provenance. Report where the choice changes. Without such grounds, compare conditional ranges and access.
