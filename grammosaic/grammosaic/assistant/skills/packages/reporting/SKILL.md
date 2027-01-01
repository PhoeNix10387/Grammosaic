# Explain a finding or deliver a report

Explain a selected result in discussion at its recorded scope. For comparisons, identify the reference population, direction and denominator. Explain how uncertainty affects the answer. Use `reporting/report` for standalone writing, revisions and publication. Drafting, proposing changes and publishing a checked edition are separate actions.

## What does a rate compare?

A whole-sample proportion, a subgroup's shift from that baseline and a difference between groups use different denominators. The baseline includes the subgroup. Name both sides and say which is subtracted. Keep the original unit and weighting visible. A weight sum alone cannot tell the reader how many languages contributed. For model-based differences and their uncertainty see `analysis/interpretation`.

Reuse a comparison from the original result or a saved finding. When recording a new key comparison from CSV evidence, use `key_comparisons` on the finding. Bind exact count cells or count matching rows for an unweighted rate. For a weighted rate, give `weighting` and bind both numerator and denominator to the actual weight-sum cells.

When unit evidence is available, `member_source` links one original CSV row per eligible unit. Use stable keys, including both IDs for a pair. Supply `weight_column` for weighted comparisons. Apply common restrictions in `where`. A single proportion needs no group filter, a baseline shift needs a focal filter and a group contrast needs two disjoint filters. Retain the same target only while population, measurements, event and reference agree. Consider whether changing weights changes the target. Totals alone cannot identify membership changes or their cause.

## What changes the reading?

Put adverse evidence beside the inference it affects. Explain which observation still stands and which interpretation needs revision. Distinguish an author's account, an expert decision and your inference. Link a reading of one figure to that figure and a synthesis across figures to the analysis (see `workbench`).
