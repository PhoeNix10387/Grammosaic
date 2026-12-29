# Study inclusion and coverage

What could have entered this comparison? Source coverage, a matching key, a usable link and an observed value are distinct conditions. Exclusions can overlap. Use the original membership and exclusion records for the analysis in question.

## Compare like populations

For an inclusion rate, define the event and retain every eligible unit in its denominator, including those with no usable outcome. When several contributions represent one language, count entry at the intended unit. Compare included and excluded cases on characteristics observed in both. Show differences by lineage or region where relevant. A table restricted to complete cases cannot establish the chance of entering that set.

## When would a selection model help?

`research_methods.diagnostics.inclusion_outcomes(eligible_keys, included_keys)` aligns the two sets for a calculation. Entry can be binary whatever the scale of the substantive outcome. A model can describe how inclusion varies with observed characteristics where there is support. A predictor missing for all excluded cases cannot distinguish their propensities. Consider dependence between units and sensitivity to influential weights. Keep the inclusion rule, full denominators and reasons for loss distinct from fitted quantities. See `analysis/diagnostics` for checks of inclusion predictions.

Unequal coverage can matter even when its effect on the answer remains unidentified. A model of entry alone cannot remove selection bias or establish how missing outcomes differ. If adjustment or imputation is warranted, state the additional assumptions and assess sensitivity at the intended target. See `analysis/methods` for society outcome scenarios.
