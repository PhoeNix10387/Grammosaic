# Meaning of derived measurements

Choose a transformation for its measurement or design implications. Binary regression requires no normality of X. Explain the distinctions preserved and lost by merging categories, choosing events, scoring, reversing, changing units or thresholding. Ordinal status establishes order without equal spacing. For ln or log10 check the domain and explain proportional changes on the original scale.

Differences, ratios, proportions, counts, sums and weighted means need coherent constructs and compatible units. Preserve direction, denominators, weights and completeness conditions. For 0/1 inputs, any, all and sums answer different questions. Missingness handling can change the definition. No transformation can recover distinctions absent from the source.

## Apply or inspect a rule

Use `materials.transform` with saved material IDs in scientific input order. To process a retained working copy pass its exact `input_materials`. Otherwise the current adoptions apply. The built-in operation requires distinct measurements. For parallel readings of one measurement, explore side by side, transform separately or analyze in code. See `materials/measurement-format` for registration.

Define each output by its unit of observation, category labels or numerical meaning, scale, direction, direct inputs, rule and missingness conditions. Use the derived measurement itself downstream. Follow direct inputs for earlier steps.

`workspace.transform.read` opens the saved definition, parameters and estimation and application counts. Fixed rules have `estimation_status=not_applicable`. For code-generated measures, unknown declarations stay `not_declared` or null. Neither attempted outputs nor usable scores establish who entered estimation.

For before/after distributions, failures and availability transitions over the recorded application population, use `reading=comparison`. Follow `rows_read` and a selected `row_read` to the saved values, raw codes and observations. Use data exports for full calculations.

## Interpret a reduction

Choose PCA for continuous inputs, MCA for categorical inputs or FAMD for mixed data where scientifically justified. Built-in fits require compatible source objects, table, unit and collection, with complete unambiguous fitting records. Standardized PCA variance, raw MCA indicator inertia and mixed FAMD structure describe inputs. Their shares do not explain variance in Y.

Inspect `workspace.reduction.read` for the exact fit. Name or reverse an axis from its loadings and category contributions. Separate fits may differ in sign. Within delegated work, select interpretable, stable axes with `materials.reduction.select`. A saved axis describes these inputs and this fit. A general latent construct requires additional evidence.

Selecting axes or changing display scope leaves fitted parameters and estimation membership intact. Project with the saved parameters. Preserve undefined values for categories they cannot represent. A different estimation population, measurement meaning or parameter choice calls for a new product.
