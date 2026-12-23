# Present materials and results around the research question

Use this part when choosing or interpreting a view. Identify the difference the researcher needs to understand and the unit represented before choosing a chart; there is no required chart list for every turn. Global distributions, joint coverage and main differences suit an overview; expand individual observations and technical details as needed. Use labels that preserve both entities in a relation and their reference point. Take shares, exclusions and denominators from the same saved calculation as the marks. Preserve real uncertainty and units. Do not present descriptive proportions as model probabilities in the same chart. Tables remain useful detail but cannot replace figures needed for an overall understanding.

## Existing domain views

workspace.visualize creates maps, a Glottolog classification forest and joint-sample/missingness views from saved materials. linked places the map and tree side by side with linked object selection. Color can represent the selected measurement, or joint availability when no measurement is selected. A saved figure retains the actual data at creation. For an existing view, use workspace.visualization.read with the saved view ID and reading. Inspect it privately while reasoning. When a finding is best understood in context, pass the exact saved object_keys and deliver=true to open the map or forest with those objects highlighted. Select keys from the saved observations or membership evidence. Keep the surrounding population visible.

Use coverage views to examine imbalance across language families and society Areas, joint-sample views to compare candidate objects with those jointly available, and maps and forests to trace geographic or classification distributions. These are observational views: they do not establish association or exclude samples automatically. For a selected cell, use its actual members, unit and denominator. An empty cell may be a meaningful zero count or unknown; distinguish these through its original status.

Family coverage counts languages; society Area coverage counts societies. Joint data across the two sides require all selected X measurements to be valid in the same linked society. Do not combine separately nonmissing societies into a complete contribution. members.sample_sites/members.coverage retain the actual selection and reasons. Selecting one society link for a language does not select all its links. See materials/data for general counting and missingness interpretation.

Maps distinguish society locations, language locations and unlocated objects. Do not call a language location the society's location. Cross-side sectors have a true within-language contribution of 1/n. When n>5, only their visual angle has a minimum of 1/5; scientific weights remain unchanged. The Glottolog classification forest shows parent-child classification relations. Drawn edge lengths are neither evolutionary time nor an EDGE/BM numerical tree.

## Design native charts as needed

When an existing table already contains the required data, use chart.save directly. Use code.execute when the quantities still need to be calculated. Choose the encoding for the comparison the reader will actually make: magnitude or order, composition within a shared denominator, variation across observations, or geographic or genealogical concentration. For related figures, keep comparable scales and category order where the measurements permit it. A location or a membership claim requires evidence about actual objects; a regional total alone supports a ranking of regions. For categories shared with a map or classification forest, carry over the exact variable ID and raw category codes so the same categories keep their colors. Display labels can use the researcher's terminology. Use actual estimates and intervals for model results. State the interval construction and level when established by the calculation.

Interactive marks may represent original observations or actual summary-result rows; state their respective units. Selecting a mark should retrieve its original source rows and, when needed, link actual domain members. Follow workbench/entry for precise corrections and records. Update only the affected parts; a chart error does not imply a need to recalculate the model.

Reports cite saved figures and their original values. See reporting/report for the generation entry point rather than copying numbers to draw a different result.

## Static figures for views the workbench cannot express

Prefer a native chart when it supports the view. A saved image retains the plotting code's style and geometry and offers only image-level reading in the workbench. For an exceptional static Python figure, load the shared visual constants and apply the plot style within a local Matplotlib context.

```python
import matplotlib.pyplot as plt
from grammosaic.research.visual_style import (
    AVAILABILITY, EFFECT, MATPLOTLIB_STYLE, PLOT, PREDICTIVE, category_color,
)

with plt.rc_context(MATPLOTLIB_STYLE):
    fig, ax = plt.subplots()
    # Draw the actual saved data and label its units.
```

Use `category_color(raw_code, variable_id)` for material categories. Keep renamed native chart groups linked to their original category codes through `group_keys`. For unavailable observations use the neutral availability fill, with unavailableInk for thin marks. Keep selections visible with an outline that preserves the underlying data color. A single series can use one color when axis labels identify its groups. Use the semantic colors from `AVAILABILITY`, `EFFECT` and `PREDICTIVE` for their respective meanings, and `PLOT` for general marks and axes.

When a finding hinges on particular points or bars, bind the finding's code target to the original chart filename and the selection_ids that support the comparison. Use code.artifact with mark_query to read the displayed mark identities and plotted values when needed. Both sides of a local comparison matter; a whole-chart pattern can cite the chart alone.

Keep chart-specific interpretation attached to the exact figure and preserve the adopted measurement and scope when suggesting a next step. When an adoption or a finding changes the course of research, link the actual table or figure to the relevant activity.

Use the chart title and labels for the observed measure, groups, units and relevant denominators. Reserve the caption for how to read the marks and the scope needed to interpret the figure on its own. Attach a finding when it adds an interpretation, a consequential change or a limitation. Its title is the reader's takeaway. Its content should explain what the evidence changes for the question. Keep decisive qualifications with that judgment. The workbench exposes calculation details from the bound sources, so the caption and finding need no repeated formula.

For a central comparison computed from a saved count table, use code.artifact with row_indices to inspect the original CSV columns and zero-based rows for numerator and denominator. Save the finding with key_comparisons. When an original unit table exists, link member_source so readers can open both counts. Its optional where selects the shared scope first. For group_contrast only rows matching focal or reference enter, and the groups must be disjoint. For baseline_shift the reference includes the whole selected scope. Choose proportion for a single rate, baseline_shift for a focal group compared with the overall rate, or group_contrast for a focal group compared with another named group. Supply the counted outcome, the sample scope and the group labels, with numerator and denominator lists of exact {run_id, artifact_name, row_index, column} count cells. For a weighted rate, set weighting to the allocation rule, then bind each group to its exact numerator and denominator weight-sum cells. Use null for ordinary counts. The saved comparison derives its values from those cells. Verify the chart marks agree with the scope and values before attaching its finding. If a revised sample changes the original displayed values, preserve the old chart's scope and use the replacement chart when explaining the revised comparison.
