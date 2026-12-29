# Comparing auxiliary predictions for one event

Use this donor comparison for one substantive code against the other substantive categories. Specify the original unit, event, baseline, transfer task, candidate set and bibliography scope before inspecting test outcomes. Treat choices influenced by earlier tests as exploratory. Check recording time, aliases, derivations and availability as in `materials/prediction-checks`. This procedure separates training and scoring inside a normal script that can read the full frame. Use isolated `assessment` for a worker without access to test outcomes.

## Frame and design

Mount the receipt's `prediction_input` in `code.execute.files`. Use `population=eligible` for observed and missing originals or `joint` for a question conditional on complete membership. Include target, baseline and all nominations in the frozen sample. Inspect `measurements`, `audit.measurement_sources` and, on eligible frames, `audit.statuses` and `audit.exclusions`. Follow origins for derived inputs. A frame lacking `audit.summary.source_missing_markers` needs remounting.

In Python import `compare_frame` and `write_auxiliary_comparison` from `grammosaic.research.auxiliary_views` and `Holdout` from `research_methods.holdouts`. Call `compare_frame(record, event=code, nominations=by_column, required_predictors=baseline_columns, outer=outer, inner=inner, seeds=seeds, isolation=scope)`. Keep the original event type. A declared level can be absent from this sample.

Key nominations by every mounted `predictor_columns` ID, including the required baseline. Give `kind`, `available`, `relation`, `rationale` and optional `sources` as in `materials/assessment-code`, omitting `name`. Candidates compete as single additions. For custom preparation `auxiliary_rows(record)` yields original units with nested predictors and bibliographies.

Use named `Holdout` designs for `outer` testing and `inner` selection. Choose `blocks`, `within`, `folds` and `purge_links` for the transfer task. For a new area with unseen linked languages use `blocks=["area"]` and `purge_links=["linked_languages"]` in both. Keep every outer purge field in the inner design. With `isolate_with` include both `linked_languages` and `source_works` in both purge lists for the union across pairing versions. Supply distinct nonnegative integer seeds.

`isolation="target"` separates target bibliographies. `"all"` also covers observed eligible candidates, even unselected ones. Extra purge fields remain active. Missing required bibliographies exclude units. Absent predictor values need no citation. Inspect `withheld`, `folds[].shared_works` and membership. Even identical seeds can give different folds after changing isolation. Partial citations can reveal overlap without certifying isolation. Match works across catalogues separately because keys are local to each source version.

## Compare on matched test records

Call `write_auxiliary_comparison(result, title=...)`. In `auxiliary.science.json` each difference is alternative minus fixed binary Brier loss on the same held-out records. Negative favors the alternative.

- `strict` requires full inner baseline coverage for selection.
- The fallback policy ranks additions by paired improvement weighted by inner baseline coverage. Both selection rules require at least two paired inner scores. `expanded` compares only records that used the selected addition.
- `strategy` includes real baseline forecasts retained after a failed addition or no selection.

Use `auxiliary.cases.csv` when present and the linked folds to distinguish original units, repeated scores, actual additions, fallback and unsupported cases. Examine calibration and signed event-share error. Uniform paired outcomes cannot demonstrate discrimination even with perfect scores. For a group difference or other scientific quantity, assess its recovery on matched units. Predictive gains alone cannot justify filling gaps.
