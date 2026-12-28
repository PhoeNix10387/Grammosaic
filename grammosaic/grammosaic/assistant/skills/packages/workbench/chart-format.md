# Native code-chart file format

State the unit of the saved y values in `chart.measure.unit` (fraction on 0–1, percent on 0–100, percentage_points, count, difference, ratio or value). Use the original precision for calculations. Optional `decimals` only affects display. For a contrast name both `focal` and `reference` in calculation order. Give the actual interval type and scope when available.

For point intervals, `measure.estimate` names the point statistic. Use `interval` (credible, confidence, prediction, resampling, standard_error for ±1 SE, or range), `level` as a fraction where defined, and `scope` for the population being summarized. When standardizing existing fits, bind `fit_count_column` and `average_count_column` to the two original counts, with their shared `count_unit` if applicable. Changing the averaging population can keep the same fit. Derive joint contrasts within each draw before summarizing. A span over alternative scenarios carries no interval level.

When the posterior draws are saved, `measure.posterior_draws` can bind an interval's zero-based source `row_index` to a CSV `artifact_name` and `value_column` (optional `run_id`, `draw_column`). Bind `focal_column` and `reference_column` together only for predictions from those same draws on that same population. These are model draws, not sampled members.

For a grouped bar of unweighted shares, supply each class's original numerator and full denominator records. When classes partition every row group the reader can switch between the composition and one class aligned across groups. Keep weighted, overlapping or partial series separate.

Read this part only when generating or repairing a native code chart. code.execute writes actual CSV files and *.view.json under outputs/, with paths relative to outputs/. The host plots the original tables and handles selections; no HTML or JavaScript bridge is needed. Replace example placeholder names and value columns with actual outputs:

