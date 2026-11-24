# v3 global baseline + constrained index-variable blocks + explicit continuous slopes.
# No accounts/source preparation. prepare builds and checks dependencies without fitting.
args <- commandArgs(trailingOnly = TRUE)
action <- args[[1]]
input_dir <- normalizePath(args[[2]])
output_dir <- normalizePath(args[[3]])
required <- c("INLA", "fmesher", "jsonlite", "Matrix")
stopifnot(all(vapply(required, requireNamespace, logical(1), quietly = TRUE)))
write_json <- function(x, path) jsonlite::write_json(x, path, auto_unbox = TRUE,
  null = "null", na = "null", digits = 16, pretty = TRUE)
sha256 <- function(path) substr(system2("sha256sum", shQuote(path), stdout = TRUE)[[1]], 1, 64)
metadata <- jsonlite::fromJSON(file.path(input_dir, "input.json"), simplifyVector = FALSE)
parameters <- metadata$specification$parameters
has_bm <- !is.null(parameters$phylogeny)
has_spatial <- !is.null(parameters$spatial)
stopifnot(identical(metadata$specification$observation_model,"language-mean-linear-predictor-v1"))
runner_file <- sub("^--file=","",grep("^--file=",commandArgs(),value=TRUE)[[1]])
source(file.path(dirname(normalizePath(runner_file)), "../../../dependence/components.R"))
source(file.path(dirname(normalizePath(runner_file)),"language_projection.R"))
source(file.path(dirname(normalizePath(runner_file)),"family_heterogeneity.R"))
source(file.path(dirname(normalizePath(runner_file)),"predictive_joint.R"))
backend <- metadata$backend
data <- read.csv(file.path(input_dir, "data.csv"), stringsAsFactors = FALSE)
stopifnot(identical(metadata$contract, "wide-additive-binary-relationship-v3"),
  identical(metadata$version, "wide-relationship-numeric-input-v3"),
  nrow(data) == metadata$counts$contributions, all(data$y %in% c(0,1)),
  all(is.finite(data$weight)), all(data$weight > 0), all(data$weight <= 1),
  max(abs(tapply(data$weight, data$language_object_key, sum) - 1)) < 1e-10)
runtime <- list(r = R.version.string, packages = lapply(setNames(required, required),
  function(p) as.character(utils::packageVersion(p))))

build_stack <- function(prepared) {
  family <- family_stack(prepared)
  prepared <- language_prepared(prepared)
  model_data <- prepared$data
  category_A <- lapply(backend$category_blocks, function(b)
    prepared$design[,as.integer(unlist(b$column_indices))+1,drop=FALSE])
  category_effects <- lapply(backend$category_blocks, function(b)
    setNames(list(seq_along(b$mapping)), b$name))
  fixed_names <- vapply(backend$fixed, function(p) p$column, character(1))
  INLA::inla.stack(data = list(y = model_data$y),
    A = c(category_A, family$A, if(has_bm) list(prepared$B), if(has_spatial) list(prepared$A_spatial), list(1)),
    effects = c(category_effects, family$effects, if(has_bm) list(data.frame(phylo = seq_len(ncol(prepared$B)))),
      if(has_spatial) list(INLA::inla.spde.make.index("spatial", n.spde = prepared$spde$n.spde)),
      list(model_data[,fixed_names,drop=FALSE])), tag = "estimation", compress = FALSE,
    remove.unused = FALSE)
}

