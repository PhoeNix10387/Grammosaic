# Decide what the observations can distinguish

Identify the substantive contrast, the unit being compared and the population to which the answer refers. A count can describe the observed sample. Extending it to other languages, historical change or a mechanism requires evidence for that further inference. If plausible linguistic readings would change the question and the sources leave the choice open, seek the researcher's judgment.

## What was observed?

Read the original coding, expert corrections and category support. Identify the event and reference for a two-level outcome, the unit and meaningful increments for a quantity, or the ordered levels and direction for an ordinal response. Numerical category codes carry no metric by themselves. Combining categories changes the measurement. Keep the declared recoding and its exclusions accessible. Sparse levels warrant studying support before deciding whether any contrast is estimable. Avoid selecting a coding, adjustment or prior because it favors the hoped-for conclusion.

Locate the unit of the observation separately from the unit providing predictors. For one outcome per language, several societies may provide real contributions to that language's exposure, represent competing matches to it, or be distinct observation units for another question. These lead to different scientific models.

- For joint contributions, specify how they combine and normalize the weights in the intended population. The shared language regression combines weighted contributions to the linear predictor before applying the inverse link. Averaging fitted probabilities gives a different target under nonlinear links.
- For mutually exclusive possible links, evaluate plausible whole assignments or use a mixture of likelihood contributions with justified probabilities. Respect dependencies between assignments and constraints on who may be matched together.
- For genuine repeated observations, preserve their identities and model the dependence. Duplicating one reported language outcome over its matches would increase apparent information.

In a paired sample, `outcome_support` distinguishes original observations from contribution rows. Descriptive weights alone establish neither exposure shares nor match probabilities.

For a joint model, explain the exposure and combination rule in `joint_exposure` on the relevant `exploration.form` use. In Python, `grammosaic.research.contribution_readings.exposure_axis(mounted_sample, weights=...)` returns a Contributions axis in member order and one original outcome per language. It defaults to equal shares. Carry the rationale into `freeze_regression_input(exposure_basis=...)` and pass any different weights explicitly to both steps by `(language_key, society_key)` using `contribution_weights` for the freeze.

For competing matches, `research_methods.contributions.Contributions.align` builds an axis whose `expectations` and `log_likelihood` methods accept `interpretation="exclusive_candidates"`. Use a mixture only where its assignment assumptions hold. A joint restriction across assignments may call for comparing complete scenarios instead.

For distinct community, variety or time attestations, `research_methods.contributions.scoped_components(records, values, comparability=...)` takes one ScopedObservation(origin, language, scope, works) per source observation and matching numeric or indicator rows. Use versioned observation IDs and work keys, never new pair IDs. Without a comparability rationale this is a source audit only. Inspect shared sources and actual variation before interpreting within- and between-language estimates.

Where membership matters, use `materials/sample-formation` to trace joint coverage, exclusions and repeated contributions. Distinguish missing observations from deliberate scope, unsuitable definitions, unresolved matching and calculation-specific exclusions.

## What could vary in a repetition?

For generalization, identify shared outcomes, repeated links, common ancestry, geographic proximity and dominant groups that could move this contrast together. Inspect the support on each side. Justify which units can vary independently. A pair ID cannot account for two shared endpoints. Clustering by language leaves possible dependence between languages. Compare credible structures at the same target when the distinction matters. State when too few groups or overlapping patterns leave uncertainty unresolved. Distinguish the consequences of an assumed covariance from effects actually estimated with data.

For a fixed linear contrast, `research_methods.dependence.inference.variance_projection` takes signed coefficients by observation and assumed covariance components. Align the actual tips and coordinates. Keep membership, coefficients and marginal variances fixed to isolate correlation. Shared variation can cancel across sides or accumulate within one side. The estimate stays fixed by construction. A refit can change how much each row influences the estimate, even at the same target. Report changes in magnitude separately from changes in precision, and keep the assumptions behind each calculation.

## What varies where?

A pooled contrast may concern differences between families, within families, or both. To investigate within-family comparisons, inspect which families have relevant variation and actual contrast support. For a continuous predictor use the group mean and the deviation from it on a common scale. For nominal measurements decompose indicator columns into compositions and deviations. Record the target population and the weights used to construct those means. A contrast of family means needs support across families too.

A varying intercept describes different baselines. A claim about family-specific associations requires a varying coefficient, explicit interaction or separate supported contrast. A lineage covariance and geographic field encode particular dependence assumptions. Neither follows automatically from having a family label or coordinates. Different components may compete for the same variation. Consider support for separating them and what an omission would mean for the question.

For a substantive association, justify the adjustment set and assess plausible alternative explanations. For prediction, specify the intended unseen cases and what the predictor may know about them. For an effect of changing a model component, compare alternatives on the same support with other choices fixed where possible. When several things change at once, attribute the difference only to the combination. A predictive gain alone cannot establish an association's mechanism.
