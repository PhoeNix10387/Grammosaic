# Finding data for a concept

A source label is a lead. Assess the observation unit, coding direction and conditions that determine which cases the measurement can distinguish. When extending an existing study, compare the proposed reading with the saved judgment and material version it would change.

## Find and check candidates

For a known measurement, `variables.read` opens its definition and codes. For named objects, include `lookup_objects`. The object lookup supplies candidate identities only. Execute each relevant candidate's `read` by calling `read.tool` (`data.connections`) with `read.arguments`. That call returns actual values and original records, including absent or multiple observations. Keep ambiguous and unmatched objects distinct. For an export or calculation, `for_table=true` adds native table schemas.

For a concept search, give `search_variables` one group per distinct concept. Preserve the researcher's meaning and qualifiers in `concept` for reranking. Use source terminology in `keywords` for BM25 and a single coherent `natural_language` query for vector retrieval. Hypothetical codebook wording can help without adding conditions. Supplement a search when it reveals a gap or an informative term. Repeated hits provide no additional evidence of relevance.

Use the ranked summaries to shortlist. Check `retrieval_paths` for keyword-only searches and reported gaps. A planned keyword search can be complete on its own. `data.source_schema` without a source lists which catalogues support discovery. Report the limits of the actual search before drawing conclusions from an empty result.

Follow `definition_read` or batch the needed IDs in `variables.read`. A code list can settle a coding question. If a distinction turns on original instructions, open the linked `variables.source` section or use `variables.source.search` for a phrase across full documents. A chapter can cover several measurements. For example, when it contrasts two constructions, check which the coding rule includes.

Distinguish presence from a rating conditional on presence. Combined categories may leave the components unresolved. Identify the denominator and keep substantive categories, special raw codes, unresolved ratings, failed conditions and inapplicable cases separate. A normalized missing count cannot recover the frequency of a special code.

If a gap between construct and definition remains, use relevant expert guidance or conceptual evidence to refine the search or bound the comparison. Explain why the choice changes. A published association still needs evidence in this sample. Compare definitions and units before combining proxies.

## Recommend or adopt

For a requested list use `purpose=candidate_list`. If the search returns no candidates, it publishes the empty groups automatically. Otherwise call `publish_candidates` with the returned batch and candidate numbers. Include each group once, even if empty. A direct match requires a matching `variables.read` of that version. For an adjacent measure explain the gap. Use `applicability` for a scoped judgment when warranted. Keep coverage and significance claims tied to actual data.

Publishing cards leaves the materials unchanged. Within authorized work, use `workspace.bag.add` to adopt a supported measurement. Use its `adopted_materials` IDs for exploration. Respect explicit exclusions. To associate that exact reading, scope and codes with a question, use the saved `adoption` and purpose in `workspace.inquiry.save` under `material_uses`. Different questions can use different versions. Reopen one with `measurement.read(material_id, adoption_digest)`. Only the actual calculation establishes how it was used.