verify_stack <- function(stack, prepared) {
  prepared <- language_prepared(prepared)
  indices <- INLA::inla.stack.index(stack,"estimation")$data
  values <- INLA::inla.stack.data(stack)
  A <- INLA::inla.stack.A(stack)[indices,,drop=FALSE]
  for (b in backend$category_blocks) {
    columns <- which(!is.na(values[[b$name]]))
    stopifnot(identical(as.integer(values[[b$name]][columns]), seq_along(b$mapping)),
      max(abs(as.matrix(A[,columns,drop=FALSE]) -
        as.matrix(prepared$design[,as.integer(unlist(b$column_indices))+1,drop=FALSE]))) < 1e-12)
    # Test the installed validator. Do not pass scale.model: iid rejects that argument.
    category_index <- seq_along(b$mapping)
    effect <- INLA::f(category_index, model = "iid", constr = TRUE, n = length(b$mapping),
      hyper = list(prec = list(initial = log(b$precision), fixed = TRUE)))
    stopifnot(isTRUE(effect$constr), identical(effect$scale.model,FALSE),
      isTRUE(effect$hyper$theta$fixed), abs(exp(effect$hyper$theta$initial) - b$precision) < 1e-12)
  }
  for (p in backend$fixed) {
    raw <- values[[p$column]]
    raw[is.na(raw)] <- 0
    stopifnot(max(abs(as.numeric(A %*% raw) -
      as.numeric(prepared$design[,as.integer(p$column_index)+1]))) < 1e-12)
  }
  invisible(TRUE)
}

build_lincombs <- function() {
  contrasts <- lapply(metadata$planned_contrasts, function(contrast) {
    parts <- list()
    for (b in backend$category_blocks) {
      weights <- vapply(b$mapping,function(m) {
        value <- contrast$parameter_weights[[m$parameter]]
        if (is.null(value)) 0 else value
      },numeric(1))
      if (any(weights != 0)) parts[[b$name]] <- weights
    }
    for (p in backend$fixed) {
      value <- contrast$parameter_weights[[p$parameter]]
      if (!is.null(value) && value != 0) parts[[p$column]] <- value
    }
    stopifnot(length(parts) > 0)
    do.call(INLA::inla.make.lincomb, parts)
  })
  combined <- do.call(c,contrasts)
  if(length(contrasts)) names(combined) <- paste0("contrast_",seq_along(contrasts))
  combined
}

build_formula <- function(spde) {
  fixed_names <- vapply(backend$fixed,function(p) p$column,character(1))
  category_formula <- vapply(seq_along(backend$category_blocks),function(i) {
    b <- backend$category_blocks[[i]]
    sprintf("f(%s, model='iid', constr=TRUE, n=%d, hyper=list(prec=list(initial=%.17g, fixed=TRUE)))",
      b$name,length(b$mapping),log(b$precision))
  },character(1))
  parts <- c(fixed_names,category_formula,family_formula(metadata),
    if(has_bm) "f(phylo, model='iid', constr=FALSE, hyper=list(prec=list(prior='pc.prec', param=c(parameters$phylogeny$sigma,parameters$phylogeny$probability))))",
    if(has_spatial) "f(spatial, model=spde)")
  stats::as.formula(paste("y ~ -1 +",paste(parts,collapse=" + ")),env=environment())
}

fixed_control <- function() {
  means <- list(default=0)
  precisions <- list(default=1)
  for (p in backend$fixed) {
    means[[p$column]] <- p$prior$center
    precisions[[p$column]] <- 1/p$prior$sd^2
  }
  list(mean=means,prec=precisions)
}

