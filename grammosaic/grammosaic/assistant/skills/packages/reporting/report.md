# Write a report a typologist can read independently

Work from the evidence for the requested question. Writing or revising a report does not authorize new sampling, recoding, fitting or analysis.

## What work did the researcher request?

- For a standalone document, including a revised manuscript for circulation, use `workspace.report.generate` with a `ReportDraft`. Keep discussion or a requested inline rewrite in the conversation. The `report` group exposes drafting. The `revise or publish report` group exposes local edits. For proposed changes to a maintained work that the researcher will decide, select the `report_suggestion` product, use the current published `report_id`, set `suggestion` and keep `complete=false`. A suggestion grants no authority to publish.
- For a revision, use the specified edition. A readability edit can draw on its delivered argument and supporting evidence. Reopen a calculation when a disputed number, missing condition or changed finding could alter the passage.
- For an explanation of a passage, `workspace.report.read` in its default body mode shows the delivered prose and captions. Explain it directly. A report records what was said and preserves access to the evidence behind it.

## Check the study in both directions

When a draft relies on earlier work, look beyond the open conversation. `workspace.report.read(reading="audit")` indexes the study before writing. Supply `report_id` to compare a draft or edition with other branches. Follow the supplied readers where an objection, different target, omitted case, unsuccessful analysis or correction might change a sentence. A directory page does not cover the remaining pages. Prior requests are history. Use the current researcher's mandate to decide whether to investigate further or narrow what can be written from existing work.

For contested statements, `reading="revision"` locates the text and `reading="trace"` with its `claim_path` returns the edition's support. Follow page links for longer outlines, tables or related passages. Study notes may record a disagreement separately from findings. Check whether a proposed counterexample belongs to the population of the claim and give the reader the basis for that connection. Consider whether two sources depend on the same observation. Shared material alone establishes neither agreement nor a contradiction. Carry consequential changes through the title, summary, captions and conclusion. Recheck affected passages after returning from the research project. A local copy edit or passage explanation rarely needs a study-wide review.

## Build the argument around the linguistic question

Introduce the phenomenon in familiar language. Why compare these cases, and which explanations could the evidence distinguish? Put the linguistic question before database codes and estimates. Where motivation or interpretation depends on prior work, cite the relevant passage and explain what it contributes. Work on a related construct can motivate a comparison without directly addressing the same outcome.

Explain how the adopted measures represent the phenomenon. Cite source definitions where the reader first needs them. If a measure answers a narrower question, carry that restriction into the conclusion. State what one observation represents, how sources were connected, who entered the comparison and why. Keep languages, societies and paired records distinct. Overlapping reasons for exclusion cannot be added as successive losses.

Explain a method through what changes, what stays fixed and what is averaged. Use the sample, coding, estimand and checks from the actual calculation. Current material edits leave a saved result's inputs unchanged. If a detail is missing, `workspace.read` locates analyses and reports, `code.list` locates products, and the original readers supply particular estimates and conditions. A writing task rarely needs full posterior arrays or observation tables.

Let the findings develop the answer. Explain the magnitude and uncertainty of the main pattern. Show how a further comparison supports, qualifies or changes its reading. A check that adds no qualification may need only a sentence. When several features changed together, preserve differences in membership, measure, unit and conditioning. Agreement across catalogues may support robustness to coding while shared observations and uneven coverage limit generalization.

Relate the result to the motivated expectation. A compatible result can leave a proposed mechanism untested. A conflicting result may narrow an explanation to a different population or condition. Identify the supported answer and any consequential unresolved alternative. Give the reader enough detail to understand the limitation without opening a note.

### What could a reader misinterpret?

- **Contrast and scale.** Distinguish a proportion, a subgroup compared with the full sample and two groups compared directly. Name the reference, contributors and any overlap. For weighted rates, explain the represented population and actual sample sizes when known. Reversing the same category pair adds no independent evidence. Separate observed frequencies from modeled quantities (`analysis/interpretation`).
- **Uncertainty.** Zero means no difference on a difference or log-ratio scale. One means no difference on a ratio scale. An uncertain estimate cannot establish absence. An interval crossing its reference in only one analysis does not by itself establish a change in association.
- **Diagnostics.** Explain the consequences for the particular claim. An unsuccessful attempt to run a check leaves fit unknown. A completed adverse check supplies evidence of a problem. Expected probabilities alone cannot demonstrate replicated observations. Fit, comparative prediction and robustness address different questions. Include priors, parameterization or diagnostic values where they affect interpretation.

