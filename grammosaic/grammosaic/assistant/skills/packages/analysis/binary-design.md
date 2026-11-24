# Design judgments for binary relationships

This part applies only to the current domain model for language binary events and aligned language-level or society-level measurements. Confirm original definitions, observation units, scope, the actual Y event direction, and X meaning. When research intent and definitions are sufficiently clear, implement the corresponding coding independently; clarify genuinely unresolved scientific questions rather than asking the researcher to fill in internal IDs, prior fields, or parameter questionnaires.

The current likelihood has one Bernoulli observation per language: average the complete linear predictor over the saved contribution rows within each language using 1/n weights, then apply logistic to obtain the language probability. Society contributions are not additional independent language observations; pure language designs retain one language contribution without inventing a society. The average is not of society probabilities, raw category codes, or location coordinates. Read language/society counts and actual contributions through `materials/data`.

Available materials need not all enter the model; conditional association does not automatically establish causation. Do not select variables by univariate significance or the lowest LOO score. Without X, investigate the event and background structure rather than inventing an X–Y relationship. Sparse categories do not automatically authorize merging, and ordinal variables are not automatically equidistant or monotonic.

Inspect category support, joint missingness, multiple language/society contributions, lineage and regional distributions, and within-family variation as relevant to the current doubt. These are design evidence, not a fixed checklist for every execution. Do not choose coding or priors after observing a preferred direction.

Structure depends on the estimand:

- Common conditional association: select scientifically meaningful common X, retaining BM and SPDE backgrounds when needed and supported.
- Family baseline differences: use family random intercepts; they do not answer whether X effects differ across families.
- Family differences in a particular X effect: common X, family intercepts, and family coefficients for that focal variable usually jointly address the question.
- Between-/within-family questions: decompose one focal variable, usually with family intercepts; add random within-family coefficients only for an actual question about within-family effect heterogeneity.
- Predictive gain from X or background description: construct the corresponding contrast without substituting predictive differences for association estimates.

These are not models that must be fitted in sequence. BM and family intercepts can explain similar variation; that does not automatically justify deleting either. Removing scientifically relevant background requires an actual reason; “simpler” alone is insufficient. Family coefficients do not provide geographically varying coefficients and cannot substitute for that implementation.

Contrasts should address specific doubts such as spatial confounding, family composition, heterogeneity, predictive gain, or prior sensitivity. To isolate a structural component's impact, hold other actual inputs and settings constant. Simultaneous changes compare a whole alternative design and cannot identify each component's contribution. Do not refit because a result is unwelcome.

Record adopted choices and open questions through `workbench`; read `analysis/binary-settings` when an actual calculation needs settings. Support during preparation is not the final sample. Original methods and results retain their own inputs; later designs do not reinterpret old runs.

Predictor source identity does not decide applicability. Use the actual observation unit, numeric representation and saved object alignment. Language-level X repeats its exact language value on that language's contribution rows; mixed language and society X retains the saved language–society mapping and one binary response per language. Pure language inputs need no invented society context; society predictors or society spatial components still require their actual source and coordinates. The current implemented model does not thereby gain other response families or additional varying slopes.