if (action == "prepare") {
  design <- Matrix::readMM(file.path(input_dir,"design.mtx"))
  precision <- Matrix::readMM(file.path(input_dir,"prior_kernel_precision.mtx"))
  constraints <- Matrix::readMM(file.path(input_dir,"constraints.mtx"))
  expected <- do.call(rbind,lapply(metadata$design$matrix,unlist))
  stopifnot(all(dim(design) == dim(expected)), max(abs(as.matrix(design)-expected)) < 1e-12,
    max(abs(as.matrix(precision)-diag(unlist(metadata$design$prior_precision_diagonal),nrow=length(metadata$design$prior_precision_diagonal)))) < 1e-12,
    nrow(constraints) == length(backend$category_blocks))
  for (i in seq_along(backend$category_blocks)) {
    b <- backend$category_blocks[[i]]
    cols <- as.integer(unlist(b$column_indices))+1
    K <- length(cols)
    Z <- design[,cols,drop=FALSE]
    stopifnot(isTRUE(b$constraint), identical(b$scale_model,FALSE),
      if(is.null(metadata$specification$family_decomposition) || b$variable_id!=metadata$specification$family_decomposition$focal_variable_id)
        all(as.numeric(Z) %in% c(0,1)) && all(Matrix::rowSums(Z)==1) else max(abs(Matrix::rowSums(Z)))<1e-12,
      max(abs(as.numeric(precision[cols,cols])-as.numeric(Matrix::Diagonal(K,b$precision)))) < 1e-12,
      all(as.numeric(constraints[i,cols])==1), sum(constraints[i,])==K)
    term <- metadata$terms[[which(vapply(metadata$terms,function(t) t$variable_id,character(1))==b$variable_id)]]
    covariance <- if(grepl("^u_between:",b$mapping[[1]]$parameter))
      (diag(K)-matrix(1/K,K,K))/b$precision else do.call(rbind,lapply(term$centered_prior$covariance,unlist))
    stopifnot(max(abs(covariance-(diag(K)-matrix(1/K,K,K))/b$precision)) < 1e-12,
      max(abs(rowSums(covariance))) < 1e-12)
  }
  for (p in backend$fixed) {
    col <- as.integer(p$column_index)+1
    stopifnot(abs(precision[col,col]-1/p$prior$sd^2) < 1e-12,
      all(as.numeric(design[,col])==data[[p$column]]))
  }
  B <- mesh <- spde <- A_spatial <- NULL
  if(has_bm) {
  B <- Matrix::readMM(file.path(input_dir,"phylogeny_basis.mtx"))
  stopifnot(nrow(B)==nrow(data),max(abs(Matrix::rowSums(B*B)-1)) < 1e-10)
  }
  if(has_spatial) {
    geo <- do.call(spherical_spde, c(list(row_keys=seq_len(nrow(data)),
      latitude=data$latitude, longitude=data$longitude, point_role="society_adopted_point"),
      parameters$spatial[c("mesh_globe","range_km","range_probability","sigma","sigma_probability")]))
    mesh <- geo$mesh
    spde <- geo$spde
    A_spatial <- geo$A
  }
  prepared <- list(B=B,mesh=mesh,spde=spde,A_spatial=A_spatial,design=design,
    data=data,metadata=metadata,runtime=runtime)
  stack <- build_stack(prepared)
  verify_stack(stack,prepared)
  lincombs <- build_lincombs()
  formula <- build_formula(spde)
  stopifnot(attr(stats::terms(formula),"intercept")==0,
    length(lincombs)==length(metadata$planned_contrasts),
    fixed_control()$prec$Intercept==1/metadata$specification$intercept_prior$sd^2)
  saveRDS(prepared,file.path(input_dir,"prepared.rds"))
  if(has_spatial) {
  write_json(list(vertices=unname(mesh$loc),triangles=unname(mesh$graph$tv),
    globe=parameters$spatial$mesh_globe,point_role=geo$point_role),file.path(input_dir,"mesh.json"))
  Matrix::writeMM(A_spatial,file.path(input_dir,"spatial_projection.mtx"))
  }
  write_json(list(contributions=nrow(data),phylogeny_columns=if(has_bm) ncol(B) else 0L,mesh_vertices=if(has_spatial) mesh$n else 0L,
    runtime=runtime),file.path(input_dir,"prepared-summary.json"))
  write_json(list(verified=TRUE,free_global_intercept=TRUE,backend=backend,
    constraints=metadata$design$constraints,design_sha256=sha256(file.path(input_dir,"design.mtx")),
    precision_sha256=sha256(file.path(input_dir,"prior_kernel_precision.mtx")),
    constraints_sha256=sha256(file.path(input_dir,"constraints.mtx")),
    checks=list("actual_stack_columns","iid_argument_validator","fixed_precision",
      "equal_category_sum_constraints","joint_lincomb_api","explicit_fixed_priors"),
    fitted=FALSE),file.path(input_dir,"design-audit.json"))
  cat("v3 numerical input checked:",nrow(data),"contributions; no fit performed\n")
  quit(status=0)
}

