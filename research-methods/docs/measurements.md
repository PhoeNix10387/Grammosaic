# Measurements and sampling

## Description, transformation and dimension reduction

Import these functions directly from `research_methods`. The caller defines eligibility, handles missing values and supplies weights with an explicit interpretation.

Keep category codes in their original scalar types. Integer `1`, string `"1"`, Boolean `True` and floating-point `1.0` are four distinct codes. NumPy scalars match their native equivalents. This rule applies to distribution rows, ordinal ranks, contingency selectors, saved categorical features and ordinal responses supplied to Python likelihood and replication functions. A display label can repeat. Pass a Python sequence or an object array for mixed codes, since a previously coerced array has already lost the distinction. Python mappings can also collapse equal keys such as `1` and `True` before a function sees them. When an output requires a mapping with those original keys, such as contingency margins, the function rejects the collision. Choose explicit distinct codes and retain a source key table in that case.

- `weighted_distribution(kind, rows, *, category_labels=None, display_order=(), category_order=None)` takes finite values with finite, nonnegative weights. The `valid_units` count is the number of rows supplied, including repeated contributions and zero-weight records. Only positive weights contribute to the numeric range, histogram and population moments. With no positive weight, numeric summaries are undefined (`None`) and the histogram is empty. Cumulative ordinal proportions require a `category_order` with unique ranks covering every positive-weight category. An unranked category has no cumulative proportion. `display_order` controls presentation even when it differs from the ranking. Cumulative proportions always follow `category_order`.
- `inverse_empirical_quantile(values, p)` returns the first positive-weight value whose cumulative weight reaches the requested fraction, without interpolation. Scaling all weights by the same positive factor preserves the result. Empty and zero-mass inputs return `None`.
- `weighted_contingency(rows, row_order, column_order)` takes triples of row category, column category and finite nonnegative weight. Each axis retains the first occurrence of a requested label and appends other observed labels in input order. To subset a table, subset the input records before computing its denominators. Joint, row-conditional and column-conditional proportions each use the corresponding total. A zero denominator yields `None`.
- `WeightedContingency(rows)` indexes the same triples in one pass. A row is one contribution in the supplied sample, including repeated records and zero-weight observations. `t.cell(x, y)` returns the weight and the three proportions without expanding the table. `t.indices(row=x, column=y)` gives the numerator positions. Use only `row=x` for the row denominator, only `column=y` for the column denominator and no argument for the joint denominator. Positions are zero-based, in input order, and refer to the original weights. The corresponding sums are `t.row_totals[x]`, `t.column_totals[y]` and `t.total`. `t.table(row_order=(), column_order=())` expands all cells. Supply observed category codes after dealing with applicability and missingness. The component does not infer a sampling design or independent units.
- `numerical_value(kind, value, *, multiplier=1.0, offset=0.0, cutpoints=(), function='ln')` applies a fixed affine transformation, binning rule or numeric transformation (such as a logarithm). With `kind="bin"`, a value equal to a cutpoint goes into the lower bin. Bin codes are strings starting at `"1"`. Descriptive histograms use a square-root rule capped at ten bins, with interior boundaries assigned to the upper bin and the maximum included in the final bin.
- `formula(expression, size)` compiles arithmetic over constants and ordered inputs `x1` through `xN`. `composite_value(mode, values, *, weights=())` supports `sum`, `mean`, `weighted_mean`, `count`, `any` and `all`. Values and weights may be single-pass iterables. Both the weighted sum and its denominator use `math.fsum`. The last three modes require binary inputs, and `any` and `all` return string codes.
- `fit_reduction_values(columns, numeric, *, algorithm, names=None, category_labels=None)` fits PCA, MCA or FAMD in the supplied column order. It gives each row equal weight and returns serializable encodings, population scales, loadings, inertia and warnings about adjacent tied eigenvalues. Standardization uses `ddof=0`. The largest absolute loading sets the positive direction of each axis. Directions within a tied eigenspace can vary across numerical environments.
- `project_reduction_values(values, parameters)` projects a complete observation with the saved encoding and loadings. Unknown categories and nonfinite projections raise `ValueError`.

