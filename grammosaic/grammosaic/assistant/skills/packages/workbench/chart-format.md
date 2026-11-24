# Native code-chart file format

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
    "y_label": "Actual measurement unit"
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

run_id=null means the current output; use the actual run ID for an earlier file. row_indices start at record 0 after the original CSV header, not the sorted screen position. Selection IDs retain distinct identities; do not merge objects with the same name. The workbench makes each plotted source row selectable automatically, including rows of aggregate estimates. Supply explicit selections when you have a meaningful group, linked observations, or additional source evidence. A selected summary row establishes only that row's values; attribute membership to individual languages or societies only when the saved evidence identifies them. sources must at least cover the records used for that mark from the chart source; additional discussion evidence can be attached.

chart.kind can be bar, point_interval, scatter or line. x/y and optional group refer to original columns; y is an actual numeric value. Point intervals use lower and upper for actual interval columns; x_label/y_label describe measurements and units. The manifest does not repeat plotted values. If no actual intervals exist, choose a suitable chart without intervals rather than fabricating bounds.

For a scatterplot of individual observations by category, set `x_scale="category"` and point `x` at the original category column. List every observed category in `category_order` using its exact CSV value. Optional `x_jitter` is a displacement half-width in category spacing (0–0.45) used only to reduce overlap. Set `point_key` to an existing CSV column of unique, nonempty original keys if offsets should remain stable under row reordering. The host positions the points and keeps x categories, y values and original row selections intact. Use the numeric scale only for an actual numeric x measurement.

For a chart grouped by a saved categorical material, set `color_namespace` to its exact `variable_id`. Use the raw category codes in the CSV group column when possible. If the group column instead contains renamed values, provide `group_keys` mapping each affected CSV value to its actual raw category code as a string. Groups without an explicit mapping use their exact CSV value. Use `group_labels` for display names and `group_order` for presentation order. These presentation fields leave colors unchanged. Preserve the namespace and group keys when revising the same grouping. Use a custom namespace only for a distinct grouping identity that should recur across native charts.

To link a saved domain view, a selection can include members=[{visualization_id,keys}] using only actual object keys issued by the original view. Summary estimates retain their estimation unit rather than impersonating an original language or society observation. Save an updated chart as a new product and use replaces={run_id,artifact_name} to identify the original *.view.json being updated.

Use category_labels for readable measurement names when the data column contains IDs. For comparisons across measurements, identify the actual contrast and each row’s sample size when these differ. Keep the underlying keys so a point still opens the original research object.

For a corrected category or a residual group, make the visible title, legend and axis label interpretable together. Name the actual measured boundary in the legend or title, state the denominator in the axis label or accompanying description, and spell out the membership rule in the description when needed. Keep unavailable observations distinct when the data distinguish them, and use the source's own categories when displaying a second measurement on a different sample.

When execution or chart readers return format/source errors, repair the relevant manifest or file and reuse successfully calculated values. Reports cite the original manifest in findings[].artifacts; the host freezes SVG from the same CSV without further scientific computation.

Create or revise a view over an existing run CSV with `chart.save`; a display edit does not require another code execution. The tool accepts `category_labels` and `group_labels` as `{value,label}` pairs and `group_keys` as `{value,key}` pairs. The saved `.view.json` format uses maps for these fields. `replaces` identifies the original chart being revised; old discussion selections keep their original file identity.
