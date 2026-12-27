# Saveable measurements from open code

A registered measurement assigns one value or an explicit missing value to each included language or society. For records, repeated observations and many-to-many links, keep a reusable table in `outputs/` with the source record IDs or positions. No measurement declaration is needed to analyze or reuse it.

Use frozen materials, observations, uploads and saved artifacts as inputs. Preserve the matching basis across sources. Use existing libraries or implement an appropriate method. For the current shared PCA/MCA/FAMD implementation, import `fit_reduction_values(columns, numeric, algorithm=...)` and `project_reduction_values(values, parameters)` from `research_methods.reduction`. The independent `research_methods.descriptive` and `research_methods.transforms` modules also expose weighted descriptions and fixed arithmetic transforms. For those reduction functions, align the columns in the same object order and supply numeric flags in column order. Save fitted parameters, axes, and estimation object keys for reuse in projection.

Write `outputs/<name>.measurement.json`. Use logical file names or exact mounted paths issued in the run manifest, and actual variable IDs and object keys. Do not guess paths. For example:

```json
{
  "inputs": [{"file": "materials.json", "variable_ids": ["source-variable-1"]}],
  "anchor": {"file": "materials.json", "variable_id": "source-variable-1"},
  "coverage": "full",
  "name": "Unit conversion of the original measurement",
  "description": "Divide original values by 1000; preserve missing input as missing.",
  "declared_type": "continuous",
  "unit": "thousands of original units",
  "categories": [],
  "estimation_status": "not_applicable",
  "fixed_parameters": {"divisor": 1000},
  "application_members": ["object-1", "object-2"],
  "values": [
    {"object_key": "object-1", "value": 1.5, "reason": null},
    {"object_key": "object-2", "value": null, "reason": "Original input missing"}
  ]
}
```

Actual constraints:

- Open code can analyze parallel material columns from the same measurement. This registration format identifies inputs by file and `variable_ids`, so each declared measurement must have one adopted column in that file. For registration from a chosen reading, export that material to its own named input file. Keep its original object keys and actual adoption; do not silently choose a column by measurement ID.

- Declare substantive value meaning in description and category labels, including direction, direct inputs, rule, units, and missingness conditions. An axis name alone is not a construct definition. Optional processing metadata records the code author's declaration, not independently verified execution: use estimation_status="estimated" with actual estimation_members and fixed_parameters when parameters were fitted, "not_applicable" for a fixed rule, or omit it to retain "not_declared". Undeclared estimation_members, application_members and fixed_parameters remain null. Declare application_members separately from the estimation sample and actual values, including attempted objects with missing outputs. Never populate estimation_members from output coverage alone.

- Name actual dependencies. The `anchor` or `object_source` identifies the objects receiving the output. It says nothing about which records entered the calculation. A language-level summary may use a language anchor and society inputs. Explain the matching basis.
- With `coverage: "full"`, emit one row for every scoped anchor object. With `coverage: "subset"`, emit only the original anchor keys covered by the result. Omitted keys are outside the saved measurement's coverage. Use an explicit null with a reason for a key that is in scope but has no value.
- `continuous` requires finite numerical values and empty `categories`; booleans, NaN, and infinities are invalid. Nonmissing `nominal`/`ordinal` values are explicit string codes, declared in nonempty `categories` with unique entries such as `{"code":"a","label":"Category A"}`. Ordinal measurements declare category_order explicitly using the category codes. Binary measurements also declare two substantive categories; a specific model selects its event separately.
- Use `null` with a nonempty reason for missing values. Do not silently substitute 0, means, or last observations. Distinguish missing inputs from domain failures by their actual reasons.
- Use a native table or chart for quantities such as model coefficients or regional statistics. Materials require actual language or society identities so that ordinary exploration, processing and analysis can use them. Unmapped external records remain usable in open code and figures. Expanding a measurement's reading scope does not extrapolate or recompute its values.

For an external field include its measured meaning in `definition` when known. Declare special missing tokens as `missing_markers` using their actual input types. Do not list the same code in both missing markers and categories. Partial knowledge may be a meaningful category for a coarser distinction. If the measurement records data quality itself, a reliability category can be an observation.

## Record inputs

For uploads and saved tables, use original headers. A companion table can be as simple as `{"file":"links.csv","record_key":"ID","fields":[{"field":"class_id"}]}`. Omit `declared_type` for a raw cell or link with no value interpretation. A table can have repeated or missing IDs. `record_key` and `object_key` are optional here. In sparse JSON, distinguish an absent field from an explicit null, an empty string and a recorded zero.

To trace one output value, its optional `sources` list names the file and `variable_id` (original header for external fields). Select exactly what was used in each source, for example `{"file":"links.csv","variable_id":"class_id","record_keys":["001","007"]}`.

- `record_keys` selects unambiguous IDs in the declared `record_key` column. Preserve exact strings or integers. For absent or repeated IDs use `row_indices`, zero-based in the mounted table after the header. On a reordered CSV selection these are positions in the selection.
- `object_keys` selects every row for each listed source key, before any aliases are combined. `observation_ids` identifies exact observations.
- Use `"scope":"table"` for a whole table or `"scope":"unused"` for an input explicitly unused for that value. An omitted contribution remains unspecified. The host verifies that records exist. Their use is the author's declaration.

## Output objects

Use `object_source` for an uploaded or saved table supplying the output objects, or `anchor` for an existing measurement. Example using canonical language keys already present in a table:

```json
{
  "inputs": [{
    "file": "raw.csv",
    "fields": [{"field": "score", "declared_type": "continuous", "unit": "points"}],
    "object_key": "object_key",
    "object_kind": "language"
  }],
  "object_source": {"file": "raw.csv", "field": "score"},
  "coverage": "full",
  "name": "Original external score",
  "description": "Original score in points, keyed by actual canonical language objects.",
  "declared_type": "continuous",
  "unit": "points",
  "categories": [],
  "values": [{"object_key": "<actual language object key from the file>", "value": 2.5, "reason": null}]
}
```

For a language or society axis, `object_key` names the subject column. It may repeat. Use `object_mapping` for local keys. Several keys may map to the same verified object. With a partial mapping use `coverage:"subset"` and emit only the covered objects. Without a mapping the host looks up the keys directly. An explicit external table containing exact keys from a single frozen anchor population can inherit that population's identity. Similar names or a shared Glottocode alone do not resolve correspondence.

Output keys and estimation/application members can use original keys or verified target keys. Original keys take precedence. Emit one output per included object **after** resolving aliases. If records disagree, keep the underlying rows and decide what summary the question supports. A conflict prevents saving that column only.

To save a known output, use `code.save_measurement(run_id,artifact_name)` and keep the returned `material.id`. This reuses an existing adoption of the same artifact. When you need the available definitions, counts or errors, `code.measurements(run_id)` previews each declaration and supplies `save_arguments` for valid ones.

For further detail on the saved definition, coverage or input bindings, use `workspace.transform.read` in overview mode. Use `exploration.read` for summaries and selected observations, and code files for full values. For a cross-source derivation, use the original run and its saved join artifact for exact contributing rows. Changed meaning, parameters, or inputs require a new actual artifact.

## Reusable delivery

For a requested code-generated measurement, pass its current delivery item ID
and version as shelf_item to code.save_measurement. The host saves and reads back
the exact registered adoption in the same operation. For an already saved
measurement, use its exact material ID and measurement identity with
workspace.delegation.materials. Check the scientific definition and scope against
the request. Unpinning a saved material leaves its adoption available. A CSV,
candidate or discussion snapshot alone cannot fulfill the request.
