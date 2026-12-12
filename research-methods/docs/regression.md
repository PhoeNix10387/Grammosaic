# Bayesian regression

## Bayesian regression predictors

Use `research_methods.models.bayesian_regression.build_predictors(terms, rows, intercept_prior=..., decomposition=None, family_roots=None)` on the eligible language sample. Each contribution row supplies `language_object_key`, optional `society_object_key`, and `values` keyed by the declared predictors. Supply numeric measurements or original category codes. Each language contributes total weight one. The returned contribution keys, weights, language keys, design columns, constraints, contrasts and resolved scales travel with the matrices. Inspect `issues` before using `design`. Category contrast priors use `CenteredIndexPrior(pairwise_sd=...)` on the linear predictor scale. Outcome mapping, likelihood, identifiability of outcome-specific parameters and response-scale summaries belong to the fit.

The public R helper `family_predictor_basis(family_root, design, columns, term=NULL, intercept=TRUE)` in `dependence/components.R` accepts the family IDs aligned with the design rows, column names and an optional resolved focal term. It returns the ordered families, intercept basis Z and slope basis D for the selected components. The existing BM and spherical spatial components can be used alongside these bases.

The common fitter averages contribution-level predictors on the linear predictor scale, then applies the inverse link once per language. This defines a different estimand from averaging society-specific probabilities under a nonlinear link. The contribution weights describe a language's exposure. They do not quantify uncertainty in a putative match.

### Freeze and fit an outcome

Import `freeze_regression_input`, `BernoulliLogit`, `GaussianIdentity` or `OrdinalLogit` from the same module. Pass a new file path, the outcome declaration, an `outcomes` mapping keyed by language, eligible `rows`, `terms`, and an `intercept_prior` for the Bernoulli or Gaussian intercept. For example, `GaussianIdentity(variable_id="length", unit="mm")` uses the original numeric values. Bernoulli takes a source-code-to-0/1 mapping. Ordinal takes source codes ordered low to high and estimates cutpoints, with logit P(Y ≤ k) = threshold[k] − η. The INLA POM backend requires each declared level to occur. An absent or null language outcome leaves before centering and weighting. An undeclared category raises an error.

Optional `phylogeny` and `language_references` freeze the normalized EDGE branch basis in likelihood order. Optional `spatial` settings (mesh_globe, range_km, range_probability, sigma, sigma_probability, point_role) and `coordinates` freeze the mesh recipe and latitude/longitude in degrees. With society points, key coordinates by (language, society). With language points, key them by language. Relative to its language each eligible contribution receives equal weight. The R reader projects the individual points onto the mesh before combining their spatial basis rows. One response per language enters the likelihood.

Source `dependence/components.R` and `models/bayesian_regression/regression_input.R`. Use `z <- read_regression_input(path)` and `r <- fit_regression_input(z)`. Optional INLA hyperparameter lists supplied at freeze time as `bm_hyper` and `likelihood_hyper` control branch precision and family-specific hyperparameters. Omitting them uses installed INLA defaults; sphere range and variance priors are explicit. Gaussian estimates residual precision unless fixed. For joint posterior inference, map draws of `coef_id` back to declared coefficients via `r$prior_mean + r$coefficient_transform %*% draw`. Read the Gaussian mean, Bernoulli event probability or ordered category probabilities on the appropriate response scale.

For ordinal outcomes the cutpoints set the location. The fixed-design rank and contrast diagnostics use differences between language rows after averaging contributions and applying the coefficient constraints. A shift shared by every language cannot be distinguished from shifting all cutpoints. These diagnostics describe information in the observed design alone, before any external constraints on the cutpoints. The stored predictor matrix and the prior retain their declared scales.

Supplying `family_roots` labels the language rows and supports a requested within/between decomposition of a fixed predictor. The common `fit_regression_input` includes the frozen fixed design and any declared BM and spatial terms. A varying family intercept or slope requires including the corresponding family basis explicitly in a model that fits those coefficients.

### Summarize fitted outcomes and paired profile differences

`regression_responses(r, profiles=list(observed=NULL), reference=NULL, n=1000L, seed=1L)` summarizes the mean response across the fitted languages from joint INLA posterior draws. Use a named list of replacement fixed-design matrices for comparisons. Keep the exact axes of `r$observed_design`, the original units after their declared scaling, and valid joint coding of category indicators. For each draw, the function retains the fitted dependence effects. It averages event probabilities, Gaussian conditional means, or each ordered category probability across languages. Supply a profile name as the reference to obtain within-draw differences. The returned tables use posterior medians and 95% equal-tail credible intervals. Probabilities and probability differences are fractions in the methods package. Marginal posterior medians of different category probabilities may sum to a value slightly different from one.

## Method references

The outcome family and link define how a linear predictor maps to the response mean for the Gaussian identity and Bernoulli logit cases. [Nelder & Wedderburn (1972)](https://doi.org/10.2307/2344614).

The common fitter uses integrated nested Laplace approximations. The ordinal family assumes proportional odds. The sign and response coding used by the implementation are defined above. [Rue, Martino & Chopin (2009)](https://doi.org/10.1111/j.1467-9868.2008.00700.x), [McCullagh (1980)](https://doi.org/10.1111/j.2517-6161.1980.tb01109.x).

For within- and between-family effects, group centering gives the two comparisons distinct interpretations. [van de Pol & Wright (2009)](https://doi.org/10.1016/j.anbehav.2008.11.006). For sources on optional tree and spatial components, see [dependence structures](dependence.md#method-references).
