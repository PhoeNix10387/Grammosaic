# Joint full-model draws reused by relationship and inclusion checks; never fits.
joint_prior_predictors <- function(prepared, backend, parameters, draws) {
  n <- nrow(prepared$data)
  has_bm <- !is.null(parameters$phylogeny)
  has_spatial <- !is.null(parameters$spatial)
  eta <- matrix(NA_real_, draws, n)
  pc <- NULL
  if(has_spatial) {
  spde <- prepared$spde
  hyper <- spde$f$hyper.default
  # Installed pcmatern API uses theta=(log nominal range, log nominal sigma).
  # Read its actual joint PC prior parameters, not an approximate row covariance.
  pc <- as.numeric(unlist(hyper$theta1$param))
  if (!identical(spde$model, "pcmatern") || spde$n.theta != 2L ||
      !identical(hyper$theta1$prior, "pcmatern") || length(pc) != 3L ||
      any(!is.finite(pc)) || pc[[3]] <= 0) stop("Unsupported frozen SPDE prior")
  d <- pc[[3]]
  constraints <- spde$f$extraconstr
  if (isTRUE(spde$f$constr)) {
    extra_A <- matrix(1, 1, spde$n.spde)
    if (is.null(constraints)) constraints <- list(A = extra_A, e = 0) else {
      constraints <- list(A = rbind(constraints$A, extra_A), e = c(constraints$e, 0))
    }
  }
  if (is.null(constraints) || ncol(constraints$A) != spde$n.spde ||
      nrow(constraints$A) != length(constraints$e)) {
    stop("Frozen constrained SPDE integration constraint is unavailable")
  }
  }
  fixed_eta <- phylo_eta <- spatial_eta <- matrix(0, draws, n)
  hyper_names <- c(if(has_bm) "phylo_sigma",if(has_spatial) c("spatial_range_radians","spatial_sigma"))
  hyper_draws <- matrix(0,draws,length(hyper_names),dimnames=list(NULL,hyper_names))
  if(has_bm) {
    bm_rate <- -log(parameters$phylogeny$probability)/parameters$phylogeny$sigma
    if(!is.finite(bm_rate) || bm_rate <= 0 ||
      max(abs(Matrix::rowSums(prepared$B*prepared$B)-1))>1e-10) stop("Invalid frozen normalized BM prior")
  }
  for (i in seq_len(draws)) {
    coefficients <- numeric(ncol(prepared$design))
    for (p in backend$fixed) {
      coefficients[[as.integer(p$column_index) + 1L]] <-
        stats::rnorm(1L, p$prior$center, p$prior$sd)
    }
    for (b in backend$category_blocks) {
      if (!isTRUE(b$constraint) || !identical(b$scale_model, FALSE) ||
          !is.finite(b$precision) || b$precision <= 0) stop("Unsupported categorical prior")
      u <- stats::rnorm(length(b$mapping), sd = 1 / sqrt(b$precision))
      coefficients[as.integer(unlist(b$column_indices)) + 1L] <- u - mean(u)
    }
    if(has_bm) {
      sigma_g <- stats::rexp(1L,bm_rate)
      phylo_eta[i,] <- as.numeric(prepared$B %*% stats::rnorm(ncol(prepared$B),sd=sigma_g))
      hyper_draws[i,"phylo_sigma"] <- sigma_g
    }
    if(has_spatial) {
    range <- if (isTRUE(hyper$theta1$fixed)) exp(hyper$theta1$initial) else {
      if (pc[[1]] <= 0) stop("Invalid SPDE range PC rate")
      (pc[[1]] / stats::rexp(1L))^(2 / d)
    }
    sigma_f <- if (isTRUE(hyper$theta2$fixed)) exp(hyper$theta2$initial) else {
      if (pc[[2]] <= 0) stop("Invalid SPDE sigma PC rate")
      stats::rexp(1L, pc[[2]])
    }
    if (any(!is.finite(c(range, sigma_f))) || range <= 0 || sigma_f <= 0) {
      stop("Non-finite SPDE hyperprior draw")
    }
    Q <- INLA::inla.spde2.precision(spde, theta = log(c(range, sigma_f)))
    field <- INLA::inla.qsample(1L, Q = Q, constr = constraints,
      seed = sample.int(.Machine$integer.max, 1L), num.threads = "1:1",
      logdens = FALSE, compute.mean = FALSE)
    spatial_eta[i, ] <- as.numeric(prepared$A_spatial %*% field[, 1L])
    hyper_draws[i,c("spatial_range_radians","spatial_sigma")] <- c(range,sigma_f)
    }
    fixed_eta[i, ] <- as.numeric(prepared$design %*% coefficients)
    eta[i, ] <- fixed_eta[i, ] + phylo_eta[i, ] + spatial_eta[i, ]
  }
  components <- c(list(fixed=fixed_eta),if(has_bm) list(phylogeny=phylo_eta),if(has_spatial) list(spatial=spatial_eta))
  if(!is.null(prepared$metadata$specification$family_heterogeneity)) {
    family <- family_prior(prepared,draws)
    eta <- eta + family$eta
    components$family <- family$eta
    hyper_draws <- cbind(hyper_draws,family$hyper)
  }
  sampling <- list(method = "joint_gaussian_and_pc_prior_draws", spde_theta =
    if(has_spatial) c("log_nominal_range_radians", "log_nominal_sigma") else NULL, spde_pc_parameters = pc,
    spde_constraint = if(has_spatial) "frozen_mesh_integration" else NULL,
    phylogeny = if(has_bm) "frozen_normalized_BM_basis" else NULL)
  list(eta=eta, components=components, hyper_draws=hyper_draws, sampling=sampling)
}

