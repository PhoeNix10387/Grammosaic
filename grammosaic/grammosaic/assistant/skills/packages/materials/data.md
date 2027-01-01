# Reading observations, materials and calculation inputs

## Which version answers the question?

- For a public definition use `variables.read`. Its default and shared interpretations are candidates. A code file of kind `observations` uses public `measurement_ids`, source definitions and deterministic source meanings within the requested scope and collection. It inherits no shelf choices or shared research interpretations.
- For a study measurement use `measurement.read` with the material ID and, for a retained version, its `adoption_digest`. New `exploration.read` queries take saved material IDs in `variables`. Use `sample_variables` to hold a larger joint sample fixed while displaying a subset. `column_id` and `sample_column_ids` distinguish adopted columns even when `variable_id` repeats. Align readings by original object and keep their scopes distinct. Two readings of an object supply one object.
- For an attachment, `request.query` records the exploration as sent and `value` gives its resolved query. A processing attachment keeps the ordered inputs, provisional choices and settings in `request.draft`. Pass the complete `read_query` to `exploration.read` as `query`, including `input_materials` and any hidden sample columns. IDs alone can resolve to newer versions. If the draft lacks a query, discuss the recorded proposal without substituting current data.
- For an existing figure use `workspace.visualization.read` with the original selection. For grouped `coverage` use the returned `column_id` and group key. `group_key=null` selects the unknown group. Omit `coverage` for the whole view.

## What does a code establish?

`source_code_counts` counts original observations in scope before pagination, including repeated and unresolved codes. An absent row adds no synthetic null. Where available, `source_cell_counts` preserves literals before missing markers were decoded. Separate absent, null and empty fields from scientific unknowns and mixed categories. A numeric-looking code or ordinal declaration alone cannot justify a numerical distance.

A count of coded exceptions tests a generalization about the table. When a specific example carries the linguistic claim, inspect its original code, definition, coding note and cited evidence as available. A coded absence need not reflect an explicit negative statement in the description. Distinguish positive evidence, an explicit exclusion and an unresolved reading. A narrower definition can change which side a record supports. State what was actually checked. If the evidence conflicts, preserve the code and test how the disputed reading affects the claim. See `materials/reuse` for scoped interpretations and `analysis/methods` for alternatives.

Use `exploration.sample` with `view=observations` and the table's ordered `column_ids` and `cell` for both axes of its members. For excluded or unknown records use the full sample with one `column_id` and exact `observation_ids`. Separate records scanned, members with a coding comment, notes actually read and passages verified. Check page indices in `coding_notes` against the saved observations and works. Follow shared sources or conversions when a doubt may affect other cases. A shared key indicates a link within one edition. Different keys can cite the same work.

Look for evidence that could change the claim. Silence or one alternative construction alone cannot rule out all qualifying constructions. Check the relevant descriptions and classification of each example used to establish a cross-family claim. Report supported findings while identifying unresolved cases. Targeted checks cannot estimate the overall error rate.

Choose the operation by what changes.

- `measurement.interpret` records a justified meaning for one current material. It leaves source values and completed inputs intact. Use `materials.transform` for recoding.
- `materials.scope` selects language lineage or society Area. An unrestricted selection (`null`) differs from an empty one. To try a different interpretation alongside the original, clone the adoption with `save_as_new=true` even at the same scope, then revise the returned copy.
- `materials.categories` changes participation using exact typed codes. `included_codes=null` removes the restriction and `[]` selects none. `save_as_new=true` preserves an alternative. A known mixed category keeps its meaning even if excluded. `selected_units`, `excluded_by_selection_units` and `excluded_code_counts` describe uniquely usable originals. Joint membership requires both `unit_usable` and `selection_eligible`. Duplicate and missing reasons remain visible.

## Source objects and correspondences

Within a source use the original `object_key`. Across language sources, a published Glottocode must resolve to a unique original object per source in the joint frame before value filtering. Even a second object without a usable measurement can make the link ambiguous.

Use `data.connections` for original records and public coverage. After `variables.read(lookup_objects=...)` each candidate's `read` is a next call. Execute `read.tool` with `read.arguments` to obtain the actual records and values.

