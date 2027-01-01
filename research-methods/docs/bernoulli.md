# Bernoulli checks

Use one event per language only when that is the unit of the observation. For estimation use an explicit [response and predictor design](regression.md) or another appropriate estimator. The checks below are independent of the fitter.

## Language and contribution summaries

`research_methods.bernoulli.prior.prior_probability_summary(mean, variance)` transforms one Gaussian logit prior. It evaluates a single point. It does not describe a joint distribution of observations.

`research_methods.bernoulli.predictive.summarize_predictive_review` accepts joint probability draws in original contribution order. Contributions carry language keys, an optional society key, positive weights summing to one per language, and a shared observed binary value per language. All contribution rows of one language share each probability. For the replication law use `LANGUAGE_BERNOULLI_REPLICATION_LAW` from `predictive_types`. To check observations, pass a replicated outcome matrix with columns in sorted unique language order. Omitting `replicated_language_y` gives `status="probabilities_only"`. The probability histogram counts each language once per draw. There are no replicated observations, group checks or observed-data tail fractions for this result. Supply the input identity and, for posterior draws, the result identity. Preserve the seed, sampling law, component list and the meaning of any grouping. With `status="replicated_data_check"`, overall and family event rates use distinct languages as the denominator. Society-area and nominal predictor rates divide by the sum of the original contribution weights in that group. A single language can contribute to several groups with the same outcome. Retain each group's `denominator_kind`, `denominator` and `contribution_indices` when comparing rates.

For phylogenetic checks, supply a finite basis in contribution order with identical rows for each language. Spatial checks omit pairs lacking coordinates and report the omitted weight.

## Inclusion

Define the at-risk units with `research_methods.diagnostics.inclusion_outcomes(eligible_keys, included_keys)`. A language lacking an applicable outcome need not be eligible. An inclusion model concerns membership in a declared set. It cannot by itself establish why an observation is missing. Use the common fit with inclusion as the event and with predictors observed on that frame. General replicated-data checks accept any binary inclusion event. `research_methods.bernoulli.inclusion_predictive.summarize_inclusion_predictive` additionally checks a binary grouping variable and geographic groups when those specific inputs exist. Supply each grouping option once and cover every observed label. Groups with no languages have zero counts and undefined rates.

### Recording and subsequent verification

Use `research_methods.diagnostics.recording_profile(eligible_keys, recorded_keys, present=..., absent=...)` for a fixed list of equally weighted units with one applicable binary event each. Mark original recording once. Supply current evidence for presence and absence separately. A published but ambiguous code can remain unresolved. A later verified event can be known outside the original records. The positions in `unresolved_rows` refer to the order of the eligible keys.

Within each of the frame, recorded and unrecorded sets, the event count lies between confirmed presences and the set size minus confirmed absences. This bound allows each unresolved event to vary independently of the others. Empty sets have no event rate. The limits describe feasible counts without assigning probabilities to completions. Shared facts, uncertain eligibility and unequal contributions require a joint analysis of their constraints.

Let the recorded and unrecorded count intervals be [a,b] and [c,d]. For a proposed whole-frame event count `assumed_total=T` the recorded event count x can run from max(a,T−d) to min(b,T−c). For a frame of N units with R recorded, each endpoint returns **paired** recording fractions x/T and (R−x)/(N−T). An empty denominator gives `None`. Mixing extrema from different endpoints can produce an impossible table. `conditional` stays `None` until a total is supplied or all events are resolved. Its basis distinguishes a hypothesis from complete verification. No hypothesis modifies the observations.

Changes in the recorded contrast can be compared with changes in the complete contrast. These finite counts cannot on their own establish an editorial practice, a causal pathway or ignorable missingness. See [Manski (2005)](https://doi.org/10.1016/j.ijar.2004.10.006) on identification, [Rubin (1976)](https://doi.org/10.1093/biomet/63.3.581) on the missingness mechanism and [Hernán, Hernández-Díaz & Robins (2004)](https://doi.org/10.1097/01.ede.0000135174.63482.43) on selection bias.

## Conditional information-equivalent sample size

For this isolated diagnostic, source `bernoulli/conditional_information.R` and supply `local_ess(X,p,C,contrasts)` with a full-rank design, probabilities, latent covariance and coordinates of each contrast. The conditional Bernoulli comparison holds the fitted design, contrast and marginal variances fixed. Let X be the language-level fixed-effects design projected into independent coordinates under its constraints. At the explicitly chosen evaluation point, p is the inverse logit of the posterior mean language linear predictor. Define D as the diagonal matrix with entries 1/[p(1−p)]. Let C be the language-level latent covariance from the frozen phylogenetic and constrained spatial projections at the selected dependence hyperparameters. For a contrast vector c and L fitted languages, the working-model calculation is

    V_dep = [Xᵀ(D + C)⁻¹X]⁻¹
    V_ind = [Xᵀ(D + diag(C))⁻¹X]⁻¹
    ESS_c = L (cᵀV_ind c) / (cᵀV_dep c)

The independent reference removes cross-language covariances and retains all nuisance fixed effects. Neither covariance estimate adds fixed-effect prior precision. The quantity can exceed L for a difference contrast. A singular design, undefined curvature or unsupported contrast has no numerical estimate. This local calculation conditions on the selected hyperparameters. It measures information for the stated contrast, not the efficiency of sampling a Markov chain. [Implementation](../src/research_methods/bernoulli/conditional_information.R)


Each zero-sum factor block uses orthonormal coordinates T, giving X = X_L T and c = Tᵀ c_full. Record the evaluation point for each dependence hyperparameter, for example its posterior median. The BM contribution is σ² B_L B_Lᵀ. For spatial precision Q, constraint H and language-level projection A, the spatial contribution is A [Q⁻¹ − Q⁻¹Hᵀ(HQ⁻¹Hᵀ)⁻¹HQ⁻¹] Aᵀ. Average the original society projection rows within each language before evaluating this expression. Continuous contrasts retain the frozen increment.

The solver uses the constrained positive-definite system without jitter. A reciprocal condition number at or below the square root of machine precision after column scaling yields an unavailable estimate. The local approximation conditions on the fitted hyperparameters and does not propagate their uncertainty.

## Method references

INLA provides one option for estimating latent Gaussian models. Family centering separates within- and between-family comparisons. [Rue, Martino & Chopin (2009)](https://doi.org/10.1111/j.1467-9868.2008.00700.x), [van de Pol & Wright (2009)](https://doi.org/10.1016/j.anbehav.2008.11.006).

Sources for the tree basis, spatial field and their priors are given in [dependence structures](dependence.md#method-references). Sources for replicated-observation checks and PSIS-LOO are given in [prediction and evaluation](prediction.md#method-references).

The conditional information-equivalent sample size is defined by the contrast-specific variance ratio above. Cite that implementation and the saved contrast for this quantity. A reference about MCMC sampling efficiency would describe a different estimand.