## Tie each statement to the right evidence

Use the current question, applicable expert guidance and findings at their saved scope. An observation, hypothesis and interpretation have different standing. Attribute the interpretation to its author. Only `researcher_confirmed` on the relevant question's use records researcher endorsement. A closure explains scope and stopping. It cannot replace evidence for a numerical or linguistic claim.

Keep each claim focused enough to show which words its sources support. Attribute the actual work or chapter, author and year when known, preserve the passage location and make indirect attribution clear. Let the exporter assign reference numbers and links.

- **Study evidence.** Use `evidence_refs` for the study's calculations, records, uploaded data and notes. For a data passage or a researcher's own statement cite its exact text (`research.history` at `/data/value/items/N/text` for a message) with `source_use=passage`. Distinguish a reported correction from a firsthand observation. Neither belongs in the bibliography. Use `basis=program_fact` for an observed data record or calculation. Separate researcher decisions from inferences. Use `judgment_kind=hypothesis` for an untested mechanism. Put any additional restriction specific to a claim in `qualification`, leaving it empty if already covered in the prose.
- **Source readings.** Put exact readings of literature, literature uploads, web pages and source definitions in `source_refs`. Recover a missing address with `evidence.sources`. Use the passage's `source_ref`, the supplied `citation.source_ref` or a writing entry's `result_ref` at its actual scope. Use `source_use` to distinguish a lead or bibliography from wording, an author's view and a reported empirical result. A locator or search snippet alone cannot establish those claims. Repeated readings can clarify a discrepancy while retaining one source basis. See `literature` for further verification within the researcher's limits.
- **Published methods.** Cite each supported step with the corresponding canonical URL from `method_references` in that claim's `method_references`. For an attribution of method alone use `source_use=method`. Use `source_refs` for other papers read in the study. A method citation cannot establish this study's findings.
- **Named results.** On a claim or caption, `result_refs` takes the exact `code.artifact` reading selected by `result_keys`. A run directory or nearby estimate cannot identify that quantity. The report can display the selected values, scope and recorded diagnostics. Explain their meaning and verify what supporting detail is actually present.
- **Saved comparisons.** Use `comparison_refs` on the relevant claim or figure with the finding's `record_id` and zero-based `comparison_index` in `key_comparisons`. The report supplies the event, basis, group rates and applicable percentage-point difference. Explain the implication. See `reporting` for binding a new comparison to actual CSV evidence when needed.

### Whose judgment is being used?

When adopting a saved finding in a paragraph or caption, cite its `record_id` in `judgment_uses`. A finding read or a comparison already links that finding. Select `question_id` for a shared finding. Use separate passages for different applications of the same finding. Check its status and restrictions with `workspace.read(part="judgments", question_id=...)` or the original `research.record.read` when needed. Preserve the source and comparison citations. An independent synthesis of the same observations need not adopt the earlier interpretation.

Pending or withdrawn interpretations cannot support a current conclusion. For a past position, set `use="historical"` in `judgment_uses` and explain what changed, why and what still holds. A still-valid count from a frozen sample can support a current claim at that scope. If the investigation revises a judgment for one question, record the change there. Correct the underlying fact only when the evidence warrants it.

## Choose the prose and figures to save

Give the work a `title`. Arrange `blocks` in the order the reader needs. Use headings for the sections you actually need, including methods or appendices. Short notes may need none. In a paragraph, split `claims` where their evidence, scope or question changes. Two sentences can use the same finding for different questions. Keep connected prose, including any necessary spacing. Keep execution logistics and internal IDs out of the prose.

For an `example` retain the attested string in `text`. Give the language, exact locator, any supplied aligned form–gloss pairs, a translation and any material transcription changes. Keep a quotation distinct from its translation. Attach precise evidence to the example, quotation or authored table itself. Use `table` for author-arranged material. Select the original calculation or saved table when quoting computed results.

