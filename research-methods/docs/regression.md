# Bayesian regression

## Bayesian regression predictors

Use `research_methods.models.bayesian_regression.build_predictors(terms, rows, intercept_prior=..., decomposition=None, family_roots=None)` on the eligible language sample. Each contribution row supplies `language_object_key`, optional `society_object_key`, and `values` keyed by the declared predictors. Supply numeric measurements or original category codes. Each language contributes total weight one. The returned contribution keys, weights, language keys, design columns, constraints, contrasts and resolved scales travel with the matrices. Inspect `issues` before using `design`. Category contrast priors use `CenteredIndexPrior(pairwise_sd=...)` on the linear predictor scale. Outcome mapping, likelihood, identifiability of outcome-specific parameters and response-scale summaries belong to the fit.

The public R helper `family_predictor_basis(family_root, design, columns, term=NULL, intercept=TRUE)` in `dependence/components.R` accepts the family IDs aligned with the design rows, column names and an optional resolved focal term. It returns the ordered families, intercept basis Z and slope basis D for the selected components. The existing BM and spherical spatial components can be used alongside these bases.

The common fitter averages contribution-level predictors on the linear predictor scale, then applies the inverse link once per language. This defines a different estimand from averaging society-specific probabilities under a nonlinear link. The contribution weights describe a language's exposure. They do not quantify uncertainty in a putative match.

### Freeze and fit an outcome

Import `freeze_regression_input`, `BernoulliLogit`, `GaussianIdentity` or `OrdinalLogit` from the same module. Pass a new file path, the outcome declaration, an `outcomes` mapping keyed by language, eligible `rows`, `terms`, and an `intercept_prior` for the Bernoulli or Gaussian intercept. For example, `GaussianIdentity(variable_id="length", unit="mm")` uses the original numeric values. Bernoulli takes a source-code-to-0/1 mapping. Ordinal takes source codes ordered low to high and uses ordered cutpoints, with logit P(Y ≤ k) = threshold[k] − η. The INLA POM backend requires each declared level to occur. An absent or null language outcome leaves before centering and weighting. An undeclared category raises an error.

Optional `phylogeny` and `language_references` freeze the normalized EDGE branch basis in likelihood order. Optional `spatial` settings (mesh_globe, range_km, range_probability, sigma, sigma_probability, point_role) and `coordinates` freeze the mesh recipe and latitude/longitude in degrees. With society points, key coordinates by (language, society). With language points, key them by language. Relative to its language each eligible contribution receives equal weight by default. The optional `contribution_weights` mapping keyed by (language, society) supplies positive weights that are normalized within each language. This choice affects predictor scaling, fixed design and spatial projection together. A frequency weight for independent observations has a different interpretation. The R reader projects the individual points onto the mesh before combining their spatial basis rows. One response per language enters the likelihood.

Source `dependence/components.R` and `models/bayesian_regression/regression_input.R`. Use `z <- read_regression_input(path)` and `r <- fit_regression_input(z)`. Optional INLA hyperparameter lists supplied at freeze time as `bm_hyper` and `likelihood_hyper` control branch precision and family-specific hyperparameters. Omitting them uses installed INLA defaults; sphere range and variance priors are explicit. Gaussian estimates residual precision unless fixed. For joint posterior inference, map draws of `coef_id` back to declared coefficients via `r$prior_mean + r$coefficient_transform %*% draw`. Read the Gaussian mean, Bernoulli event probability or ordered category probabilities on the appropriate response scale.

For Gaussian observations set `likelihood_hyper={"prec": {"fixed": True, "initial": -2 * math.log(0.4)}}` to fix the residual SD at 0.4. The aliases `theta1` and `log precision` also resolve to `prec`. Supply only one. For three ordered categories, `{"theta1": {"fixed": True, "initial": -0.3}, "theta2": {"fixed": True, "initial": 0.5}}` gives cutpoints −0.3 and −0.3 + exp(0.5). Each subsequent internal coordinate is the log of a positive gap. The POM fit requires all cutpoints fixed or all free. Prior and joint posterior draws repeat fixed coordinates on the response model's parameter scale.

