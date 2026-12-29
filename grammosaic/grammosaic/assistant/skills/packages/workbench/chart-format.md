# Native charts over saved CSV data

Use `chart.save` with a saved `run_id` to create or revise a chart without repeating a calculation. Open the full `chart.save` contract by name for new `key_comparisons` or `chart.contributions`. An authorized script producing new data can write both the CSV and a `*.view.json` file under `outputs/`. Paths in that file are relative to `outputs/`. A null source `run_id` uses the run owning the chart.

## File example

Replace the example names, headers and selection with the actual saved records.

```json
{
  "title": "Measurement distribution in selected societies",
  "description": "Each mark represents a society in the saved data.",
  "chart": {
    "kind": "bar",
    "source": {"run_id": null, "artifact_name": "records.csv"},
    "x": "society",
    "y": "value",
    "x_label": "Society",
    "y_label": "Actual measurement unit",
    "measure": {"unit": "value"}
  },
  "primary": true,
  "selections": [
    {
      "id": "society:actual-key",
      "label": "Original society name",
      "unit": "society",
      "sources": [{"run_id": null, "artifact_name": "records.csv", "row_indices": [0]}]
    }
  ],
  "replaces": null
}
```

For `chart.save`, send `category_labels` and `group_labels` as lists of `{value,label}` pairs and `group_keys` as `{value,key}` pairs. Contribution groups and category labels also use label pairs. The saved file uses maps for these fields.

## Axes and quantities

Use exact CSV headers for `x`, `y` and optional `group`. Keep unrounded values in the CSV. Use readable labels that identify measured boundaries, groups and units. Specify each row's sample size when it varies. Explain residual categories and keep unavailable observations distinct.

- `bar` and `point_interval` show x categories down the page and numerical y values horizontally. Compact previews can rearrange them. Refer to marks by label. A point interval needs real `lower` and `upper` columns enclosing the estimate.
- `line` and ordinary `scatter` use numeric x. For categorical scatter set `x_scale="category"` and list every observed CSV value once in `category_order`. Optional `x_jitter` is a visual half-width of 0 to 0.45 in category spacings. A unique, nonblank `point_key` column stabilizes offsets across row orders.
- For a categorical material used as `group`, set `color_namespace` to its `variable_id`. Keep raw codes or map renamed CSV values to original codes as strings with `group_keys`. Use `group_labels` and `group_order` for presentation.

Use `chart.measure.unit` for the stored y scale, one of `fraction` (0–1), `percent` (0–100), `percentage_points`, `count`, `difference`, `ratio` or `value`. Display `decimals` leave the stored scale intact. Specify both `focal` and `reference` in subtraction or division order. Use percentage points for a difference between percentages.

For intervals, give `measure.estimate`, population `scope` and `interval` type. Use a fractional `level` where defined for `credible`, `confidence`, `prediction` or `resampling`. Omit it for `standard_error` (±1 SE) and `range`, including spans across scenarios. For standardized predictions, bind `fit_count_column` and `average_count_column` to the fitted and averaging populations' counts, with their shared `count_unit` where applicable.

Calculate joint contrasts within each draw before summarizing. Entries in `measure.posterior_draws` bind each plotted `row_index` to a CSV `artifact_name` and `value_column`, optionally `run_id` and `draw_column`. Bind `focal_column` and `reference_column` together only for predictions on the same draws and population. Keep model draws separate from sampled members.

## Selections and members

Each plotted row is selectable. A summary row establishes its value. Naming the subjects requires their original records. Each explicit selection must include its plotted CSV records in `sources`. Use zero-based data `row_indices` after the header. A domain view link uses `members=[{visualization_id,keys}]` with the original view's object keys.

- For a verified position column in `chart_source.linked_records`, reuse it in `chart.member_links`, e.g. `[{"source_rows_column":"positions","member_unit":"language","language_key_column":"language_key"}]`. This can link an output CSV or an uploaded CSV/TSV. For direct bindings to output CSV rows, use exact positions in selection sources and set `sample_members=true` with `member_unit` only for subjects. Leave supporting evidence unmarked.
- Bind original namespaced keys with `language_key_column` or `society_key_column`, both for pairs. A `glottocode` column or explicit `glottocode_column` supports geographic and family exploration. It cannot establish record identity.
- For a rate use separate `member_role` bindings for `numerator` and the full `denominator` including the numerator. For zero events keep the count and eligible denominator and omit the empty row binding. Use `excluded` with a reason in `member_group` only for records unused by the entire mark. For overlapping comparison sets use `member_group` labels without roles.
- Preserve distinct positions even when identifiers repeat. A record can contribute to multiple marks. An upload's `complete_file` contains every row. Use the supplied `positions_for_code` in `input_refs` for long selections. A `chart_members` mount retains each mark's roles and separates `excluded_tables`.

## Rates and comparisons

Declare `numerator_columns` and `denominator_columns` for relevant CSV headers. These labels alone cannot verify a ratio. Use `comparison_refs` to reuse a saved comparison or see `workbench/visualization` for binding counts and weight sums. A grouped bar can switch between composition and individual classes when unweighted classes partition every group with complete member bindings.

For language proportions with a separate allocation CSV, `chart.contributions` supplies member links directly. Match `scenario` to `chart.x`. Keep one row per language key within each scenario and group. Preserve shared keys across groups. Specify the target category, scale, groups, any weights, strata and partners. For two separate rates bind `chart.group` to exact group codes with one unrounded value per scenario and group. For a difference use one value per scenario and set `focal` to the first group in the subtraction.

Repair display or binding errors using the saved data. For a revised chart use `replaces={run_id,artifact_name}` pointing to the original `*.view.json` in the same analysis. Earlier selections retain their original file. Reports reference the saved chart in `findings[].artifacts`.
