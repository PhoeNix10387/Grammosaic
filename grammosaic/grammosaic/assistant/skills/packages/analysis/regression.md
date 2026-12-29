# Regression for a defined observation process

The shared fitter uses one outcome per language. It combines contributions to the linear predictor before applying the inverse link. This is appropriate for joint exposure when the weighting rule represents the process. For mutually exclusive possible matches, see `analysis/design` for mixture likelihoods and whole assignments. Alternative estimators can reuse individual components.

## Match the design to the observations

In Python, `research_methods.models.bayesian_regression.build_predictors` takes contribution rows with `language_object_key` and, where applicable, `society_object_key`. Preserve category mappings, continuous scales, centering and support. An empty term list allows a baseline or background question.

For the shared R fitter, use `freeze_regression_input(path, outcome=..., outcomes=..., terms=..., rows=...)` in the same Python module. Declare the event codes in `BernoulliLogit`, the numeric unit in `GaussianIdentity` or the ordered levels in `OrdinalLogit`. Check the likelihood assumptions, including proportional odds for the ordinal model, whose thresholds carry the intercept. Key outcomes by language and any `contribution_weights` by the original pairs. Missing outcomes leave before predictors are scaled. Verify the retained language keys and save the frozen JSON.

Choose the structures the question needs.

- `FamilyEffects` enables a varying intercept or coefficients for a declared predictor. Family labels alone supply no random effect. `FamilyDecomposition` separates a focal within-family contrast from a between-family one with separate priors. Check which families actually supply each comparison.
- A phylogenetic covariance requires a tree, branch lengths, root, normalization and an alignment of tips to language keys. For a freeze, supply `phylogeny` with `language_references` keyed by language. Explain the treatment of missing or shared tips.
- A spatial field needs the coordinates relevant to the process. Key language locations by language and society locations by contribution pair. Inspect coverage and duplicate sites. Record the mesh, range in km and scale assumptions. A field for baseline variation alone gives no estimate of geographic variation in a slope.

Calibrate priors against meaningful changes on the predictor or response scale. Centering, scaling and contrast coding matter. A prior on a constrained category coefficient can imply a different spread for a difference between levels. State the direction, units and threshold of any tail probability on a standard deviation or spatial range.

## What does the tree or location represent?

For installed data, `exploration.sample` with `view=relationships` reports joint coverage. Use its mount or a `kind=phylogeny` file with a name such as `relationships.json` and either `sample_ref` or `scenario_ref`. In a multi-source join choose the original language site with `column_id`. Members map `language_key` to `language_object`, `society_key` and `reference_id`. Align by stable keys. The `objects` map uses the original endpoints.

For one endpoint, pass `object_key` to the relationships view. Check `geography` and `evidence.tied_reference_points` for Area assignments. Exact ties differ from nearby candidates. Use `lineage`, `edge_matches` and `reference` under `evidence` to distinguish direct EDGE leaves, inherited references and grafts.

For normalized Brownian motion in Python, `research_methods.dependence.phylogeny.foundation_bm_branch_basis(phylogeny, frame)` takes `phylogeny_reference_id` from each retained `reference_id` in analysis order. Shared references share increments. Group and independent effects have no tree edges. For custom paths, `bm_branch_basis(paths, depths, frame)` uses the original root and lengths and requires `donor_glottocode` alongside the reference ID. Identify nodes by full path because local labels may recur under different parents.

## Fit or reuse a model

In R, `source(Sys.getenv("RESEARCH_METHODS_R"))` exposes `align_observations`, `observation_projection`, `family_predictor_basis`, `spherical_spde` and `project_spherical_points` for use with a chosen likelihood. For the shared regression, then `source(Sys.getenv("RESEARCH_REGRESSION_R"))` and decode the saved artifact with `z <- read_regression_input(path)`.

For an authorized fit use `fit <- fit_regression_input(z)`. Check `numerics` for `mode_status`, `solver_ok` and warnings. A failed fit supports a diagnostic alone. For unknown or warning status, trace the actual signals and qualify any interpretation. Solver success leaves observational support, model adequacy and finite-draw precision to be assessed separately.

For several contrasts, reuse `regression_joint_draws(fit)` with its original keys, parameter axes, settings and draw order. `regression_profile(z, variable, value)` builds a profile in the frozen design. For a decomposed continuous term choose `layer="within"` or `layer="between"`. A decomposed category needs an explicit composition design. Give each profile a meaningful name, change and unit. `NULL` keeps the observed design. Check joint support (`analysis/interpretation`).

`regression_responses(draws, profiles, reference=...)` accepts joint draws or the fit. It averages conditional responses equally over fitted languages and takes differences from the named reference within each draw. For a native chart and table, `source(Sys.getenv("WORKBENCH_REGRESSION_R"))` and call `write_regression_views(result, title)` on the response summary. Use `component_labels` for readable event or level names. Cite the saved outputs actually used.

## Would a dependence assumption or mesh change the reading?

`compare_regression_inputs(before, after)` on decoded Python snapshots locates changes in membership, outcomes, weights, design and settings. Check profiles and averaging populations separately. To isolate sensitivity to genealogy, location or their combination, hold the event, observed units, weights and prediction population fixed where possible.

For a joint model, `relationship_alignment(z, range_km)` compares projected tree and constrained spatial covariance at a stated range. Near-collinear shapes or components absorbed by the fixed design leave little separate information. The cosine describes the design. It cannot establish contact or diffusion.

For mesh resolution, `spherical_diagnostics(z$spatial, range_km, sigma)` returns site variances, pair distances and correlations. For large inputs, restrict `pairs` with a two-column matrix of position keys. Apply contribution weights on both covariance axes for response-level comparisons. These covariances condition on fixed hyperparameters. To isolate resolution, vary `mesh_globe` at fixed sites, range, field SD, constraints and design. If refits are warranted and authorized, compare the same contrast, interval and predictions allowing for simulation error. Assess alternative ranges or priors separately on a stable mesh.
