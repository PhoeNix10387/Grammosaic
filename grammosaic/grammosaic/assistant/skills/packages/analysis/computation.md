# Computing with original inputs and reusable results

For an existing result, use its saved reading, table or draws. A missing detail or a failed read calls for the original product. Start a new calculation or retry only within the researcher's authorization. The code execution group covers ordinary scripts and files. Open `code.execute` by name for other file bindings, cases or isolated assessment.

## Which work should continue?

An analysis identifies the work that produced a result. Use its `analysis_id` to continue it. `workspace.analysis.save` names or describes an existing analysis. A `workspace.visualize` without that ID is independent. When another question uses the same analysis, link its purpose and the original run or table under that question. See `workbench/history` for question links.

Distinguish a working script from the exact revision, helpers and inputs of a saved run.

- Use `code.workspace` to inspect a revision, relevant lines, differences or `working_runs`. If editing is available, fork from the intended run only when a separate working copy is needed. Use `code.edit` with the observed `base_revision` and exact replacements. If the file changed, reassess the changed section.
- `workspace_entry` runs the current revision with the selected analysis's bound helpers and inputs. It can continue the sole bound analysis automatically. Choose `analysis_id` explicitly when several analyses use the file. Named overrides replace or add individual bindings. `fresh_inputs` drops inherited values and files. To reuse inputs from a different run, use `inherit_inputs_from_run_id`.
- `workspace_snapshot` pins the entry and helpers by revision. Without explicit inputs or an input origin it can inherit the entry's source run inputs. Use `fresh_inputs` to prevent this. Files in different folders can share a name in the workspace, but each mounted script needs a distinct basename under `scripts/`.
- `repeat_run_id` replays the saved program, helpers, inputs, choices and variants in the current runtime. Omit those fields from the call. `code.read` with `compare_run_id` shows changes between runs and `environment=true` gives package versions. Even identical source files can yield different members after filtering.

## Bind the data the comparison uses

`input_refs` resolves observed evidence. Inline `inputs` supply declared values such as settings. Both appear in `/work/input.json`. In Python, `json.load(open('/work/input.json'))['name']` returns the parsed value. There is no injected `INPUTS` variable.

Use `files` for read-only data. `/work/files.json` is an array of descriptors with name, path, format, layout and read examples. Use the declared format even for a remounted input. `code.read` with `input_file` supplies the preview and exact remount reference. For raw tables, `data.source_schema` and `source_table` filters let you select records before mounting. Read native fields at `rows[].values`. Material populations carry `variables` and `observations`. Use `object_key` and the endpoint or classification in `layout.column_sources` where provided. See `materials/data` for source and adopted material bindings.

A `common_sample` with `estimate` contains the retained `members`. Match `selection_parent_indices` to `parent_index` even after a pair restriction. A selection of removed rows uses `removed_members`. Audit rows describe a separate population. Keep the population used to compute a statistic distinct from the objects receiving it. A recipient at another observation level may have a documented correspondence. Check that link and required attributes before adding eligibility rules. Preserve unknown identities and report consequential exclusions.

## What entered each result?

For substantive calculations, declare `science_choices` on the actual execution. Describe the estimand and unit, population and exclusions, weights, method and consequential settings. Record random seeds and splits where applicable. For an aggregation, explain the new unit and what distinctions it preserves or loses in `rationale`. Keep declarations aligned with changes to the script.

For custom partitions or estimators, retain original member keys, eligibility, group assignments and weights with the estimates. Distinguish eligible cases, nonzero contributors, number of comparisons and weight totals. Portable tables need source identities and locations that work outside the conversation.

In `science_choices.calculation_inputs`, link each output filename or `stdout` to the mounts it actually uses. For a pairing scenario specify `pairing_side` where known. A mount alone proves only availability.

- For a known subset of a mounted CSV or uploaded TSV, `row_indices` addresses zero-based data records after selection, excluding the header.
- For different contributors per output row, keep their positions in a summary CSV column and declare `source_rows_column`. Each cell holds an integer or JSON array. Use `[]` only for a known empty contribution. For a common sample these are zero-based positions in the mounted `members` array after restriction. A `parent_index` can refer to a different position.
- For a detail table saved in the same run, pair that column with a name such as `outputs/details.csv`. Omit the link if correspondence is unknown. Set `rowwise=true` only when each output row reads one fixed source record independently of the population. A one-member summary still depends on its group.

A selected table's `basis_read` opens the original records. For a chart of grouped observations, `chart.member_links` can use a verified position column identifying participants. State their unit and distinguish reference rows from participants. Use `chart.save` for a figure from an existing CSV (see `workbench/chart-format`).