stopifnot(action %in% c("fit","summarize"))
authorization <- jsonlite::fromJSON(file.path(output_dir,"authorization.json"))
stopifnot(isTRUE(authorization$authorized),
  identical(authorization$prepared_rds_sha256,sha256(file.path(input_dir,"prepared.rds"))),
  identical(authorization$input_json_sha256,sha256(file.path(input_dir,"input.json"))),
  identical(authorization$runner_sha256,sha256(authorization$runner_path)))
prepared <- readRDS(file.path(input_dir,"prepared.rds"))
stopifnot(identical(data,prepared$data),identical(metadata,prepared$metadata))
# Record preparation and execution runtimes independently. Their version strings
# are provenance; actual frozen objects, stack and priors are checked below.
stack <- build_stack(prepared)
verify_stack(stack,prepared)
lincombs <- build_lincombs()
formula <- build_formula(prepared$spde)
indices <- INLA::inla.stack.index(stack,"estimation")$data
stack_data <- INLA::inla.stack.data(stack)
weights <- rep(1,length(stack_data$y))

Ntrials <- rep(1L,length(stack_data$y))
if (action=="fit") {
  if (file.exists(file.path(output_dir,"fit.rds"))) stop("Saved fit exists; no automatic refit")
  warnings <- character()
  start <- proc.time()
  fit <- withCallingHandlers(INLA::inla(formula,family="binomial",Ntrials=Ntrials,weights=weights,
    data=stack_data,lincomb=lincombs,control.family=list(link="logit"),control.fixed=fixed_control(),
    control.inla=list(strategy=metadata$numerics$strategy,int.strategy=metadata$numerics$integration),
    control.compute=list(config=TRUE,waic=FALSE,dic=FALSE),
    control.predictor=list(A=INLA::inla.stack.A(stack),compute=TRUE,link=1),
    num.threads=metadata$numerics$threads,verbose=FALSE,
    working.directory=file.path(output_dir,"inla-work"),keep=TRUE),
    warning=function(w) {warnings <<- c(warnings,conditionMessage(w));invokeRestart("muffleWarning")})
  saveRDS(fit,file.path(output_dir,"fit.rds"))
  write_json(list(stage="fit_saved",fit_seconds=unname((proc.time()-start)[["elapsed"]]),
    warnings=as.list(unique(warnings)),runtime=runtime),file.path(output_dir,"progress.json"))
} else fit <- readRDS(file.path(output_dir,"fit.rds"))
stopifnot(isTRUE(fit$ok),isTRUE(fit$mode$mode.status==0))

ini_files <- list.files(file.path(output_dir,"inla-work"),pattern="[.]ini$",recursive=TRUE,full.names=TRUE)
model_ini <- NULL
weight_path <- NULL
for (ini in ini_files) {
  lines <- readLines(ini,warn=FALSE)
  weight_line <- grep("^[[:space:]]*(weights|weights[.]file)[[:space:]]*=",lines,ignore.case=TRUE,value=TRUE)
  if (length(weight_line)==1) {
    path <- trimws(sub("^[^=]*=","",weight_line))
    path <- gsub("$inladatadir",file.path(dirname(ini),"data.files"),path,fixed=TRUE)
    if (!file.exists(path)) path <- file.path(dirname(ini),path)
    if (file.exists(path)) {weight_path <- path;model_ini <- ini;break}
  }
}
if (is.null(weight_path)) stop("Actual INLA backend weights file not located")
backend_weights <- as.numeric(getFromNamespace("inla.read.fmesher.file","INLA")(weight_path))
stopifnot(length(backend_weights)==length(weights),max(abs(backend_weights-weights)) < 1e-12)
write_json(list(verified=TRUE,backend_sha256=sha256(weight_path),response_weights=as.list(unname(backend_weights[indices])),
  contributions=nrow(data),language_weight_sum=sum(data$weight)),file.path(output_dir,"weights-audit.json"))

