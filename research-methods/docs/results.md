# Describing results from a calculation

Any statistical environment can describe the objects it saved. A `.science.json` file is a small, named index into those objects. Preserve original precision, the analysis unit and reference direction in the source. A name identifies a quantity within one set. A matching name in another run is a useful pairing suggestion, never evidence by itself that the quantities are comparable.

## Save a set

Suppose `outputs/estimates.csv` contains columns `mean`, `lo`, `hi` and `n`, and `outputs/eligible.csv` identifies the contributing languages. The first data record estimates an unweighted mean for a specified set of languages. Other runs can consume this record or the exact membership without reconstructing a filter.

```python
from research_methods.results import save_results
from research_methods.method_references import method_references

save_results(
    "outputs/summary.science.json",
    title="Estimated count",
    items=[dict(
        key="count", label="Mean count", kind="estimate",
        unit="counts per language", target="Eligible languages with attested values",
        method="Mean over languages", interval_method="95% percentile bootstrap of languages",
        references=method_references("bootstrap"),
        source=dict(file="estimates.csv", rows=[0]),
        fields=dict(point="mean", lower="lo", upper="hi", unit_count="n"),
        relations=[dict(role="members", source=dict(file="eligible.csv"))],
    )],
)
```

In R, the workbench supplies the location of the [standalone writer](../src/research_methods/results.R), which uses `jsonlite`. Outside the workbench, [set both file paths](../README.md#installation) before starting R. The R helper preserves arrays such as a one-element row selection. It checks result keys but leaves detailed item validation to the reader. The Python writer validates the result structure before writing. Neither writer verifies the files addressed by an item.

```r
source(Sys.getenv("RESEARCH_RESULTS_R"))
save_results("outputs/summary.science.json", "Estimated count", list(list(
  key="count", label="Mean count", kind="estimate",
  unit="counts per language", target="Eligible languages with attested values",
  method="Mean over languages", interval_method="95% percentile bootstrap of languages",
  references=method_references("bootstrap"),
  source=list(file="estimates.csv", rows=0L),
  fields=list(point="mean", lower="lo", upper="hi", unit_count="n"),
  relations=list(list(role="members", source=list(file="eligible.csv")))
)))
```

## Compare the records behind two estimates

Use `keep_calculation=True` in [compare_sensitivity](sensitivity.md) to retain the rows counted by the point estimator. Missing outcomes, zero weights and rows outside the contrast are excluded. A fixed reference still contributes to the point. Each alternative records the paired interval design and, when draws were generated, the generator, seed and number of repetitions. The baseline point alone has no unique paired draw plan.

```python
import json
from pathlib import Path
from research_methods.results import save_results
from research_methods.sensitivity import compare_sensitivity

# baseline and revised contain rows with stable unit_key, language_id, value and weight.
fit = compare_sensitivity(
    baseline, {"revision": revised}, target_key="count", statistic="mean",
    bootstrap_replicates=1000, seed=42, keep_calculation=True,
)
endpoint = fit["alternatives"]["revision"]
interval = endpoint["bootstrap"]["alternative"]["interval"]
if interval:
    endpoint["lower"], endpoint["upper"] = interval
Path("outputs/fit.json").write_text(json.dumps(fit, allow_nan=False), encoding="utf-8")
at = "/alternatives/revision"
save_results("outputs/count.science.json", title="Weighted count", items=[dict(
    key="count", label="Mean count", kind="estimate",
    source=dict(file="fit.json", pointer=at),
    fields=dict(point="estimate", **(dict(lower="lower", upper="upper") if interval else {})),
    interval_status="reported" if interval else "unavailable",
    relations=[dict(role="calculation", source=dict(file="fit.json", pointer=at + "/calculation"))],
)])
```

For other estimators, save a `research_methods.results.Calculation` as JSON and link one such object per point via the same relation. Supply a flat `statistic` mapping describing the quantity and one `members` entry per contributing record. Each entry needs a unique string or composite string `unit_key`, the original `value` and a positive finite `weight` before normalization. Optional fields include `group`, `language_id`, `assignment_key` and `observation`. Use flat `interval` and `randomness` mappings for known settings. Keep the draw frame, failures and exclusions separately. A paired change depends on both endpoints.

The workbench compares sorted keys, keyed weights and complete keyed contributions independently of row order. Replacing a key changes the keyed weights even when all weights are one. A missing comparison is unknown. The digests describe the script's evidence. They cannot establish that a script used the listed records, that identifiers denote the same entities across sources or that a resampling design is appropriate.

## Method references in Python and R

Both examples attach the entry for the bootstrap procedure to the item's `references` field. State the resampled units, any pairing and the confidence level in `interval_method` and link saved repetitions separately when available. A reference for resampling supplies no evidence that the particular languages were independent.

For a [worked spatial example](dependence.md#method-references), `method_references("typology-settings")` returns records for the versioned author script, the paper and its erratum. Asking for either `typology-spatial` or `typology-erratum` also appends the missing companion. Cite both when discussing the analysis. In Python, `reference_by_url` resolves only the specified source and preserves older unversioned links.

Both helpers use the same [catalogue](../src/research_methods/method_references.json). They retain the first occurrence of each requested key and reject unknown keys. R reads the path from `RESEARCH_REFERENCES` in the workbench. Elsewhere supply `catalogue="path/to/method_references.json"`. Pass the returned list directly, even for one key. For an uncatalogued source supply a record with `citation`, `url` and `supports`, identifying the exact step supported. Give a data source its own citation and link the underlying observations through `relations`. Preserve source edition, record IDs and the coding used to determine eligibility. When a judgment relies on a reading of the cited work, record the edition and passage separately. A database citation alone identifies the source named by the database.

## Address and interpretation

For an estimate with a defined contrast, use `focal` and `reference` for the two populations or conditions and `contrast` for the operation and direction. Use `target` for the quantity of interest, `scope` for eligibility or averaging restrictions, and `weighting` for the contribution rule. These optional descriptions travel with a selected point. A shared label does not establish equivalence across revisions.

When the source already contains a ratio, map `numerator` and `denominator` to original count fields, or `numerator_weight` and `denominator_weight` to their weight sums. For contrasts use the `focal_` and `reference_` prefixes for each side. Use `fit_count` and `average_count` separately for model predictions. A median or a prediction has no implied fraction. Field mappings describe the original values, with no automatic division, scaling or change in sign. The exact manifest item and its original source remain available when citing a single field.

- Each item has a unique `key`, a reader-facing `label`, a descriptive `kind` and a `source`. A design, fitted object, draw set, diagnostic, score, estimate or visualization can each be named. Keep files in their native format. Reading a binary fit still requires the program that understands it.
- A location uses `file` relative to the output directory and optionally a prior `run_id` in the same study. Select distinct zero-based CSV records after the header by `rows`, or one JSON location by `pointer` using [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901). An empty pointer denotes the whole JSON document. Omit both selectors for the whole file.
- `fields` maps roles to column or object names at one record. Scalar content is read directly. Use `contrast`, `scope`, `unit`, `target` and `method` to distinguish the population, estimand, reference and calculation. Include the interval level and procedure in `interval_method`. A relation contains `role`, `source` and optional `note`. Use separate relations for eligible records, contributing units, numerator, denominator or paired draws when these differ.
- For an unusable point specify `point_status` as `no_finite_estimate`, `not_converged`, `not_estimable` or `unknown`. A usable point can coexist with an `unsupported` or `unavailable` interval. Distinguish this from `not_requested`. A numeric string does not establish convergence. Preserve raw numbers at the source.
- A diagnostic identifies the affected aspect (`point`, `interval`, `membership`, `prediction`, `calculation`, or `unknown`), a `message`, optional `severity` and optional source. Place messages without a verified assignment in the run's `unassigned` array.

The workbench resolves each item independently. Missing records or unsupported locations are reported alongside readable items. A partially readable set remains inspectable, including the original description. Reusing a selection preserves its source order in the submitted list and records the selection alongside the frozen input.

Copy column names and JSON keys exactly into `fields`, including any leading or trailing spaces. In R, both `fields` and `labels` accept named vectors or named lists, for example `fields=c(point=" mean")` and `labels=c(point="Mean count")`. Result keys must be distinct after trimming whitespace.

## Check simulation accuracy for a reported contrast

When using Markov chain Monte Carlo, retain chain and draw indices after warmup. Compute both predictions and their difference within each joint draw. Check sampler warnings and look at the chains for the reported difference as well as for influential parameters. Rank-normalized split R-hat evaluates agreement between chains. Effective sample sizes for the bulk and the relevant quantiles help assess simulation accuracy. These diagnostics measure properties of the simulation, independent of the number of languages or societies in the study. [Vehtari et al. (2021)](https://doi.org/10.1214/20-BA1221).

For example, let `delta` be a two-dimensional NumPy array of paired differences ordered by chain and draw. To check the endpoints of an equal-tailed 95% interval in the workbench environment, use `arviz.ess(delta, method="tail", prob=(0.025, 0.975))`. This returns the smaller of the two quantile effective sample sizes. Use `method="quantile"` with a single probability to inspect each one separately. Change the probabilities when the reported endpoints change. [ArviZ array interface](https://python.arviz.org/projects/stats/en/stable/api/generated/arviz_stats.base.array_stats.ess.html).

## Preserve joint draws under a per-file limit

A posterior comparison needs the same draw for every component of a contrast. To write named NumPy arrays without thinning or reducing precision, keep axis definitions and settings alongside an indexed set.

```python
import numpy as np
from research_methods.array_files import load_arrays, save_arrays

# Small example with one chain, two draws and two languages.
effects = np.array([[[0.2, 0.4], [0.1, 0.5]]])
divergences = np.array([[False, False]])
language_codes = np.array(["A", "B"])
index = save_arrays("outputs/fit", {
    "effects": effects,
    "diverging": divergences,
    "language": language_codes,
})
restored = load_arrays(index)
```

The parent directory must exist. Choose a fresh prefix. The writer creates numbered NPZ parts and finishes with `fit.arrays.json`. It respects the smaller of the requested `max_bytes` (default 16 MiB, minimum 4096 bytes) and the process file-size limit. Each array is stored in C order and can span several parts. Part numbers have no statistical meaning. Use numeric, Boolean, datetime or fixed-width string arrays. Convert object columns to a suitable dtype explicitly, retaining missingness separately where needed.

Move the index and all its parts together with their original basenames. `array_manifest(index, content)` checks the index layout and returns the declared shapes and part identities without opening the parts. `load_arrays` also checks sizes, digests, dtypes and lengths before returning a dictionary with the original shapes. Keep model settings, units, chain order, parameter labels and observation identifiers with the analysis. This binary storage index and a named scientific result set serve different purposes.
