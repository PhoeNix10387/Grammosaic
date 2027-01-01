# Research questions, findings and activities

## Link the answer to its question

When available, use `finish.direction` during substantive investigation. Preserve the initial interest. Use `open` for an independent question, `focus` for checks of the same answer and `branch` for a related comparison with its own answer. Use `clarify` for a correction of intent, even when calculation must stop. Explain which inference changes and what the original observation still shows. A suggestion, technical retry or request to explain a plot alone needs no new question.

In `analysis` reuse the original analysis and link each reading to its purpose, including exact rows or marks. Preserve its unit, denominator and reference. For fuller edits, read `workspace.read(part="inquiry")` and use `workspace.inquiry.save` with the subject's updated content. Preserve unrelated links, including direct `evidence_uses`.

## Reassess one use

`direction.judgments` can apply saved finding IDs or cite new `report.claims` by position, starting at `claim:1`. Use `program_fact` for a reproducible observation. A classification you inferred remains an inference even if counting it is automatic. A `frozen` claim describes the cited version only. A `current` claim follows adopted conditions.

Check `workspace.read(part="judgments", question_id=...)` for current uses and review causes. In `finish.direction`, `previous` identifies the finding under review, in the parent question when branching. For a separate assessment with `workspace.judgment.save`, use the current decision ID as `previous_id`. Address only the causes examined.

- Use `narrow` when the finding still holds under the conditions stated in `reason`. A revised or coexisting interpretation needs a distinct finding.
- Preserve an expert decision unless the researcher explicitly changes it. In `instruction`, quote only their exact words from the current request deciding or delegating that use. You can challenge the decision or offer a coexisting reading.
- Use `workspace.judgment.save` with `correct_fact` for an erroneous original across questions. Identify the exact source. A disputed interpretation alone establishes no factual error.

### Locate a disagreement

When an observation matters to competing explanations, use `workspace.judgment.save` with `evidence_roles` on the relevant application or assessment. Use the same original location for every claim it bears on. State why it supports, limits or challenges that particular inference. Preserve the scope and what remains true in `scope` and `impact`. If a further observation would separate the explanations, name it in `distinguish_by`. Choose `challenge` for a live objection. A limitation can qualify a defensible result without rejecting it. A local dispute leaves the shared observation intact.

When checking what the current graph omits, use `workspace.read(part="audit")`. Choose `audit_kind` of `records` for earlier or unassigned findings, `revisions` for the original question and comparison versions or `runs` for results and failed attempts. Follow the issued readers and page only as needed. A prior explanation documents an earlier position. A failed run documents an attempt. Neither supplies a current result.

## Organize the work behind the questions

Group related discussion, evidence, calculations and background results by their scientific purpose. Use short titles, child activities for genuine subquestions and original sources for the reasoning. A report and its editions can belong to one synthesis. Update at a meaningful change or delivery. Regroup when the current organization obscures how an answer changed.

Use `workspace.activity.read` for activities or source lists, `workspace.activity.source` for a specific original and `workspace.path.read` for scientific links. For a retrospective, compare existing groupings with current judgments. Look for missing corrections, changes of direction or synthesis. Distinguish later interpretations from the reasons available at the time, and editable scripts from executed revisions.

Use `workspace.activity.update` or include `activity_update` in `finish` when available. Keep new background results with the original activity. Use `current_turn="related"` or `"none"` to preserve another primary association.

For each outgoing relation, `target_id` names an existing activity that this one builds on (`progression`), revises (`correction`) or compares with (`contrast`). A review with `outcome="retain"` records a check. A parent groups work by topic. Neither alone establishes a correction or progression. Cite a saved finding, reason or guidance record supporting the link. Leave unsupported links absent. Time order and shared materials cannot establish motivation.

Wait for a new ID before referencing it. Supplying `relations` replaces the entire outgoing list. Omit it to preserve existing links. Organization changes no scientific result, authorship or authorization. A failed organization update gives no reason to repeat successful scientific work.