For a consequential record, follow its `provenance_read` or use `kind=observation` with the database `source` and exact `observation_id`. Distinguish the observed variety, community and period from the linked language, society or publication year. Read the original value, code definition and notes together. A coder, chapter author and field observer can be different people. Follow `chapter_read` for the editor's account and a work's `catalogue_read` for possible originals. Keep value citations separate from references attached to particular examples.

- `kind=objects` resolves exact fields on the same record. Check flagged disagreements between `glottolog_iso639_3` (direct) and `iso639_3` (any candidate). Keep distinct objects sharing a code. `kind=object_features` takes one canonical `object_id` in `object_ids` and optional same-source `measurement_ids`. Leave `usable_only` off to inspect all requested observations. An empty list for a requested measure means no source row. Compare competing rows in `raw_record`. Page locators stay in its source field. Match `source_works` to this page’s `works` by edition and key. A citation identifies a source but does not verify a passage. Counts use public defaults. `data.source_schema` identifies sources offering measurement discovery and those offering only object lookup.
- `kind=coverage` distinguishes observed objects, usable objects and distinct usable Glottocodes. A null `matched_sample` means joint coverage was not evaluated. For both Grambank and WALS with social measures, `language_source` selects the correspondence. With one language source it confirms that source. Omit it for a language-only intersection. `society_collection_id` requires a society measure. Reuse a returned `sample_ref` with `exploration.sample` or as a `common_sample` file.
- `profiles` identifies correspondence tables by language source and society collection. Measurement datasets may share one population. For `exploration.read` check `descriptive.matching` against the requested `matching_language_source` or retained `pairing_from`. Links are chosen independently of usable values. One language can contribute several societies, each requiring its own joint observations. See `materials/pairing` for competing assignments.

To show joint language–society coverage, use `finish.sample_coverage` with successful paired `exploration.read` receipts for the actual collections. Explain the proposed comparison and its limits. The figure distinguishes languages, societies and contributions. Changing several required measures together cannot isolate one predictor's cost. Use `exploration.compare` to trace membership and weight changes. Overlapping losses preclude subtracting marginal missing counts to recover a joint denominator.

## Which records entered the calculation?

For an existing result, inspect `code.read` and the run's remount addresses. Compare the saved inputs with the executed program and member or exclusion artifacts. A script can restrict rows or change weights after loading them. Trace joint membership, endpoint identities and contributions with `materials/sample-formation`.

For a new calculation in `code.execute`, choose files by the question.

- `materials`, `context` and `sample` use saved `material_ids`, including derived measures. Respect each adoption and scope. Use separate named files for different society collections. `common_sample` retains a frozen selection. An audit from `exploration.diagnose` can recover unmatched candidates and overlapping losses. `pairing_scenario` retains both sides of a comparison.
- `source_table` exposes native fields. Use the schema and `record_id_column` from `data.source_schema` or the export. Select the required native fields in order without duplicates. For `_source_row` filters and ordinal `record_ids` use positive decimal strings without leading zeros. Recomputed coverage has no original row number.
- `matching` includes decisions, candidates, both populations and unmatched languages. `attributes.object_keys` takes canonical object IDs. Join observation exports on their declared identity fields. Glottolog `classification` supplies roots, children, topology or node attributes. A classification node can lack a measurement object.
- For numerical EDGE paths, grafts and separate non-tree effects, mount `phylogeny` with attribute `reference_ids`. For a frozen sample, `exploration.sample` with `view=relationships` supplies the aligned mount and tip and coordinate coverage. Inspect individual endpoints with `object_key`. An exact society link does not imply an exact tree leaf. A spatial term needs the location of the unit it models. Check membership and within-language weights when requiring sites or tips.

## External links

Where each source object may have one adopted target, save `outputs/*.pairing.csv` to reuse the decisions. `grammosaic.data.samples.pairing.pairing_row(source_id, candidates, target_id, basis, target_values)` takes a mapping from target IDs to values. Use `target_id=None` for pending or unmatched cases. Keep one row per source ID and derive counts and figures from the same rows, using `pairing_status=usable` for analysis. Reuse by `run_id` and `artifact_name`. Link revised decisions as a new artifact.

For joint coverage of an adopted external measure use both material IDs. `materials/measurement-format` describes how to bind output units to verified source objects. Distinguish the observation level counted from the objects eligible to receive a summary.
