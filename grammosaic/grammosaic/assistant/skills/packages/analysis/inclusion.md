# Study inclusion and coverage

What could have entered this comparison? Source coverage, a matching key, a usable link and an observed value are distinct conditions. Exclusions can overlap. Use the original membership and exclusion records for the analysis in question.

## Compare like populations

For an inclusion rate, define the event and retain every eligible unit in its denominator, including those with no usable outcome. When several contributions represent one language, count entry at the intended unit. Compare included and excluded cases on characteristics observed in both. Show differences by lineage or region where relevant. A table restricted to complete cases cannot establish the chance of entering that set.

## Could recording alone explain the contrast?

Locate the step at issue. A variety may lack a description, a description may lack a diagnostic example, the editor may apply a conditional rule, or a join may exclude a usable observation. Equal coverage can hide different composition. Unequal coverage need not change the contrast. Do not infer the process from the pattern alone.

Choose a comparison that can separate the accounts. For a coding difference, inspect the instructions and comparable examples, then vary the reading on the same objects. For a documentation difference, ask what an independent source or new coding of the omitted objects would have to show. Preserve the original denominator and record what remains unresolvable. When simulating, reproduce the observable margins under each account and compare a prediction on evidence outside those margins. A compatible scenario demonstrates a possibility.

For a fixed, equally weighted eligible group and a binary distinction, `research_methods.diagnostics.recording_profile(eligible_keys, recorded_keys, present=..., absent=..., assumed_total=...)` separates original inclusion from current evidence. Pass keys, including later verified cases in `present` or `absent`. Omit undecided cases from both sets, even if they have a published code. Keep `recorded_keys` fixed. `frame`, `recorded` and `unrecorded` give counts and attainable rate limits. `unresolved_rows` addresses the input order.

By default no missing outcomes are assumed. A proposed integer total for the entire group gives the required counts inside and outside the original records. Each `conditional.endpoints` entry keeps the two recording fractions together. With complete evidence these fractions describe what happened. They do not explain why. A zero denominator has no rate. Compare groups under the same substantive hypothesis, respecting feasible integer counts. For shared facts, changing eligibility or weights use `materials/missingness` instead.

## When would a selection model help?

`research_methods.diagnostics.inclusion_outcomes(eligible_keys, included_keys)` aligns the two sets for a calculation. Entry can be binary whatever the scale of the substantive outcome. A model can describe how inclusion varies with observed characteristics where there is support. A predictor missing for all excluded cases cannot distinguish their propensities. Consider dependence between units and sensitivity to influential weights. Keep the inclusion rule, full denominators and reasons for loss distinct from fitted quantities. See `analysis/diagnostics` for checks of inclusion predictions.

Unequal coverage can matter even when its effect on the answer remains unidentified. A model of entry alone cannot remove selection bias or establish how missing outcomes differ. If adjustment or imputation is warranted, state the additional assumptions and assess sensitivity at the intended target. See `analysis/methods` for society outcome scenarios.
