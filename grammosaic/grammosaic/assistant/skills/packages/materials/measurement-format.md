# Saveable measurements from open code

Obtain actual observations through `code.execute` files of kind `materials` or `observations`, or explicit uploaded CSV/JSON record arrays and saved artifacts. Align by original `object_key` and keep the actual matching basis for cross-source work. Use existing libraries or implement an appropriate method. For the current shared PCA/MCA/FAMD implementation, import `fit_reduction_values(columns, numeric, algorithm=...)` and `project_reduction_values(values, parameters)` from `research_methods.reduction`. The independent `research_methods.descriptive` and `research_methods.transforms` modules also expose weighted descriptions and fixed arithmetic transforms. Use explicit values, units, weights and parameters; material adoption and publication remain workbench operations. Columns must share object order, and numeric must follow column order. Save fitted parameters, axes, and estimation object keys for reuse in projection.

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

- Name only actual dependencies in inputs. To trace each output to contributing records, include its `sources` list. A source names `file` and `variable_id` (use the original field name for uploaded fields), and either `observation_ids` for exact rows or `object_keys` for all observations of the listed objects. Use the source's own keys, including original keys for uploaded mappings. Use multiple IDs for groups. For a whole-table calculation use `"scope":"table"` instead of row selectors. For an explicitly unused input on this output use `"scope":"unused"`. The host checks positions against the frozen files. Which records the program used remains the author's declaration. An anchor locates the output object only. Omitted contributors are unresolved, even if their object keys look alike.
- List the actual observations used under each input file. The anchor identifies the one original object population receiving the result. For a new uploaded field or an output table already containing domain object keys, prefer `object_source` on that table: an unrelated measurement is not needed merely to supply an object axis. A language-level summary of societal measurements may anchor to a real language input and declare the society inputs separately. Matching and supporting files remain in the original run manifest. Explain how cross-source objects were linked.
- With `coverage: "full"`, emit one row for every scoped anchor object. With `coverage: "subset"`, emit only the original anchor keys covered by the result. Omitted keys are outside the saved measurement's coverage. Use an explicit null with a reason for a key that is in scope but has no value.
- `continuous` requires finite numerical values and empty `categories`; booleans, NaN, and infinities are invalid. Nonmissing `nominal`/`ordinal` values are explicit string codes, declared in nonempty `categories` with unique entries such as `{"code":"a","label":"Category A"}`. Ordinal measurements declare category_order explicitly using the category codes. Binary measurements also declare two substantive categories; a specific model selects its event separately.
- Use `null` with a nonempty reason for missing values. Do not silently substitute 0, means, or last observations. Distinguish missing inputs from domain failures by their actual reasons.
- Use a native table or chart for quantities such as model coefficients or regional statistics. Materials require actual language or society identities so that ordinary exploration, processing and analysis can use them. Unmapped external records remain usable in open code and figures. Expanding a measurement's reading scope does not extrapolate or recompute its values.

For an external field include its measured meaning in `definition` when known. Declare special missing tokens as `missing_markers` using their actual input types. Do not list the same code in both missing markers and categories. Partial knowledge may be a meaningful category for a coarser distinction. If the measurement records data quality itself, a reliability category can be an observation.

For an uploaded or saved artifact field, declare its original file, value field and object-key field. Use `object_source` instead of an existing-variable `anchor`; do not invent `variable_ids`. If the original rows already contain actual canonical language keys, declare an identity correspondence without copying a mapping table:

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

The raw file must actually contain the declared columns and rows. Declare input categories for nominal/ordinal fields and preserve missing source values explicitly. Set `object_kind` to `language` or `society`. If keys are original external IDs, provide `object_mapping`: every original raw key maps one-to-one to an actual known canonical object key. Omit the mapping only when every raw key is already such a canonical key; the host verifies this against real objects. Names and shared Glottocodes alone do not establish identity. Output values and estimation/application members still use the original raw keys. The saved product freezes the source SHA, full records and verified mapping. An output table with exact frozen anchor keys can also inherit that anchor's object correspondence, regardless of input order; arbitrary external keys cannot. Unmapped `external` objects cannot be saved to the shelf as domain variables.

After a successful run, `code.measurements(run_id)` returns definitions, available/missing counts, and errors, not the full value table. `code.save_measurement(run_id,artifact_name)` accepts the valid preview’s save_arguments and saves the actual artifact to the material shelf and returns `material.id`; saving the same artifact again reuses that material. Saving does not automatically replace a trial or method, or execute a model.

Confirm the saved definition, coverage, and input bindings with `workspace.transform.read` in its default overview mode. Use `exploration.read` for summaries and selected observations, and code files for full values. For a cross-source derivation, use the original run and its saved join artifact for exact contributing rows. Changed meaning, parameters, or inputs require a new actual artifact.
## Reusable delivery

For a requested code-generated measurement, pass its current delivery item ID
and version as shelf_item to code.save_measurement. The host saves and reads back
the exact ordinary shelf adoption in the same operation. For an already saved
measurement, use its exact material ID and measurement identity with
workspace.delegation.materials. Check the scientific definition and scope against
the request. A CSV or registered declaration alone is not a shelf material.
