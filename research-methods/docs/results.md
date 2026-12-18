# Describing results from a calculation

Any statistical environment can describe the objects it saved. A `.science.json` file is a small, named index into those objects. Preserve original precision, the analysis unit and reference direction in the source. A name identifies a quantity within one set. A matching name in another run is a useful pairing suggestion, never evidence by itself that the quantities are comparable.

## Save a set

Suppose `outputs/estimates.csv` contains columns `mean`, `lo`, `hi` and `n`. The first data record estimates an unweighted mean for a specified set of languages. Other runs can consume this record or the exact membership without reconstructing a filter.

```python
from research_methods.results import save_results

save_results(
    "outputs/summary.science.json",
    title="Estimated count",
    items=[dict(
        key="count", label="Mean count", kind="estimate",
        unit="counts per language", target="Eligible languages with attested values",
        method="Mean over languages", interval_method="Percentile interval",
        source=dict(file="estimates.csv", rows=[0]),
        fields=dict(point="mean", lower="lo", upper="hi", unit_count="n"),
        relations=[dict(role="members", source=dict(file="eligible.csv"))],
    )],
)
```

In R, the workbench supplies the location of the standalone writer. The same result can also be written with an ordinary JSON encoder.

```r
source(Sys.getenv("RESEARCH_RESULTS_R"))
save_results("outputs/summary.science.json", "Estimated count", list(list(
  key="count", label="Mean count", kind="estimate",
  unit="counts per language", target="Eligible languages with attested values",
  method="Mean over languages", interval_method="Percentile interval",
  source=list(file="estimates.csv", rows=0L),
  fields=list(point="mean", lower="lo", upper="hi", unit_count="n"),
  relations=list(list(role="members", source=list(file="eligible.csv")))
)))
```

## Address and interpretation

For an estimate with a defined contrast, use `focal` and `reference` for the two populations or conditions and `contrast` for the operation and direction. Use `target` for the quantity of interest, `scope` for eligibility or averaging restrictions, and `weighting` for the contribution rule. These optional descriptions travel with a selected point. A shared label does not establish equivalence across revisions.

When the source already contains a ratio, map `numerator` and `denominator` to original count fields, or `numerator_weight` and `denominator_weight` to their weight sums. For contrasts use the `focal_` and `reference_` prefixes for each side. Use `fit_count` and `average_count` separately for model predictions. A median or a prediction has no implied fraction. Field mappings describe the original values, with no automatic division, scaling or change in sign. The exact manifest item and its original source remain available when citing a single field.

- Each item has a unique `key`, a reader-facing `label`, a descriptive `kind` and a `source`. A design, fitted object, draw set, diagnostic, score, estimate or visualization can each be named. Keep files in their native format. Reading a binary fit still requires the program that understands it.
- A location uses `file` relative to the output directory and optionally a prior `run_id` in the same study. Select distinct zero-based CSV records after the header by `rows`, or one JSON location by `pointer` using [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901). An empty pointer denotes the whole JSON document. Omit both selectors for the whole file.
- `fields` maps roles to column or object names at one record. Scalar content is read directly. Use `contrast`, `scope`, `unit`, `target` and `method` to distinguish the population, estimand, reference and calculation. Include the interval level and procedure in `interval_method`. A relation contains `role`, `source` and optional `note`. Use separate relations for eligible records, contributing units, numerator, denominator or paired draws when these differ.
- For an unusable point specify `point_status` as `no_finite_estimate`, `not_converged`, `not_estimable` or `unknown`. A usable point can coexist with an `unsupported` or `unavailable` interval. Distinguish this from `not_requested`. A numeric string does not establish convergence. Preserve raw numbers at the source.
- A diagnostic identifies the affected aspect (`point`, `interval`, `membership`, `prediction`, `calculation`, or `unknown`), a `message`, optional `severity` and optional source. Place messages without a verified assignment in the run's `unassigned` array. Give each method reference a `citation`, `url` and specific `supports` statement.

The workbench resolves each item independently. Missing records or unsupported locations are reported alongside readable items. A partially readable set remains inspectable, including the original description. Reusing a selection preserves its source order in the submitted list and records the selection alongside the frozen input.
