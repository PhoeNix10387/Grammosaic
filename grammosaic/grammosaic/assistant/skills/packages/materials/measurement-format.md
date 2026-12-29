# Saving a measurement from code

A registered measurement gives each included language or society one value or an explicit missing value. Keep repeated records, many-to-many links, coefficients or regional statistics in a reusable table in `outputs/` with their original keys or positions. Tables and charts require no measurement registration.

Write `outputs/<name>.measurement.json` in the run producing the values. Use its actual file names or mounted paths, variable IDs and object keys. This example converts units.

```json
{
  "inputs": [{"file": "materials.json", "variable_ids": ["source-variable-1"]}],
  "anchor": {"file": "materials.json", "variable_id": "source-variable-1"},
  "coverage": "full",
  "name": "Unit conversion of the original measurement",
  "description": "Divide original values by 1000 and preserve missing input as missing.",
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

## Inputs and meaning

- For frozen `materials` and `observations` name the actual `variable_ids`. Registration requires one adopted column per named measurement in each file, consistent definitions and readings across files, and one source snapshot. Code can analyze parallel readings. For registration from a chosen reading, export it in a separate named file.
- For an `upload`, `artifact` or study `knowledge` table declare `fields` by original header. A temporary personal table cannot support permanent registration. An authorized study copy and a calculation from that copy are needed (`materials/reuse`).
- Declare the actual dependencies. The `anchor` (existing measurement) or `object_source` (external field) identifies recipients. A language summary can use a language anchor and society inputs. Explain the correspondence and distinguish records used from objects receiving a value.
- Describe the observed unit, direct inputs, rule, direction, units, categories and missingness conditions. For `continuous` supply finite numbers, excluding booleans, and empty `categories`. For `nominal` or `ordinal` supply exact string codes and unique entries like `{"code":"a","label":"Category A"}`. Give the intended ordinal `category_order` explicitly. Represent a binary measure by two substantive categories. A model chooses the event separately.
- With `coverage="full"` emit one row per scoped anchor object. With `"subset"` omitted keys lie outside coverage. For an included key with no value emit `null` and a nonempty reason distinguishing missing inputs from domain failures. Never silently substitute zero, means or last observations.
- Report fitted `estimation_members` and `fixed_parameters` with `estimation_status="estimated"` when known. Use `"not_applicable"` for a fixed rule. Omitted status remains `"not_declared"` and omitted members or parameters remain null. Declare `application_members` separately, including attempted objects with missing outputs. Membership lists contain distinct keys in the frozen inputs. The host checks keys. Only the author can attest which records entered estimation.

For shared reduction methods import `fit_reduction_values(columns, numeric, algorithm=...)` and `project_reduction_values(values, parameters)` from `research_methods.reduction`. Align objects across columns and supply numeric flags in column order. Retain axes, parameters and estimation keys for projection. `research_methods.descriptive` and `research_methods.transforms` support weighted descriptions and fixed arithmetic rules. Other justified implementations can use the same declaration.

## Trace external records and contributions

A companion input can be `{"file":"links.csv","record_key":"ID","fields":[{"field":"class_id"}]}`. `record_key` and `object_key` are optional for such inputs. Omit `declared_type` for uninterpreted cells. Distinguish an absent JSON field, null, an empty string and zero. Where documented, supply `definition` and typed `missing_markers` distinct from categories. Partial knowledge may support a coarser distinction. A reliability category can itself be a measurement.

Map `scope_columns` to actual headers for `community`, `variety`, `place`, `observation_period`, `publication_year`, `citation`, `work_id` or `note` as available. A publication year alone cannot date an observation.

Each output value can name its `sources`, for example `{"file":"links.csv","variable_id":"class_id","record_keys":["001","007"]}`. Use one entry per file and variable, with the original header for external fields. Select contributions in one of these ways.

- `record_keys` for unambiguous strings or integers in the declared `record_key` column. With absent or repeated IDs, use zero-based `row_indices` after the mounted table's header. Reordered selections use their own positions.
- `object_keys` for every row of each source key before resolving aliases, or `observation_ids` for exact observations.
- `"scope":"table"` for an entire table or `"scope":"unused"` for an explicitly unused input. Omission leaves contribution unspecified. Verified record existence alone cannot show use.

## External output objects

This example uses canonical language keys from a table.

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

For a language or society axis set `object_key` to the subject column. Repeated subjects are allowed. Map local keys to verified objects with `object_mapping`. With a partial mapping use `coverage="subset"`. Without a mapping the host looks up the keys directly. An external table with exact keys from one frozen anchor population can inherit its identity. Similar names or a shared Glottocode alone cannot establish correspondence.

Original keys take precedence over verified target keys for outputs and declared members. Emit one output per included object after resolving aliases. If records disagree, preserve them and justify any summary. A conflict blocks only that column.

## Save and reuse

For a known declaration in a successful run use `code.save_measurement(run_id, artifact_name)`. It reuses an existing adoption of the same artifact. `code.measurements(run_id)` supplies previews, errors and valid `save_arguments` when needed. Keep the returned `material.id` for exploration. `workspace.transform.read` opens the saved definition, coverage and bindings. Use the original run and join table for contributing rows. Expanding scope cannot create new values. Changed inputs, meaning or parameters need a new artifact.

For an active delegation with a requested shelf item include its current ID and version as `shelf_item` when saving. This selects and reads back the registered adoption. For an already saved measurement use `workspace.delegation.materials` with its exact material ID and measurement identity. Unpinning leaves an adoption available. Check its definition and scope against the request. A CSV, candidate or discussion snapshot alone cannot fulfill that delivery.
