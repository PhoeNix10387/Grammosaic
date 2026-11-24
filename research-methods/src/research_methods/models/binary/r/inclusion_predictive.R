# Full prior or saved joint posterior inclusion predictors; no fitting or imputation.
args <- commandArgs(trailingOnly=TRUE)
stopifnot(length(args)==3L,args[[1]] %in% c('prior','posterior'))
phase <- args[[1]]; input_dir <- args[[2]]; output_dir <- args[[3]]
suppressPackageStartupMessages({library(INLA);library(Matrix);library(fmesher);library(jsonlite)})
runner_file <- sub('^--file=','',grep('^--file=',commandArgs(),value=TRUE)[[1]])
source(file.path(dirname(normalizePath(runner_file)), "../../../dependence/components.R"))
source(file.path(dirname(normalizePath(runner_file)),'inclusion_model.R'))
source(file.path(dirname(normalizePath(runner_file)),'predictive_joint.R'))
request <- fromJSON(file.path(output_dir,'request.json'),simplifyVector=FALSE)
prepared <- inclusion_prepared(input_dir)
meta <- prepared$metadata
stopifnot(identical(request$kind,phase),
  identical(fromJSON(file.path(input_dir,'manifest.json'))$id,request$input_id),
  is.numeric(request$draws),request$draws>=1,request$draws<=2000,
  request$draws==floor(request$draws),request$seed>=1,request$seed<2^31)
draws <- as.integer(request$draws); seed <- as.integer(request$seed)
started <- proc.time()[['elapsed']]
set.seed(seed)
if (phase=='prior') {
  stopifnot(is.null(request$result_id),is.null(request$result_directory))
  sampled <- joint_prior_predictors(prepared,prepared$backend,meta$parameters,draws)
} else {
  result_dir <- request$result_directory
  stopifnot(identical(fromJSON(file.path(result_dir,'manifest.json'))$id,request$result_id),
    identical(fromJSON(file.path(result_dir,'result.json'))$input_id,request$input_id))
  fit <- readRDS(file.path(result_dir,'fit.rds'))
  stopifnot(isTRUE(fit$ok),fit$mode$mode.status==0)
  indices <- as.integer(inla.stack.index(prepared$stack,'estimation')$data)
  sampled <- joint_posterior_predictors(fit,indices,draws,seed,require_apredictor=TRUE)
}
eta <- sampled$eta
stopifnot(all(dim(eta)==c(draws,nrow(prepared$data))),all(is.finite(eta)))
row_lists <- function(x) lapply(seq_len(nrow(x)),function(i) as.list(unname(x[i,])))
write_json(list(version='language-inclusion-joint-draws-v1',
  input_id=request$input_id,result_id=request$result_id,phase=phase,draws=draws,seed=seed,
  language_keys=as.list(prepared$data$language_object_key),probabilities=row_lists(plogis(eta)),
  complete_joint=TRUE,component_coverage=c('fixed','phylogeny','spatial'),
  sampling=sampled$sampling,actual_priors=list(fixed=meta$priors,dependence=meta$parameters),
  numerical_resources=list(BM_columns=ncol(prepared$B),mesh_vertices=prepared$mesh_vertices,
    point_role='language_adopted_point',spde_constraint='frozen_mesh_integration'),
  seconds=proc.time()[['elapsed']]-started,
  runtime=list(R=R.version.string,INLA=as.character(packageVersion('INLA')))),
  file.path(output_dir,'probability-draws.json'),auto_unbox=TRUE,null='null',digits=16)
cat('Inclusion joint',phase,'predictors saved; no refitting.\n')