# Read actual backend sections as well as checking the construction arguments.
ini_lines <- readLines(model_ini,warn=FALSE)
section <- function(name) {
  marker <- paste0("!",name,"!")
  at <- which(trimws(ini_lines)==marker)
  stopifnot(length(at)==1)
  end <- which(seq_along(ini_lines)>at & grepl("^!",ini_lines))
  ini_lines[seq.int(at+1,if(length(end)) min(end)-1 else length(ini_lines))]
}
number <- function(lines,key) {
  found <- grep(paste0("^[[:space:]]*",key,"[[:space:]]*="),lines,value=TRUE)
  stopifnot(length(found)==1)
  as.numeric(trimws(sub("^[^=]*=","",found)))
}
for (p in backend$fixed) {
  block <- section(p$column)
  stopifnot(abs(number(block,"mean")-p$prior$center) < 1e-6,
    abs(number(block,"precision")-1/p$prior$sd^2) < 1e-6)
}
for (b in backend$category_blocks) {
  block <- section(b$name)
  stopifnot(number(block,"constraint")==1,number(block,"fixed")==1,
    number(block,"n")==length(b$mapping),abs(number(block,"initial")-log(b$precision)) < 1e-6)
}
write_json(list(verified=TRUE,backend=backend,model_ini_sha256=sha256(model_ini),
  checks=list("actual_fixed_means_precisions","actual_category_fixed_precisions",
    "actual_category_constraints","actual_response_weights")),file.path(output_dir,"model-audit.json"))

summary_marginal <- function(m,transform=identity) {
  stopifnot(!is.null(m),all(is.finite(m)),nrow(m)>1L)
  # Integrate on the original domain: density transformation differentiates the
  # mapping and can step outside positive precision support near zero.
  transformed <- transform(m[,1L])
  stopifnot(all(is.finite(transformed)),
    all(diff(transformed)>=0) || all(diff(transformed)<=0))
  decreasing <- transformed[[length(transformed)]] < transformed[[1L]]
  mean <- INLA::inla.emarginal(transform,m)
  second <- INLA::inla.emarginal(function(v) transform(v)^2,m)
  probabilities <- if(decreasing) c(.975,.5,.025) else c(.025,.5,.975)
  quantiles <- transform(INLA::inla.qmarginal(probabilities,m))
  stopifnot(all(is.finite(c(mean,second,quantiles))))
  list(mean=mean,sd=sqrt(max(0,second-mean^2)),
    q025=quantiles[[1L]],median=quantiles[[2L]],q975=quantiles[[3L]])
}
contrasts <- lapply(seq_along(metadata$planned_contrasts),function(i) {
  m <- fit$marginals.lincomb.derived[[i]]
  log_odds <- summary_marginal(m)
  odds <- summary_marginal(m,exp)
  odds$q025 <- exp(log_odds$q025);odds$median <- exp(log_odds$median);odds$q975 <- exp(log_odds$q975)
  list(definition=metadata$planned_contrasts[[i]],log_odds=log_odds,odds_ratio=odds)
})
parameter_summaries <- list()
for (p in backend$fixed) parameter_summaries[[p$parameter]] <- summary_marginal(fit$marginals.fixed[[p$column]])
for (b in backend$category_blocks) {
  stopifnot(identical(as.integer(fit$summary.random[[b$name]]$ID),seq_along(b$mapping)))
  for (i in seq_along(b$mapping)) parameter_summaries[[b$mapping[[i]]$parameter]] <-
    summary_marginal(fit$marginals.random[[b$name]][[i]])
}
# INLA pcmatern stores log nominal range (radians) and log nominal SD.
# Use these unconstrained internal marginals instead of interpolating at zero.
phylogeny_sigma <- if(has_bm) summary_marginal(fit$internal.marginals.hyperpar[["Log precision for phylo"]],function(theta) exp(-theta/2))
spatial_sigma <- if(has_spatial) summary_marginal(fit$internal.marginals.hyperpar[["log(Stdev) for spatial"]],exp)
spatial_range_km <- if(has_spatial) summary_marginal(fit$internal.marginals.hyperpar[["log(Range) for spatial"]],function(theta) exp(theta)*6371.0088)
progress <- jsonlite::fromJSON(file.path(output_dir,"progress.json"),simplifyVector=FALSE)
posterior_seed <- 20261021L
family <- family_design(prepared)