Choose saved figures that clarify the comparison. Keep category direction, units, labels and sample consistent with the evidence. Explain unfamiliar marks, uncertainty and special categories in the caption. Use descriptive figure names until numbering is assigned on export.

- `kind="artifact"` takes the original `run_id`, `name` and caption. Native `*.view.json` charts retain plotted data. For a promised attachment, select the permitted file explicitly and check `embedded_downloads` on the rendered edition. A plot extract may omit individual records. Link separately delivered files directly and say where to find them. The reading copy excludes attachments.
- `kind="visualization"` takes `visualization_id`, caption and optional `reading` or `object_keys`. The readings are `linked`, `map`, `phylogeny`, `sample` and `missing`. A display selection leaves the analysis sample unchanged.

If a figure is unavailable, check the saved inventory and the feedback for that selection. Use only products for the stated estimand. Do not substitute another result, refit or invent an attachment.

## Revise an edition or suggest a change

Use `reading=revision` for editable paths and support. Check the affected passage in context, including titles, captions, the conclusion and other restatements. Shared evidence flags places to inspect. It does not establish that every passage needs changing.

Preserve the researcher's edits in the manuscript. Keeping their wording does not grant permission to publish their conversation. Use `earlier_reply_files` and the linked handoff to distinguish companion files from other work. Check affected deliverables within the request and keep originals intact.

For a printable brief use the revised edition's reading copy. Keep the main argument, figure and qualifications concise. Link the edition and explain how to download and print that copy. The browser sets the final page count. A previously exported file stays on its original edition. If the researcher requested a particular separate format, deliver and verify it when authorized or identify what is missing. A writing-only request permits no script execution.

For a local change, send `report_id` and `text_edits` or `citation_edits` with `complete=false`. Replace the affected prose in place. Use exact `claim_path` values for citation edits and to disambiguate repeated text. Supply each changed list in full. Omitted lists stay intact. Captions accept `result_refs`, `comparison_refs` and `judgment_uses`. The claim's basis, source roles, method and other evidence citations belong on prose. For a full replacement, `reading=draft` retrieves the structured narrative. Supply the full report with `revision_of` naming the exact base. Keep the IDs of retained blocks and statements even when moved. Omit IDs for new pieces or an independent work. If a statement is split or merged, recheck each resulting citation and any manual wording. Never transfer references by proximity.

The primary report is a reading preference. Optional maintenance requires maintenance enabled on the current published primary work and a material change in the argument. Respect an exploratory trial, a narrower request or instructions to leave the report unchanged. Extra support for an unchanged claim can stay with the question. To propose local edits, include `suggestion` explaining which evidence changes each affected passage and what stands. Keep the scope and citations with the claim. The researcher can accept or decline individual passages. Flag interdependent changes explicitly. Link the published base and finish the substantive answer. Read the current edition before further edits and respect pending or declined changes. Omit `suggestion` for a requested update.

## Check and publish a requested delivery

Save the draft with `complete=false`. A standalone report leaves scientific closure open. If a persistent mandate requests a final report, bind its current supported or evidence-limited `closure_record_id` at draft save and publication (see `research/delegation`). An interim draft can be linked later using `report_id` and that review with `complete=false`. Check the resulting edition. A mandate without a requested formal report follows its agreed delivery terms.

Resolve any `source_citation_issues` at the indicated passages. Check the exact saved edition via the receipt's `body_read`, including rendered comparisons, denominator or weight basis, direction, visible qualifications and `source_links`. Only when the receipt returns `checked_caption_changes` can the earlier body review cover unchanged content. Verify that rendered caption change against the evidence.

For displayed labels and numerical support use `reading=figures`. Use `details` for expanded text and permitted records. Use `html` to inspect markup. Inspect embedded data in the source file, not the encoded download. Text cannot verify visual geometry. `judgment_citations` identifies uses by question. `judgment_updates` and `evidence_updates` locate changes alongside the fixed text. A possible link calls for checking the selected records or script. A narrower interpretation can leave other uses and counts intact.

After corrections, check the revised edition. Publish the latest checked draft with `complete=true` and its `report_id` without resending the prose or edits. Link the published report in the reply.