With free ordinal cutpoints a common shift of the language predictors is confounded with a shift of all cutpoints. Rank and contrast diagnostics use between-language differences after averaging contributions and applying coefficient constraints. Fixing every cutpoint anchors the location. Diagnostics then use the unshifted design, still without an extra intercept. Check spatial resolution at the [actual supplied positions](dependence.md#check-spatial-resolution-at-the-analysis-sites).

Supplying `family_roots` labels the language rows and supports a requested within/between decomposition of a fixed predictor. The common `fit_regression_input` includes the fixed design and only declared additional components. To estimate independent varying intercepts and/or a varying term, pass `family_effects=FamilyEffects(intercept=DeviationScale(sigma=1,tail=.05), slope_variable="X", slope=DeviationScale(sigma=.5))` and aligned roots at freeze time. With a tail probability, the PC prior places this probability above the given SD. Omitting the tail fixes that SD. The slope scale is the SD per resolved continuous increment or of a category pair difference under an orthonormal centered basis. For a decomposed focal term, the slope applies to its within-family component. Inspect within-family support and heterogeneity information before interpreting variation. A proper prior can yield finite predictions in groups with no empirical slope contrast.

### What to compare across fits

Pass decoded freezes to `compare_regression_inputs(before, after)` to inspect membership, outcome coding, contribution identities, weights and model settings. When columns differ the comparison does not pair design rows by position. Even on identical input, check the event, reference profile and averaging target used at prediction time.

When comparing dependence assumptions, keep the units, predictors and contrasts fixed. If only some languages have direct tree tips, compare structures first on those languages. Report expanded samples using proxies or grafted tips separately. Inspect the [overlap of relationship structures](dependence.md#overlap-of-tree-and-spatial-covariance) at the spatial scale in question.

The frozen design records `raw_rank` before constraints and `condition_number` on the constrained design in its fitted units. Interpret `rank`, `diagnostic_condition_number` and `diagnostic_scale` on the numerical basis used to assess estimability. Rescaling this basis leaves the fit and the prior unchanged. When applying a frozen continuous term to a new profile, use `((x - origin) - offset) / amount` from `resolved_scale`. The displayed `reference` can lose a small offset when measurements have a large common origin.

### Solver signals on the response scale

`read_regression_input` uses R's `tools::sha256sum` on the exact bytes it parses. The fit, joint draws and `regression_responses` retain `input_sha256`. When reusing draws, the response carries their original `seed` and count. The identifier refers to the frozen input file. Record any later changes to a model separately.

| `solver_status` | Basis and interpretation |
|---|---|
| `failed` | An explicit negative `solver_ok`. The summary contains diagnostics only. Drawing or scoring a failed fit stops. |
| `unknown` | The success flag or the mode code is missing or unusable, or the two `mode.status` reports conflict. Inspect the recorded diagnostics before interpreting any estimate. |
| `warning` | The solver reported success with a nonzero mode code or a warning during fitting or drawing. Review the code and messages. |
| `ok` | Explicit success, mode code zero and no recorded warnings. |
| `not_applicable` | Prior simulation, without a fit to the observations. |

`numerics` preserves `solver_ok`, `mode_status`, warning text and conflicting mode reports. Solver success says little about observational support, approximation error or sensitivity to priors. For an interval boundary close to a consequential value, examine Monte Carlo uncertainty and reasonable changes in specification.

## Multiple contributions to one outcome

Use `research_methods.contributions.Contributions.align(keys, weights=...)`, with a sequence of unique (unit, source) pairs and optional relative weight mapping. The matrix of predictors supplied to `expectations` and `log_likelihood` has one row per draw and one column per source pair. Returned columns follow `axis.units`. Observed outcomes for scoring are keyed by unit. Supported families are `bernoulli`, `gaussian` and `ordinal`. Gaussian density needs `sigma`. Ordered expectations need `thresholds` and ordered likelihoods also need the sequence of `levels`.

- Under `joint_exposure`, the unit experiences the combination of contributions. Average the linear predictors, then apply the response function. The common R fit uses this interpretation.
- Under `exclusive_candidates`, each unit has a single unknown source. Compute the weighted mixture of the candidate response distributions. Use this likelihood during estimation, including the specified mapping uncertainty. Averaging predictions from a joint-exposure fit alone cannot turn it into a mixture fit.
- Equal likelihood weights for candidate links require substantive justification. These computations assume weights given externally. Where several language assignments are constrained together, express the uncertainty over joint assignments. Marginal weights alone cannot reconstruct a joint mapping.

For independent use, `within_between(values, groups, weights=...)` returns the centered group means, deviations, grand mean and group means of the supplied units. It decomposes the actual unit rows. Project multi-source predictors to language units first if the comparison concerns languages.

### Original observations and counting rules

Equal shares for several rows of one language specify [descriptive weights](sensitivity.md#allocating-contributions-and-estimating-a-contrast). Joint exposure requires a separate argument for the membership and scale of combination. See [Tranmer et al. (2014)](https://doi.org/10.1111/rssa.12021). For linear predictors −1 and 3, transforming their average with the inverse logit gives 0.731. If exactly one source applies and each is equally probable, the average probability is 0.611 and the likelihood changes. Propagate linked choices through [complete assignments](sensitivity.md#competing-and-linked-assignments). The frozen regression records the contribution and language counts, scale and optional `exposure_basis`. State any unverified aggregation assumption with the estimate.

For actual community, variety or time-specific attestations use `research_methods.contributions.ScopedObservation(origin, language, scope, works)` once per original. Resolve duplicated reports of the same scope first. Pass continuous measurements or category indicators in the same order to `scoped_components(records, values, comparability=..., weights=...)`. Without a repeated language or a comparability argument, inspect the scope and source audit only. Otherwise the result includes within-language deviations, differences of language means from the grand mean and indicators of variation at both levels. Weights apply to originals, equally by default. One language supplies no between-language contrast. Shared works may induce dependence even across distinct attestations.

## Joint draws and response profiles

Use `d <- regression_joint_draws(r, n=1000L, seed=1L)` for one reusable set of draws. Save it with `saveRDS`. The rows of `eta`, `beta`, optional `family_slope`, Gaussian `sigma` and ordinal `thresholds` share the draw order. The observation axis follows `language_keys`. A fixed Gaussian precision uses the explicitly declared log precision. `regression_profile_eta(d, X)` recomputes the predictor for the indicated fixed-design profile, including changes in any varying slope. This is conditional prediction for the original language coordinates. A prediction for a new family requires its own model and integration over unknown effects.

### Summarize fitted outcomes and paired profile differences

`regression_responses(r, profiles=list(observed=NULL), reference=NULL, n=1000L, seed=1L)` summarizes the mean response across the fitted languages from joint INLA posterior draws. Pass the saved joint draw object in place of the fit to reuse the same draws. Use a named list of replacement fixed-design matrices for comparisons. Keep the exact axes of `r$observed_design`, the original units after their declared scaling, and valid joint coding of category indicators. For each draw, the function retains the fitted dependence effects. It averages event probabilities, Gaussian conditional means, or each ordered category probability across languages. Supply a profile name as the reference to obtain within-draw differences. The returned tables use posterior medians and 95% equal-tail credible intervals. Probabilities and probability differences are fractions in the methods package. Marginal posterior medians of different category probabilities may sum to a value slightly different from one.

Use `regression_profile(z, variable, value)` on the frozen R input to change a category code or an original-unit continuous measurement. For a decomposed continuous predictor, supply `layer="within"` or `layer="between"` and a deviation in original units. These are controlled changes of one coordinate holding the other layer fixed. A decomposed category requires an explicit composition profile. A layer with zero observed variation does not support a curve. Check support for the full contrast before interpreting any profile. `standardized_draws` retains the paired values by draw, profile and outcome component.

For linear predictor contrasts use `research_methods.models.bayesian_regression.decomposition_results.derive_decomposition(design, term, coefficient_draws, design_columns=...)` with family decomposition metadata, the resolved term, a mapping of names to aligned coefficient draws, and the complete design columns. The within effect, between effect and paired difference retain both focal variation and identification in the full fixed design. The unit is the declared linear predictor. On a logit scale form odds ratios draw by draw before summarizing.

`regression_log_likelihood(d)` uses the aligned observations and posterior draws to compute one log likelihood per draw and language. For ordered outcomes it uses differences between successive cumulative probabilities in log space. For Gaussian outcomes the density uses the residual SD from the same draw. See [prediction](prediction.md) for evaluation, and [Bernoulli checks](bernoulli.md) for event-specific summaries.

## Method references

The outcome family and link define how a linear predictor maps to the response mean for the Gaussian identity and Bernoulli logit cases. [Nelder & Wedderburn (1972)](https://doi.org/10.2307/2344614).

The common fitter uses integrated nested Laplace approximations. The ordinal family assumes proportional odds. The sign and response coding used by the implementation are defined above. [Rue, Martino & Chopin (2009)](https://doi.org/10.1111/j.1467-9868.2008.00700.x), [McCullagh (1980)](https://doi.org/10.1111/j.2517-6161.1980.tb01109.x).

For within- and between-family effects, group centering gives the two comparisons distinct interpretations. [van de Pol & Wright (2009)](https://doi.org/10.1016/j.anbehav.2008.11.006). For sources on optional tree and spatial components, see [dependence structures](dependence.md#method-references).