posterior_data <- language_prepared(prepared)$data
rows <- function(x) lapply(seq_len(nrow(x)),function(i) as.list(unname(x[i,])))
posterior_path <- file.path(output_dir,"joint-posterior.json")
if(file.exists(posterior_path)) {
  saved <- jsonlite::fromJSON(posterior_path,simplifyVector=FALSE)
  stopifnot(identical(saved$input_id,authorization$input_id),
    identical(unlist(saved$language_keys),posterior_data$language_object_key),
    identical(as.numeric(unlist(saved$observed_y)),as.numeric(posterior_data$y)),
    saved$draws==2000L,saved$sampling_seed==posterior_seed)
  matrix_rows <- function(x) do.call(rbind,lapply(x,unlist))
  posterior <- list(eta=matrix_rows(saved$linear_predictors),
    family_coefficients=lapply(saved$family_coefficients,matrix_rows),
    category_coefficients=lapply(saved$focal_global_coefficients$category,unlist),
    continuous_coefficients=lapply(saved$focal_global_coefficients$continuous,unlist))
  stopifnot(identical(dim(posterior$eta),c(2000L,nrow(posterior_data))),all(is.finite(posterior$eta)))
} else {
posterior <- joint_posterior_predictors(fit,indices,2000L,posterior_seed,require_apredictor=TRUE,
  category_blocks=backend$category_blocks,continuous_parameters=Filter(function(p) p$parameter!="alpha",backend$fixed),family=family)
write_json(list(version="relationship-joint-posterior-v1",input_id=authorization$input_id,
  observation_model="language-mean-linear-predictor-v1",
  language_keys=as.list(posterior_data$language_object_key),observed_y=as.list(posterior_data$y),
  draws=2000L,sampling_seed=posterior_seed,linear_predictors=rows(posterior$eta),
  component_coverage=as.list(c("fixed",if(has_bm) "phylogeny",if(has_spatial) "spatial",if(!is.null(family)) "family")),
  family_coefficients=if(is.null(family)) NULL else lapply(posterior$family_coefficients,rows),
  focal_global_coefficients=list(category=posterior$category_coefficients,continuous=posterior$continuous_coefficients),
  hyperparameter_draws=list(names=as.list(colnames(posterior$hyper_draws)),values=rows(posterior$hyper_draws)),
  sampling=posterior$sampling,runtime=runtime),posterior_path)
}
family_result <- family_summary(family,posterior,prepared,fit,summary_marginal)
# Both diagnostics consume the persisted material; LOO never uses replicated outcomes.
write_json(list(version="wide-relationship-result-v3",contract=metadata$contract,input_id=authorization$input_id,
  specification=metadata$specification,counts=metadata$counts,bindings=metadata$bindings,
  parameters=parameter_summaries,contrasts=contrasts,family_heterogeneity=family_result,
  joint_posterior=list(file="joint-posterior.json",sha256=sha256(posterior_path)),
  phylogeny_sigma=phylogeny_sigma,
  spatial=if(has_spatial) list(sigma=spatial_sigma,range_km=spatial_range_km) else NULL,
  diagnostics=list(ok=TRUE,mode_status=0L,backend_weights_verified=TRUE,fit_seconds=progress$fit_seconds,
    warnings=progress$warnings,posterior_predictive="not_performed",prior_sensitivity="not_performed"),
  runtime=c(runtime,list(threads=metadata$numerics$threads)),
  interpretation=paste("Conditional additive associations among common complete paired records.",
    "One Bernoulli per language; average linear predictors with original 1/n weights. Bayesian posterior;",
    "interval calibration not established. No imputation, access correction, balancing,",
    "temporal adjustment or causal claim.")),file.path(output_dir,"result.json"))
cat("v3 result saved; joint contrasts",length(contrasts),"\n")
