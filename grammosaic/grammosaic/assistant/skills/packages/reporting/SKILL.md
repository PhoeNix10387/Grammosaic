# Explain a finding or deliver a report

For a follow-up, answer from the selected result at its recorded scope. Explain the reference population, direction and denominator. Show how uncertainty bears on the comparison. An observation, an author's account, an expert decision and your interpretation can support different parts of the answer. Repeated descriptions of the same observation share one evidential basis.

Use `reporting/report` for standalone writing, revisions and publication. A request to explain a result can be answered in discussion. Drafting a report, proposing a change and publishing a checked edition are separate actions.

## What does a rate compare?

A whole-sample proportion, a subgroup's shift from that baseline and a difference between groups use different denominators. The baseline includes the subgroup. Name both sides and say which is subtracted. Keep the original unit and weighting visible. A weight sum alone cannot tell the reader how many languages contributed. For model-based differences and their uncertainty see `analysis/interpretation`.

Reuse a comparison from the original result or a saved finding. When recording a new key comparison from CSV evidence, use `key_comparisons` on the finding. Bind exact count cells or count matching rows for an unweighted rate. For a weighted rate, give `weighting` and bind both numerator and denominator to the actual weight-sum cells.

When unit evidence is available, `member_source` links one original CSV row per eligible unit. Use stable keys, including both IDs for a pair. Supply `weight_column` for weighted comparisons. Apply common restrictions in `where`. A single proportion needs no group filter, a baseline shift needs a focal filter and a group contrast needs two disjoint filters. Retain the same target only while population, measurements, event and reference agree. Consider whether changing weights changes the target. Totals alone cannot identify membership changes or their cause.

## What changes the reading?

If a new finding changes the interpretation, preserve its evidence and qualifications at the relevant question. A correction can leave the original calculation valid. Link a reading about one figure to that figure and a synthesis across figures to the analysis (see `workbench`). Explain what still holds, which alternative remains open and what could distinguish it when that matters to the answer.
