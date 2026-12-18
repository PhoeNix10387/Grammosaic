# Study inclusion and coverage

Define the eligible population, then record which units entered the analysis. Compare included and excluded units on characteristics observed in both groups. The substantive response can have any scale. Use a selection model through open code when the comparison warrants one. Explain which selection processes the available fields can reveal and which rely on unobserved information.

## Compare like populations

Keep a record for each eligible unit, including those with no usable outcome, and define exactly what inclusion means. Use the saved members and exclusion details from the analysis being read. Availability of a source, possession of a matching key, a usable link and an observed value are distinct stages. Multiple losses can overlap. An indicator created only among complete observations cannot estimate entry into that set.

The function inclusion_outcomes in research_methods.diagnostics aligns a chosen eligible population with its included keys. For a model of entry, use predictors observable for both entrants and nonentrants, and examine support within the groups of interest. A field unavailable for all excluded cases cannot separate their propensities by that field. Where repeated contributions represent one language, avoid counting them as independent inclusion events. Inspect the actual dependence structure and the sensitivity to influential weights.

Record how coverage and participation rates differ by relevant lineage or region and what remains unidentified. Save the inclusion definition, full denominators, missing reasons and any fitted quantities as distinct named results. A model of entry alone does not identify the influence of unobserved outcomes or remove selection bias. For adjustment or imputation, state the additional assumptions and use a sensitivity comparison on the stated target. Read analysis/diagnostics for a check of inclusion predictions.