## When can work be shared?

Use `cases` for variants of the same program and inputs that can be interpreted together. Give each a distinct key, `parameters_json` encoding a JSON object, and a seed for stochastic routines. Define `run_case(parameters, seed, output)` once. Cases run sequentially in one interpreter. Share only valid setup and initialize estimates and randomness per case. Save under the supplied Python Path or R directory. Files register together as `key/filename`. Check `case_results` and diagnostics separately. Successful cases can have products even if another case failed. To repeat an unchanged subset, combine `repeat_run_id` with `case_keys`. Isolated masked validation uses `assessment` in a separate run (see `materials/assessment-code`).

Separate an expensive fit from fragile postprocessing. Save reusable estimates or draws with membership, parameter axes, joint structure, chain and sampler information, settings and seeds. For large arrays use `from research_methods.array_files import save_arrays` and `save_arrays('outputs/fit', {'draws': draws, 'members': ids})`. Read `fit.arrays.json` with `code.artifact` and use `array_bundle.files` and `array_bundle.python` to restore the checked parts. In R, index and check parts by chain or draw range.

If the next step is already justified, it can mount an active run's planned output with `kind=artifact`, `name`, `run_id` and `artifact_name`. It starts after registration. Keep steps that depend on the result open. Submit independent groups separately when an early result can inform the next choice.

## Background work and recovery

An unfinished run continues under its original ID. Never resubmit active work. Continue independent work or use `finish` with `wait_background`. Group pending run IDs in `wait_groups` for a shared decision or use `"all"` for one joint comparison. Failures return early. `code.read` checks status, `resume_read` follows new output and `code.stop` cancels the run.

For progress during long runs, Python provides `from grammosaic.research.progress import report, sampling`. In R, `source(Sys.getenv("WORKBENCH_PROGRESS_R"))` supplies `report_progress`. Report only observed stages (`prepare`, `compile`, `fit`, `sample`, `resample`, `predict`, `diagnose`, `summarize`, `validate`, `save`). Include completed and total together when counts are known. For PyMC, `callback=sampling(chains=chains, tune=tune, draws=draws)` includes warm-up.

Use `return_stdout=true` for concise output or follow `detail_reads` for deferred evidence. A complete saved stdout value can be reused through `input_refs`. For a `tail_only` log start `code.read` at `text.offset_bytes=0` and follow `next_read`. Keep full data in files and return the quantities needed for the decision.

Check the execution receipt, logs, resources and saved products after a failure. A successful exit can also follow an internal retry. Where inference depends on numerical reliability, distinguish recovered warnings from unresolved instability using the original stdout and stderr. A failed calculation supplies no evidence of an empty sample. If `recovery` offers a mount, verify completeness, dimensions and diagnostics in a separate check against the frozen design and source. Cite the checked result and record the recovery source. Recompute only what remains necessary.

Use installed Python/R packages without network or credentials. If a dependency is missing, consider suitable maintained alternatives such as statsmodels, PyMC with ArviZ, standard R models or the shared regression components. Preserve the estimand and necessary dependence assumptions. For custom uncertainty code, verify scores and weighting against the estimator's definition and a reference implementation or known case before interpreting intervals. Explain genuine resource or method gaps and their effect on the answer.

## Save evidence for later use

An output table is already reusable by run ID and filename. For named readings or comparisons across results, write an `outputs/*.science.json` index alongside the outputs with `research_methods.results.save_results(path, title=..., items=...)` or the R `save_results` from `source(Sys.getenv("RESEARCH_RESULTS_R"))`. When indexing an earlier artifact in this study, include its `run_id` in `source` and reference the original file directly.

For a saved `outputs/groups.csv`, a whole-table item is `{"key":"groups","label":"Group counts","kind":"table","source":{"file":"groups.csv"}}`. In R pass `items=list(list(key="groups", label="Group counts", kind="table", source=list(file="groups.csv")))`. Give each item a distinct key. To identify one record, add zero-based `rows` or a JSON `pointer` within `source`. Map `fields` such as `denominator` to exact column names on that record. Preserve unit, target, contrast, weighting, scope, method and references. Link members, draws and comparison bases as relations with role and source. Distinguish a usable point from an unsupported interval. Keep warnings at run level unless their scope is established. See `analysis/interpretation` for reusing these readings.

When a checked correction supersedes an output, register the exact old and adopted files with `code.artifact.replace` and a scientific reason. For JSON summaries, `json_fields` returns the adopted values for delivery. Check supporting details against those values and the actual settings. Keep independent sensitivity results separate.
