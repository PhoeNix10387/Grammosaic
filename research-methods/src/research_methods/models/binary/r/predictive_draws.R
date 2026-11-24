# Joint contribution probabilities from frozen v3 objects; never fits or generates Y.
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 3L) stop("Expected phase input_directory output_directory")
phase <- match.arg(args[[1]], "prior")
input_dir <- normalizePath(args[[2]], mustWork = TRUE)
output_dir <- normalizePath(args[[3]], mustWork = TRUE)
if (identical(input_dir, output_dir)) stop("Draw output must not overwrite frozen input")
for (package in c("INLA", "fmesher", "Matrix", "jsonlite")) {
  if (!requireNamespace(package, quietly = TRUE)) stop(paste("Missing package", package))
}
read_json <- function(path) jsonlite::fromJSON(path, simplifyVector = FALSE)
request <- read_json(file.path(output_dir, "request.json"))
integer_arg <- function(value, name, lower, upper) {
  if (!is.numeric(value) || length(value) != 1L || !is.finite(value) ||
      value != floor(value) || value < lower || value > upper) stop(paste("Invalid", name))
  as.integer(value)
}
draws <- integer_arg(request$draws, "draws", 1, 2000)
seed <- integer_arg(request$seed, "seed", 1, .Machine$integer.max)
manifest <- read_json(file.path(input_dir, "manifest.json"))
metadata <- read_json(file.path(input_dir, "input.json"))
stopifnot(identical(metadata$specification$observation_model,"language-mean-linear-predictor-v1"))
runner_file <- sub("^--file=","",grep("^--file=",commandArgs(),value=TRUE)[[1]])
source(file.path(dirname(normalizePath(runner_file)), "../../../dependence/components.R"))
source(file.path(dirname(normalizePath(runner_file)),"language_projection.R"))
source(file.path(dirname(normalizePath(runner_file)),"family_heterogeneity.R"))
source(file.path(dirname(normalizePath(runner_file)),"predictive_joint.R"))
if (!identical(manifest$id, request$expected_input_id) ||
    !identical(manifest$version, "wide-relationship-numeric-input-v3") ||
    !identical(metadata$contract, "wide-additive-binary-relationship-v3")) {
  stop("Frozen v3 input identity mismatch")
}
prepared <- readRDS(file.path(input_dir, "prepared.rds"))
data <- read.csv(file.path(input_dir, "data.csv"), stringsAsFactors = FALSE)
if (!identical(prepared$metadata, metadata) || !identical(prepared$data, data)) {
  stop("Prepared objects do not match frozen input")
}
backend <- metadata$backend
parameters <- metadata$specification$parameters
n <- nrow(data)
if (n != metadata$counts$contributions || n < 1L || draws * n > 5000000 ||
    (!is.null(parameters$phylogeny) && nrow(prepared$B) != n) ||
    (!is.null(parameters$spatial) && nrow(prepared$A_spatial) != n) ||
    max(abs(tapply(data$weight, data$language_object_key, sum) - 1)) > 1e-10) {
  stop("Invalid contribution design or requested output too large")
}
set.seed(seed)
eta <- matrix(NA_real_, draws, n)
components <- NULL
hyper_draws <- NULL
result_id <- NULL
sampling <- NULL

if (!is.null(request$result_directory) || !is.null(request$expected_result_id)) {
  stop("Prior draws must not bind a fitted result")
}
prior_draws <- joint_prior_predictors(prepared,backend,parameters,draws)
eta <- prior_draws$eta
components <- prior_draws$components
hyper_draws <- prior_draws$hyper_draws
sampling <- prior_draws$sampling
if(phase=="prior") {
  projection <- language_projection(data)
  eta <- language_average_predictors(eta,projection)
  components <- lapply(components,language_average_predictors,projection=projection)
}
if (any(!is.finite(eta))) stop("Joint linear predictor draws are non-finite")
rows <- function(x) lapply(seq_len(nrow(x)), function(i) as.list(unname(x[i, ])))
output <- list(version = "joint-contribution-probability-draws-v1", phase = phase,
  observation_model="language-mean-linear-predictor-v1",
  input_id = manifest$id, result_id = result_id, draws = draws, seed = seed,
  contribution_count = n, language_count = length(unique(data$language_object_key)),
  contribution_order = "frozen_data_csv_order", probabilities = rows(stats::plogis(eta)),
  linear_predictors = rows(eta), component_coverage = as.list(c("fixed",if(!is.null(parameters$phylogeny)) "phylogeny",if(!is.null(parameters$spatial)) "spatial",if(!is.null(metadata$specification$family_heterogeneity)) "family")),
  complete_joint = TRUE, outcome_generation = "not_performed", sampling = sampling,
  conditioning = list(design = "original_common_sample", weights = "original_1_over_n_language_weights",
    mesh = if(!is.null(parameters$spatial)) "original_prepared_mesh" else NULL, missingness = "fixed_observed_pattern"),
  actual_priors = list(fixed = backend$fixed, category_blocks = backend$category_blocks,
    dependency = parameters, family=metadata$specification$family_heterogeneity), runtime = list(r = R.version.string,
    INLA = as.character(utils::packageVersion("INLA"))))
if (!is.null(components)) output$linear_predictor_components <- lapply(components, rows)
if (!is.null(hyper_draws)) output$hyperparameter_draws <- list(names = as.list(colnames(hyper_draws)), values = rows(hyper_draws))
jsonlite::write_json(output, file.path(output_dir, "probability-draws.json"),
  auto_unbox = TRUE, null = "null", na = "null", digits = 16)