An exactly constant numeric column has population SD zero and cannot enter a standardized reduction. Tiny representable differences can still define a component. Numeric features retain the `origin` nearest zero in the observed range and the mean `offset` relative to that origin. The projection uses `((x - origin) - offset) / scale` to preserve increments when the mean falls between representable values. The `center` field gives the mean in original units. No downstream computation can recover variation already lost when measurements were rounded or converted to floating point.

## Sample selection and missing data

Define the eligible population and inclusion event, then compare characteristics observed for both included and excluded units. Those comparisons can inform the choice of a selection model.

Use `research_methods.missing.auxiliary_coverage(observed_target, eligible_missing_target, observed_by_auxiliary)` to check support before imputation. Supply two disjoint collections of unit keys and a mapping from each auxiliary name to the keys with a usable auxiliary value. Choose the analysis unit and resolve correspondence first. Omit structurally inapplicable units from both groups. The result gives both group sizes and, for each auxiliary, its observed count within each group. Totals across auxiliaries can overlap. The counts measure availability. Predictive value needs independent evaluation.

In `research_methods.missing`, `pool_scalar_estimates` applies Rubin's rules to estimates of the same scalar target across imputations. `compare_complete_and_imputed` supports comparison with a complete-case analysis. Choose the imputation model for the study and identify any change in the population represented by the estimates.

## Method references

Inspect overlapping or dependent source definitions before combining features. [Graff et al. (2025)](https://doi.org/10.1038/s41597-024-04319-4).

PCA and MCA use established factor-analysis constructions. FAMD combines numeric and categorical features on a common scale. The package fixes its own normalization, sign convention and treatment of ties. [Lê, Josse & Husson (2008)](https://doi.org/10.18637/jss.v025.i01), [Pagès (2004)](https://numdam.org/item/RSA_2004__52_4_93_0/).

Observed coverage describes selection. An assumption about the missing-data mechanism is needed for inference about unobserved values. Scalar pooling and finite-sample reference degrees of freedom have separate derivations. [Rubin (1976)](https://doi.org/10.1093/biomet/63.3.581), [Rubin (1987)](https://doi.org/10.1002/9780470316696), [Barnard & Rubin (1999)](https://doi.org/10.1093/biomet/86.4.948).

The inverse empirical distribution gives the type 1 sample quantile for equal weights. The package uses normalized cumulative weight when observations have unequal weights. Compensated accumulation keeps a quantile on the correct side of a boundary when one group’s weight is distributed among many observations. The probability must lie in [0, 1]. [Hyndman & Fan (1996)](https://doi.org/10.1080/00031305.1996.10473566).


## Original object identity and paired contributions

The functions in `research_methods.alignment` preserve the supplied populations. They do not choose between competing matches or infer an analysis unit.

- `language_identity_edges(left, right)` takes two iterables of records with `object_key` and `glottocode`. A match requires one original on each side at the same nonblank code. Whitespace-only codes count as missing, and blank object keys are invalid. A repeated observation of one object contributes only one key. Ambiguity, unmatched originals and missing codes remain explicit. Repeated conflicting codes for an object are invalid.
- `audit_join(rows, *, language_key="language_object_key", society_key="society_object_key", language_population=None, society_population=None, support_key=None, weight_key=None)` counts linked and unlinked rows, distinct pairs, duplicates and languages linked to more than one society. Optional populations are original object keys. Missing weights remain missing. A support flag is true, false or unknown. A row with two recorded endpoints counts as paired even when it is not supported. The audit describes all rows received, including duplicates and excluded rows. Restrict the input explicitly when auditing a specific contribution set.

For example, suppose two society records reuse one observation of language A. A third society has a link to B but lacks an applicable measurement. The audit preserves all three links. Count the original observations separately using the identifiers retained at the join.

```python
from research_methods.alignment import audit_join

rows = [
    dict(language="A", society="s1", observation="a1", usable=True),
    dict(language="A", society="s2", observation="a1", usable=True),
    dict(language="B", society="s3", observation="b1", usable=False),
]
audit = audit_join(rows, language_key="language", society_key="society", support_key="usable")
assert audit["common_rows"] == 3
assert audit["support"]["supported"]["common_rows"] == 2
assert len({r["observation"] for r in rows if r["usable"]}) == 1
```

Use a source, edition and observation ID together if a table combines datasets. A repeated language can also have several distinct observations. Retain their dates, varieties and other scope information when [assessing comparability](regression.md).
