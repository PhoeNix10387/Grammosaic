# How a sample was formed

Name the denominator in the researcher's terms. A source observation, a language, a society, a pair and a weighted contribution can give different counts. To explain a loss, establish the same unit and a subset relation before subtracting totals. Equal totals can conceal changes in membership.

## Recover a proportion or difference

A frozen `sample_ref` identifies membership. Reuse `table_read` or the original weighting and ordered `column_ids` for the axes of an `exploration.sample` table or cell. Choose `row_proportion` or `column_proportion` to hold the conditioning category fixed, or `joint_proportion` for the whole sample. Follow `denominator_read` for the members. `in_cell` flags numerator contributions.

For unfamiliar codes consult `view=levels` on the relevant column. `unavailable_codes` explains exclusions and `unavailable_roles` identifies limits of this comparison. A literal zero may denote a category in one source and uncertainty in another. An eligible event absent in a group with positive support has rate zero. An excluded code or missing denominator cannot establish that rate.

For a two-group `estimate` supply `outcome_id`, `category` for a proportion and `contrast` with `column`, `reference` and `comparison`. The difference is comparison minus reference. In `view=members` choose `estimate.part` of `reference` or `comparison` for a full denominator and `reference_event` or `comparison_event` for its numerator. `search` or `parent_index` locates a contributor.

Explain which units receive one share.

- `members` counts each row once.
- With `equal_language`, `estimate.allocation_scope=sample` (default) divides one share per language entry over all its retained rows. Other categories can absorb part of its share. Use `compared` for a contrast to divide over the union of its two groups instead. Other rows keep their positions with zero contribution.
- For a grouped estimate, `equal_language_within_group` grants one share in each group the entry represents.

Keep membership fixed to isolate a change of weights. Trace `estimate.part=shared_languages` across both groups and `repeated_languages` for repetition within the comparison. Separately check the original observations shared across groups. If resampling by language, carry all its contributions together.

These inverse cluster size and within-group weights describe observed contributions. They establish neither independence nor an interval. With `exact_only` compare restricting to exact links at parent weights (`retain_parent_weights`) with redistributing weights after removal. Check `removed` and `reweighted` contributors.

## Define comparable samples

Use `exploration.form` for a preview or freeze without fitting. Provide the saved materials each use needs. A baseline may need only an outcome. A description needs no outcome. `question_id` pins versions adopted for that question among the selected materials. It adds no columns. Use `counterfactual` for excluded materials only on an explicit what-if request.

The outcome sets the default counting unit. Language comparisons default to equal language shares. Specify `unit=society` for society counts. A mixed table with no outcome or unit counts pairs. For a joint exposure hypothesis explain how multiple societies bear on one language observation. A target population can exceed the enumerable frame. The stated `denominator` describes intent. Check executed filters separately.

Compare each use with joint support, including changed weights on retained pairs. `relative_to_joint` traces shared original keys. Ambiguous projections leave overlap unknown. Shared members alone cannot make different outcomes or prediction tasks comparable.

A frozen design's `selection` preserves a use for `exploration.sample` or a named `exploration.sensitivity` baseline. Use `joint_selection` when supplied to restrict that use to comparable joint support, or the returned `mount` in code. Link the issued design handle for the full comparison.

For fixed originals across measures, use the requested `exploration.lists` edition as `member_list_ref` in `exploration.read` or a materials input. Check what matched. Save on request or for actual reuse with `exploration.lists.save`, using the supplied selection receipt's `result_ref` in `command.source_ref` or audit conditions in `command.rule`. Reapply conditions to a new `sample_ref` only on request. Compare additions and removals.

## Locate losses and support

For a saved sample, `exploration.sample` lists stages and units. To trace a loss, read `view=formation` with the returned stage and column where applicable on the full parent sample. A source record can be blank. A scoped object can have no source row. A candidate link can remain unaccepted. See `materials/pairing` for language–society decisions.

In `exploration.diagnose` use `audit.base` of `candidates` for unmatched endpoints as well as pairs, `corresponding` for losses after pairing or `joint` for survivors. Keep an `exact_glottocode` subset for comparisons among those pairs. Return to the parent for earlier losses. Availability patterns partition units by connection and unavailable columns on present endpoints. Marginal reasons can overlap.

`base_codes` and a contrast restrict the reference. `complement=true` reverses a selection inside it. `matched_before_complement` gives the original count. Even an empty intersection needs valid selectors. Read IDs and site positions from `view=members` and lineage IDs from `view=points`. For original records and direct inputs use `view=records` or a separate unweighted `common_sample` audit mount with `rows[].original`.

For group rates use `view=groups` with `by`. Compare selected `units` with `base_units` in each reference group, retaining zero numerators. Check `group_sources`. WALS `wals_family`, `wals_genus` and immediate `wals_parent_id` need not describe the same level as Glottolog `family_root`. Inspect the path and node level. A pseudo-root can group unrelated languages. Distinguish an isolate, an unresolved link and an administrative grouping. Compare classifications on fixed members before changing coverage. A mean of group rates and a count of groups with a majority answer different questions.

For support follow `support_read` or use `base=joint` with a contrast and outcome. `two_sided_groups` counts strata with both arms. `observed_contrasts` checks distinct outcome observations, or primary endpoints without an outcome. One observation (`observed`) can recur across many paired rows (`observed_rows`), even on both sides. Constant outcomes across records, one observation and no observation provide different evidence.

Concentration uses selected observed rows without analysis weights. Inspect `view=groups` for strata or `view=works` for cited works. Match member IDs to arms and reopen the original records. Check bibliographic identity across catalogues. An absent citation leaves provenance unknown. A related measure may encode the same fact. A conflicting independent proxy for applicability warrants inspecting both records. It cannot erase an attestation or establish structural absence by itself.

For a reported estimate compare these members, endpoint keys, definitions, eligibility and weights with the actual run (`materials/data`). Where one language contributes several societies, distinguish their counts and the language's total weight.
