# Showing the comparison

Choose a view for the distinction the reader needs to see. Preserve the unit, reference population, exclusions, denominator and uncertainty of the saved calculation. Keep observed proportions separate from model probabilities. A regional total can support a ranking. Identifying members or locations requires the original objects.

## Reading maps, classification and coverage

`workspace.visualize` creates views from saved materials. Use `linked` for coordinated map and Glottolog classification views. Use `initial_object_keys` for an opening selection. Reuse an existing view with `workspace.visualization.read`, its saved ID and reading. To show the selection in context, set `deliver=true` and pass exact `object_keys` from that view. Later material changes leave its population intact.

- Check the coverage selection's `unit`. Family groups count languages when language measurements are present and societies for society-only samples. Society Area groups count societies. For joint availability across both domains, a language needs one linked society with all required society measurements jointly usable. Separate partial matches cannot supply a complete contribution.
- Compare candidate and jointly available units. Keep unknown status, exclusions, unavailability and observed zero counts distinct. Follow the selection's member reader for `sample_sites`, `coverage` and reasons. Selecting one society link can leave others unselected.
- Distinguish language and society locations and account for unlocated objects. On a paired joint-availability map with n complete societies per language, a usable sector shows 1/n with a visual minimum of 1/5. A paired measurement map instead divides the display share across in-scope fixed pairs. Use saved weights for calculations.
- The Glottolog forest shows classification. Its drawn lengths supply neither elapsed time nor numerical branch lengths for inference. A distribution alone cannot establish association.

## Native charts and findings

Use `chart.save` for an existing run CSV. See `workbench/chart-format` for chart fields, member links and intervals. Use comparable scales and category order when meaningful. Identify the measure, groups, units and relevant denominators on the figure. Put essential reading conditions missing from the labels in the caption.

Attach an interpretation specific to one figure to that figure. For a comparison across figures, link each and state the conclusion at analysis level. A purely illustrative figure needs no separate finding. For a new code chart finding, cite the `code.artifact` reading and use the original run and filename in the code target. Use `mark_query` to identify `selection_ids` on both sides of a local comparison. Cite the whole chart for an overall pattern.

For a central rate or contrast, reuse a saved comparison or bind `key_comparisons` to original CSV records. Check needed columns and `row_indices` with `code.artifact`. State the counted outcome, shared scope and group labels.

- Use `proportion` for one rate, `baseline_shift` for a group versus the whole scope or `group_contrast` for two disjoint named groups.
- Bind each numerator and denominator to count cells by `{run_id, artifact_name, row_index, column}` or count unweighted rows by exact filters. For a weighted rate, describe allocation in `weighting` and bind both weight sums to their original cells.
- When an original unit table exists, link `member_source` with stable keys and the event. Apply shared `where` restrictions before group filters. A baseline includes the focal group. A two-group contrast excludes other groups.

Check agreement between the marks, scope and comparison. Use a replacement figure for revised values and retain the original for its own sample.

## When a static figure is needed

A saved image supports only image-level reading. In Python, apply the shared style locally.

```python
import matplotlib.pyplot as plt
from grammosaic.research.visual_style import (
    AVAILABILITY, EFFECT, MATPLOTLIB_STYLE, PLOT, PREDICTIVE, category_color,
)

with plt.rc_context(MATPLOTLIB_STYLE):
    fig, ax = plt.subplots()
    # Plot the saved values and label their units here.
```

Use `category_color(raw_code, variable_id)` for material categories. Use the semantic palettes for availability, effects and predictions, and `PLOT` for axes and general marks. Use `AVAILABILITY["unavailableInk"]` for thin unavailable marks. Outline selections to preserve the underlying data color.
