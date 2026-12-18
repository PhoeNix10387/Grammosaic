# Use regression components for a defined observation process

The library is optional. Use the likelihood, estimator and software appropriate to the research. These components share a predictor design for language-level responses. They do not require a preselected modeling sequence. Consult the selected method references and cite those supporting consequential choices.

## Align support before computing

In Python, `research_methods.models.bayesian_regression.build_predictors` constructs a design from contribution rows. Follow the exact language and optional society object keys. Save category mappings, centering, continuous scales and support. Language-only designs need no invented society. An empty term list allows an intercept or background question. Supply explicit contribution weights where needed. For competing candidate matches, `research_methods.contributions.Contributions` can instead combine predictions or likelihoods under the chosen interpretation. Use an estimator matching that likelihood. A joint-exposure fit and a mixture over exclusive links are different analyses.

To use the joint-exposure R fitter, call `research_methods.models.bayesian_regression.freeze_regression_input` with declared terms, rows, outcomes keyed by language and one outcome specification. Use BernoulliLogit for a defined binary event, GaussianIdentity for a conditional mean on a numeric scale or OrdinalLogit for ordered categories with proportional odds. Check the corresponding likelihood assumptions. Ordered thresholds carry the intercept. Verify retained language keys after exclusions, including any missing responses, before interpreting the resolved design. Save the JSON as an artifact.

## Declare only the structures the question uses

- FamilyEffects enables the requested intercepts or coefficients. A classification alone supplies labels. Use a FamilyDecomposition for a focal within/between contrast where justified. Its two layers have separate priors. Changing this structure changes the estimand.
- A phylogenetic covariance needs a specified tree, branch-length assumptions and unambiguous tips aligned to the language keys. Verify root, normalization, coverage and how outstanding tips are treated. A family label cannot substitute for a branch path.
- For a spatial field, specify the language or society location relevant to the process. Society locations attach to the exact contribution pairs. Inspect coordinate coverage and duplicates. Use actual distances and record the mesh and scale assumptions. A baseline spatial field does not estimate a geographically varying predictor coefficient.
- Elicit priors on meaningful changes of the linear predictor or response. Recentring, scaling and contrast coding affect their interpretation. A coefficient prior for a constrained categorical design can differ from the prior for a difference between two levels. A tail probability on a standard deviation or a spatial range is a prior calibration. Document the direction, threshold and units. Check induced implications and sensitive choices as warranted.

## Compute once and retain reusable evidence

Source Sys.getenv("RESEARCH_METHODS_R") and Sys.getenv("RESEARCH_REGRESSION_R") in R. Fit the frozen file with fit_regression_input(read_regression_input(path)). Use regression_joint_draws on that fit for reusable draws. Keep draw order, observation keys, parameter meanings, conditioning and consequential settings together. Inspect numerical diagnostics. A successful process exit alone says little about convergence or support. Separate approximation warnings from judgments about the scientific model.

For a custom model, reuse only applicable components such as the observation projection, family basis, a spherical field or a fixed design. Save needed objects, diagnostics and named quantities with their actual inputs through the same workspace. See analysis/interpretation for joint contrasts and analysis/diagnostics for checks. Neither a new fit nor a new simulation is necessary to read an existing estimate.
