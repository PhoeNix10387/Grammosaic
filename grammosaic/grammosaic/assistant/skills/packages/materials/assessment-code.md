# Run a custom prediction assessment

Use this contract for isolated fitting and scoring with `code.execute`. Choose the transfer task, target and eligible observations as in `materials/prediction-checks`. For a prespecified event with nested donor selection see `materials/auxiliary-prediction`.

## Design an isolated assessment

Give `code.execute` one named file, without inline inputs, evidence bindings or `cases`. Use `fresh_inputs` if needed to replace inherited files. Mount `prediction_input` from a coverage (eligible) or masked prediction (joint) receipt, or supply CSV, TSV or JSON records. Use one row per original target with a unique ID.

In `assessment` declare the following.

- `unit` and `target` name columns (`unit_id` and `target` on a `prediction_frame`). `kind` is `numeric`, `categorical` or `ordinal`. For the latter two, give distinct `levels` in codebook order with the original scalar types. CSV categories are strings. Exclude missing codes.
- `auxiliaries` lists each exact `name`, `kind` (numeric or categorical), scientific `rationale`, `available` (`at_prediction`, `later` or `unknown`), `relation` (`distinct`, `target_recoding`, `same_record`, `derived_from_target`, `near_copy`, `conditioning`, `different_level` or `unresolved`), optional `group` and upstream names in `sources`. Include upstream measures among nominations. Only distinct inputs available at prediction with eligible ancestry reach the worker. Cycles and unresolved sources exclude downstream candidates too. Keep citations with the rationale and source records.
- `designs` lists named splits. The first `blocks` field defines held-out groups. Additional blocks remove shared training units. Each joint `within` cell needs a training peer. Set `folds` for grouped partitions or omit for separate primary groups. Use `audit` to inspect overlap on fields like family, area or language. Record the `seed`.
- `purge_links` within a design names fields containing lists of shared IDs (JSON arrays in CSV). Any shared ID excludes a training row. Empty lists leave the check unresolved. Keep these host-only fields separate from grouping, audit and predictors. Prediction frames can carry `linked_languages` and `source_works`. Different pages of a work remain linked. Consult original citations for page details and check bibliographic identity across catalogues.
- Use `strategy=fixed` for a fixed set or `training_selection` for adaptive choices. Keep discovery, transformations informed by outcomes, ranking, tuning and internal validation inside training with appropriate groups. Allow a baseline to win. A shortlist tests the procedure from that point. Testing the search itself needs the full eligible catalogue. Use `origin=exploratory` for designs influenced by full-data outcomes or earlier scores. `declared_in_advance` records a declaration. Prior analysis and conversation recall cannot enter blind training.

To compare pairings on common eligible originals, mount a separate `population=eligible` frame per run. Supply `sample_ref` for the original or `scenario_ref` for an alternative. Set `isolate_with` to the same list of alternative references throughout. Keep independent blocking fields, `purge_links` (`linked_languages`, `source_works` or both), seed and scoring target fixed. Only purging uses the union across versions. An unresolved link list in any version prevents certification on that field. Each fit uses its own assignments. Check actual held-out, purged and untested IDs before attributing a difference.

## Implement the worker

Use one script for all folds. In Python import `run_worker` from `grammosaic.research.prediction_worker` and call `run_worker(fit, predict)`.

- End Python `fit(rows, task)` with `return model, selected, decisions` (three values). Use a JSON-serializable model, a list of selected names (all released names if fixed) and an audit of decisions. Training rows contain local `id`, `x`, `y` and anonymized `groups` for audit fields. `task` supplies kind, levels, seed, strategy and candidates with kind and group.
- `predict(model, rows, task)` receives fresh local IDs and selected `x` only for each row. Return predictions keyed by those IDs, with a number, probabilities in level order summing to one or `{"reason":"..."}` for unsupported cases. IDs belong to one phase. The scorer retains the mapping. The model seed is independent of row order.

In R use `source(Sys.getenv("WORKBENCH_PREDICTION_R"))` and `run_worker(fit, predict)`. Return `list(model=..., selected=character_vector, decisions=...)` from fit and a list named by local IDs from predict. For native model files, read `input.json` (phase, rows, seed, task). Fit writes `outputs/model` as bytes and `outputs/training.json` with selected and decisions. Predict reads `files/model` and writes `outputs/predictions.json`.

## Evaluate what the study will use

Check support, overlap, failures and original records in `assessment.science.json`. Positive improvement means lower mean loss than the paired baseline. Loss is absolute error, multicategory quadratic loss or ordered cumulative loss. Check calibration where probabilities matter.

For a mean, event share or group difference, `assessment.recovery` takes named targets. For a share give lists of original `event` and `inapplicable` codes, leaving another eligible category. For a mean omit both. For comparison minus reference specify `group` and `comparison` and `reference` level lists. Optional `weight_by` names known strata for response weighting. Scoring fields can stay separate from predictors. Using group identity in prediction precludes independent corroboration of that relation.

Each mask replaces only held-out outcomes on the known frame. Compare against retained observations and simple weighting, including abstentions and subgroup errors. With variable eligibility the forecast uses a ratio of expected counts. Pooling separate contrast estimates answers a different question. For coefficients or other quantities evaluate the actual analysis across repeated completed frames and report support and reversals.

Cite the methods used. Assess interval coverage on independent samples with a known parameter. Overlapping folds cannot establish it. Check transfer to genuinely missing cases separately. Masking known language observations never authorizes filling language gaps.