```json
{
  "title": "Measurement distribution in selected societies",
  "description": "Each mark represents a society in the saved data and can be selected for discussion.",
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

Use the actual measured phenomenon in the title and axis labels. Keep plotted values at calculation precision. For percentages already on a 0–100 scale, give the unit (%) in the value axis label. Label differences between percentages in percentage points. When plotted rows include numerator or denominator cells, declare numerator_columns and denominator_columns using their original headers. A column role labels a stored value. Only member links or checked comparisons can establish the calculation. The display rounds readings without changing the saved cells or scaling a fraction.

Use the original run and CSV positions when binding a selection. A null run_id identifies the current run. Row 0 is the first record after the header. The workbench makes every plotted row selectable, including aggregate estimates. A summary row establishes the plotted value.

For `chart_source.linked_records`, reuse the verified input positions in an output CSV or the original uploaded CSV/TSV. A mark may also use reference data, examples or controls. Only declare members when records identify the represented subjects. Without a roster the plotted summary cannot name them.

Read selected records via the supplied reader. An upload's `complete_file` contains every record. For long selections pass `positions_for_code` in `input_refs` and select those zero-based records after the header. A `chart_members` mount retains each mark's roles, with omitted records in `excluded_tables`. Distinct positions may share an identifier. A record can contribute to multiple marks.

Reuse a verified position column with `chart.member_links=[{"source_rows_column":"positions","member_unit":"语言","language_key_column":"language_key"}]`. Use the actual column names. The host binds each mark directly, including after a selection was remounted. For rates, bind the numerator and the complete denominator, including the numerator, through separate columns with `member_role`. Use `excluded` and a reason in `member_group` for omitted records. A contribution table already binds its members.

For an output CSV without an indexed column, bind exact `row_indices` for each source and state `member_unit`. For original subjects set `sample_members=true`. Roles refer to the entire plotted quantity. If a change compares two overlapping sets, name them with `member_group` and omit `member_role`. A record used on either side contributes to that change. Leave summaries and supporting evidence unmarked.

To reuse originals across measurements, explicitly bind `language_key_column` or `society_key_column` to the original namespaced keys, both for pairs. A glottocode column (or `glottocode_column` for a different name) supports geographic and family exploration. It cannot establish original record identity.

For language proportions or a difference between two such proportions, use chart.contributions when a separate table records the actual allocation. Bind its scenario column to chart.x. For separate group proportions, bind chart.group to the exact group codes, with one unrounded value per scenario and group and no focal. For a difference, supply a single unrounded value per scenario and the focal code to subtract from. Keep one row per original language key within each scenario and group. Identify the category counted, scale, focal group for subtraction, any weights, strata and partners. This supplies the mark's member links directly. Preserve a shared language's key on both sides. Summary counts, fitted values and aggregate weights alone cannot identify individual contributions.

For a proportion, use `member_role="numerator"` for its contributing records and `member_role="denominator"` for the complete eligible records, including the numerator. Cite the original row indices in both bindings. A complementary subset alone is not the complete denominator. Row counts describe records even when the estimate uses weights. Keep other descriptive member groups under their original labels. For a zero numerator, omit its empty row binding and retain the supporting count and eligible denominator.

chart.kind can be bar, point_interval, scatter or line. x/y and optional group name the source columns. In bars and point intervals, the workbench and report show x categories down the page and y values horizontally. A compact preview can rearrange them. Refer to marks by their labels so the explanation travels with the data. Point intervals use lower and upper for actual interval columns; x_label/y_label describe measurements and units. The manifest does not repeat plotted values. If no actual intervals exist, choose a suitable chart without intervals rather than fabricating bounds.

For a scatterplot of individual observations by category, set `x_scale="category"` and point `x` at the original category column. List every observed category in `category_order` using its exact CSV value. Optional `x_jitter` is a displacement half-width in category spacing (0–0.45) used only to reduce overlap. Set `point_key` to an existing CSV column of unique, nonempty original keys if offsets should remain stable under row reordering. The host positions the points and keeps x categories, y values and original row selections intact. Use the numeric scale only for an actual numeric x measurement.

For a chart grouped by a saved categorical material, set `color_namespace` to its exact `variable_id`. Use the raw category codes in the CSV group column when possible. If the group column instead contains renamed values, provide `group_keys` mapping each affected CSV value to its actual raw category code as a string. Groups without an explicit mapping use their exact CSV value. Use `group_labels` for display names and `group_order` for presentation order. These presentation fields leave colors unchanged. Preserve the namespace and group keys when revising the same grouping. Use a custom namespace only for a distinct grouping identity that should recur across native charts.

To link a saved domain view, a selection can include members=[{visualization_id,keys}] using only actual object keys issued by the original view. Summary estimates retain their estimation unit rather than impersonating an original language or society observation. Save an updated chart as a new product and use replaces={run_id,artifact_name} to identify the original *.view.json being updated.

Use category_labels for readable measurement names when the data column contains IDs. For comparisons across measurements, identify the actual contrast and each row’s sample size when these differ. Keep the underlying keys so a point still opens the original research object.

For a corrected category or a residual group, make the visible title, legend and axis label interpretable together. Name the actual measured boundary in the legend or title, state the denominator in the axis label or accompanying description, and spell out the membership rule in the description when needed. Keep unavailable observations distinct when the data distinguish them, and use the source's own categories when displaying a second measurement on a different sample.

When execution or chart readers return format/source errors, repair the relevant manifest or file and reuse successfully calculated values. Reports cite the original manifest in findings[].artifacts; the host freezes SVG from the same CSV without further scientific computation.

Create or revise a view over an existing run CSV with `chart.save`; a display edit does not require another code execution. The tool accepts `category_labels` and `group_labels` as `{value,label}` pairs and `group_keys` as `{value,key}` pairs. For optional chart settings, use null to apply the default. Supply the actual color namespace whenever it identifies a saved material. The saved `.view.json` format uses maps for labels and group keys. `replaces` identifies the original chart being revised; old discussion selections keep their original file identity.

When plotted rates support a key finding, save the numerator and denominator columns in a CSV. Cite integer counts directly, or set key_comparisons[].weighting to the weight allocation rule and cite the exact weight-sum cells. Keep actual member counts in their own columns. Use the supplied marks and original cells where available, and read missing values needed for the interpretation. A group share, a shift from the overall baseline and a between-group difference need separate evidence when the denominators differ.
