# Binary language model reference

Use this reference to prepare, fit or maintain a model with `research_methods.models.binary`. Module names below are relative to that namespace. For functions that can be used across model families, see the [statistical toolkit](../README.md).

The executor uses R, INLA, fmesher, Matrix and jsonlite. Language-level PSIS-LOO also requires the R package loo.

## Design and observation unit

Each language contributes one Bernoulli response. When several societies contribute to a language, the model averages their linear predictors using equal weights of 1/n before applying the inverse link. The design, phylogenetic projections and spatial projections use the same language aggregation.

Predictors can be language-level, society-level or a combination. Language-level values are aligned by language identity across contribution rows. A language-only design uses one contribution per language and needs no society catalogue. The number of ordinary predictors has no fixed cap. Source roles are optional metadata. Categorical effects use sum-to-zero blocks, and continuous scales are resolved on the final sample. The design supports family-varying intercepts and, for a focal predictor, varying slopes and between-family/within-family decomposition.

- `schema.ConstructionRequest` and `schema.CandidateRow` describe inputs, priors and scales. Supply analysis values, availability, original categories and language and society identifiers. Source locations are optional.
- `design.construct_preview(request, rows, *, decomposition=None, family_roots=None)` resolves common support, contribution weights, scales, centered categorical blocks, continuous terms, decomposition, constraints and identifiable directions. It returns the design, contributions, contrasts and any design issues before fitting.

## Frozen inputs and fitting

1. `execution.freeze_files(output, *, specification, terms, design, contributions, metadata=None, bm=None, families=None)` writes matrices, CSV and JSON to an existing directory. Terms record actual scales or category mappings. The design records the matrix, parameter columns, prior precision and constraints. Contribution rows carry language, society, family, response, weight, society count and coordinates. Unused coordinates may be `None`.
2. `execution.prepare_input(output_directory, ...)` creates a directory, runs numerical preparation in R and records the input identity. Supply the resolved design and contributions. Metadata may include contrast definitions, counts and caller-specific information.
3. `execution.fit_input(input_directory, output_directory, *, expected_input_id=None, authorization=None, run_r=None, runner=None, stop_requested=..., on_process_started=None, seal=True)` verifies the frozen input, runs R and returns results, material descriptions, file identities and execution status. Standalone calls seal the result by default. Grammosaic uses `seal=False` and completes its domain checks while the result is `awaiting_validation`.

The host can supply a stop callback and register the numerical process before it proceeds. When the host exits, its managed process group is terminated. The R programs in `models/binary/r/` save the joint posterior and adapt that material for predictive checks, LOO, local ESS and inclusion analysis. The general PSIS-LOO calculation lives in the package's `validation.R`. Grammosaic handles task scheduling and registers outputs with the study.

## Saved results and model-specific diagnostics

| Task | Interface and interpretation |
| --- | --- |
| Read joint draws | `posterior.read_shared_posterior(directory, *, input_id, binding, contributions, specification=None)` checks the saved posterior against its input and binding. `posterior.validate_shared_posterior` checks an in-memory mapping. `posterior.posterior_probability_draws` applies the full effects and original language aggregation. |
| Summarize probabilities and effects | `probabilities.summarize_joint_draws` uses the original inputs, contributions and joint draws for categorical and continuous predictor summaries. `decomposition_probabilities` defines the decomposition targets. `decomposition_results.derive_decomposition` returns coefficients at both levels, pairwise differences and their design support. |
| Read predictive checks | `predictive.summarize_predictive_review` and `predictive_summaries.derive_checks` summarize observations, probabilities and replicated responses under the fitted design. `inclusion_predictive.summarize_inclusion_predictive` summarizes the inclusion model's checks. |
| Evaluate language-level prediction | `loo.run_saved_loo` and `loo.read_saved_loo` reuse and verify saved joint draws. Supply a request in the output directory identifying the original fit and posterior material. |
| Estimate local information ESS | `ess.validate_local_ess_targets`, `ess.run_saved_ess` and `ess.read_saved_ess` use the saved fit and design, including the parameter or contrast axis. This information-equivalent sample size is defined for the supported BM/SPDE model using its independent reference and local curvature. For MCMC sampling efficiency, use diagnostics appropriate to the chains. |
| Fit an inclusion model | `inclusion.prepare_input` and `inclusion.fit_input` take caller-selected language inclusion observations, a BM matrix, priors and paths to the original mesh resources. The caller defines the eligible population. |
| Compare saved predictions | `comparison.same_observations` and `comparison.paired_elpd_difference` check common language responses and compare paired predictive scores. |

Tests cover synthetic draws, substitute fits and numerical preparation in R. The calling application supplies source interpretations, research decisions and user-facing presentation.
