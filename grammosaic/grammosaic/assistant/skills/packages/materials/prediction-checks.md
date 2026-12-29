# What can a prediction check establish?

A new society of a recorded language, a new language, a new family and a new area are different transfer tasks. Match the information available at prediction time, including what could be known about peers. Identify the original target behind repeated language–society pairs.

## Test the intended transfer

`exploration.masked_prediction` compares nearby measured profiles with training frequencies or a median on the same scorable units. Within-group masking tests transfer among peers. Holding out a family or area tests transfer to a new group. Check the classifications used. Compare each protocol with its own baseline because training sizes and scorable populations can differ.

A geographic split can leave shared languages or works in training. Report which groups or sources actually cross the split. Keep all copies of a held-out target out of training. Choose transformations, auxiliaries and tuning solely within training data, repeating selection inside each split.

When comparing predictors, hold the target, test cases and training splits fixed. Inspect which cases and groups improve or worsen, including changes hidden by the net score. Check original codes where the predictions diverge. Splitting a category may introduce a different distinction or reuse the target. A gain for the new predictor need not support the original explanation.

Report scorable and eligible known outcomes, unknown groups, singletons and cases lacking comparable auxiliaries. For categories inspect accuracy and probability error. For numeric values report error in the original units. Use the saved detail reader for consequential groups or cases. Performance on observed members cannot identify the missingness mechanism.

For an estimated contrast, check recovery of that contrast alongside record-level errors. Performance on known observations cannot show that the same conditions hold for unobserved ones. A check leaves original values unchanged. For scenarios involving missing society outcomes see `materials/imputation`.

## Nominate measurements and check leakage

Use catalogues, codebooks and relevant literature to propose coherent candidates. Record the mechanism or documentation effect, source, unit, time and likely availability for unrecorded cases. Check applicability, subsetting, recodings, near copies, common observations, future information and proxy levels. A variable can diagnose recording practice while being unusable for prediction. Training similarity can prompt inspection but cannot decide equivalence.

For a frozen target and nominated columns, `exploration.imputation` in `mode=coverage` shows the eligible population before intersection. Compare it with joint membership. Contrast missing and observed targets on missing auxiliaries, new categories, out-of-range values and distance to the nearest complete observed profile. Profiles are descriptive.

Check derivations in both directions. Follow `definitions_read` and `coding_notes_read` where supplied. In `exploration.sample` with `view=observations`, `note_terms` searches several fields before joint filtering. For coding comments distinguish `comment` from source notes and intersect the records with the target members. Separate search hits from rows inspected. Compare `raw_code` with the interpreted `value`. Follow `original_read` for the exact row, citations and period. If one classification was inferred from the other, identify affected observations and repeat the contrast without them. Common publication or year alone cannot establish shared evidence. Absent matches cannot establish independence. Keep source labels and comments out of blind prediction.

## When a custom test is needed

For a prespecified event with donor selection, bibliography isolation and fallback on common outer folds see `materials/auxiliary-prediction`. For custom procedures with isolated fitting and scoring see `materials/assessment-code`.