joint_posterior_predictors <- function(fit, indices, draws, seed, require_apredictor=FALSE,
                                      category_blocks=list(), continuous_parameters=list(), family=NULL) {
  configs <- fit$misc$configs
  if (is.null(configs) || is.null(configs$contents)) {
    stop("joint_posterior_configurations_unavailable: saved fit requires config=TRUE; no automatic refit")
  }
  contents <- configs$contents
  if (require_apredictor && !"APredictor" %in% contents$tag) {
    stop("Saved likelihood APredictor is unavailable; cannot substitute latent Predictor")
  }
  tag <- if ("APredictor" %in% contents$tag) "APredictor" else "Predictor"
  block <- which(contents$tag == tag)
  if (length(block) != 1L || !length(indices) || any(indices < 1L) ||
      any(indices > contents$length[[block]])) stop("Joint likelihood predictor mapping unavailable")
  selection <- setNames(list(indices),tag)
  for (b in category_blocks) {
    block_index <- which(contents$tag == b$name)
    if(length(block_index)!=1L || contents$length[[block_index]]!=length(b$mapping)) {
      stop("Saved joint category coefficient mapping unavailable; no automatic refit")
    }
    selection[[b$name]] <- seq_along(b$mapping)
  }
  for (p in continuous_parameters) {
    block_index <- which(contents$tag == p$column)
    if(length(block_index)!=1L || contents$length[[block_index]]!=1L) {
      stop("Saved joint continuous coefficient mapping unavailable; no automatic refit")
    }
    selection[[p$column]] <- 1L
  }
  if(!is.null(family)) {
    if(!is.null(family$Z)) selection$family_intercept <- seq_len(ncol(family$Z))
    if(!is.null(family$D)) selection$family_coefficient <- seq_len(ncol(family$D))
  }
  samples <- INLA::inla.posterior.sample(draws, fit, selection=selection,
    seed=seed, num.threads="1:1", parallel.configs=FALSE,
    use.improved.mean=TRUE, skew.corr=FALSE, add.names=TRUE)
  hyper_draws <- do.call(rbind,lapply(samples,function(s) as.numeric(s$hyperpar)))
  colnames(hyper_draws) <- names(samples[[1L]]$hyperpar)
  eta <- matrix(NA_real_,draws,length(indices))
  coefficients <- setNames(list(), character())
  for(b in category_blocks) for(m in b$mapping) coefficients[[m$parameter]] <- numeric(draws)
  continuous_coefficients <- setNames(lapply(continuous_parameters,function(p) numeric(draws)),
    vapply(continuous_parameters,function(p) p$parameter,character(1)))
  family_draws <- if(is.null(family)) NULL else c(if(!is.null(family$Z)) list(intercept=matrix(0,draws,ncol(family$Z))),
    if(!is.null(family$D)) list(coefficient=matrix(0,draws,ncol(family$D))))
  for (i in seq_len(draws)) {
    values <- samples[[i]]$latent
    names <- rownames(values)
    predictor_names <- names[startsWith(names,paste0(tag,":"))]
    positions <- match(indices,as.integer(sub(paste0("^",tag,":"),"",predictor_names)))
    rows <- match(predictor_names[positions],names)
    if (anyNA(rows) || length(rows)!=length(indices)) stop("Sampled joint predictor rows are incomplete")
    eta[i,] <- as.numeric(values[rows,1L])
    if(!is.null(family)) for(kind in names(family_draws)) {
      rows <- match(paste0("family_",kind,":",seq_len(ncol(family_draws[[kind]]))),names)
      if(anyNA(rows)) stop("Joint family coefficient draws incomplete")
      family_draws[[kind]][i,] <- as.numeric(values[rows,1L])
    }
    for(p in continuous_parameters) {
      row <- match(paste0(p$column,":1"), names)
      if(is.na(row)) stop("Joint continuous coefficient draw is incomplete")
      continuous_coefficients[[p$parameter]][[i]] <- as.numeric(values[row,1L])
    }
    for(b in category_blocks) for(m in b$mapping) {
      row <- match(paste0(b$name,":",m$index), names)
      if(is.na(row)) stop("Joint category coefficient draw is incomplete")
      coefficients[[m$parameter]][[i]] <- as.numeric(values[row,1L])
    }
  }
  list(eta=eta,family_coefficients=family_draws,category_coefficients=coefficients,continuous_coefficients=continuous_coefficients,hyper_draws=hyper_draws,sampling=list(
    method="INLA_joint_configuration_posterior",predictor_block=tag,
    predictor_indices=indices,use_improved_mean=TRUE,skew_correction=FALSE,
    approximation="joint_conditional_Gaussian_with_INLA_hyperparameter_configuration_mixture",
    components=if(length(category_blocks) || length(continuous_parameters)) "combined_predictor_and_requested_coefficients" else "combined_predictor_only"))
}
