# Source dependence/components.R first. Read the frozen keys in their saved order.
read_regression_input <- function(path) {
  bytes <- readBin(path, "raw", n=file.size(path))
  d <- jsonlite::parse_json(rawToChar(bytes), simplifyVector=FALSE)
  input_sha256 <- unname(tools::sha256sum(bytes=bytes))
  rm(bytes)
  stopifnot(identical(d$version, "bayesian-regression-input-v1"))
  # Reject missing cells before flattening. unlist drops NULL and rbind recycles short rows.
  matrix_rows <- function(x, width) {
    if (!length(x) || any(lengths(x)!=width)) stop("Invalid frozen matrix row width")
    do.call(rbind, lapply(x, function(row) vapply(row, function(value) {
      if (!is.numeric(value) || length(value)!=1L || !is.finite(value))
        stop("Expected a finite numeric cell in the frozen matrix")
      value
    }, numeric(1))))
  }
  langs <- unlist(d$design$language_keys)
  keys <- vapply(d$contribution_keys, "[[", "", 1L)
  p <- observation_projection(keys, unlist(d$weights))
  W <- p$W[match(langs, p$keys), , drop=FALSE]
  X <- if (length(d$design$columns)) matrix_rows(d$design$language_matrix, length(d$design$columns)) else matrix(numeric(), length(langs), 0L)
  colnames(X) <- unlist(d$design$columns)
  rownames(X) <- langs
  covariance <- if (ncol(X)) matrix_rows(d$design$prior_covariance, ncol(X)) else matrix(numeric(),0L,0L)
  means <- as.numeric(unlist(d$design$prior_mean))
  B <- geo <- NULL
  if (!is.null(d$bm)) {
    entries <- matrix_rows(d$bm$entries, 3L)
    B <- Matrix::sparseMatrix(i=entries[,1]+1L, j=entries[,2]+1L, x=entries[,3],
      dims=unlist(d$bm$shape), dimnames=list(langs, unlist(d$bm$latent_ids)))
  }
  if (!is.null(d$spatial)) {
    if (length(d$spatial$points)!=length(keys)) stop("Expected one point per contribution")
    points <- matrix_rows(d$spatial$points, 2L)
    geo <- do.call(spherical_spde, c(list(row_keys=seq_along(keys),
      latitude=points[,1], longitude=points[,2]), d$spatial$settings))
    geo$language_A <- W %*% geo$A
    rownames(geo$language_A) <- langs
  }
  family_basis <- NULL
  if (!is.null(d$family_effects)) {
    settings <- d$family_effects
    term <- NULL
    if (!is.null(settings$slope_variable)) {
      term <- d$model_terms[[match(settings$slope_variable,
        vapply(d$model_terms, "[[", "", "variable_id"))]]
    }
    roots <- unlist(d$family_roots)
    family_basis <- family_predictor_basis(roots,X,colnames(X),term,!is.null(settings$intercept))
    family_basis$roots <- roots
    family_basis$settings <- settings
  }
  list(y=setNames(unlist(d$y), langs), X=X, W=W, B=B, spatial=geo, outcome=d$outcome,
       bm_hyper=d$bm_hyper, likelihood_hyper=d$likelihood_hyper,
       covariance=covariance, means=means, contribution_keys=d$contribution_keys,
       family_basis=family_basis, aggregation=d$aggregation, design=d$design,
       weight_rule=d$weight_rule, model_terms=d$model_terms, input_sha256=input_sha256)
}

gaussian_coefficient_basis <- function(covariance) {
  sd <- sqrt(diag(covariance))
  e <- eigen(covariance / outer(sd,sd),symmetric=TRUE)
  keep <- e$values > max(e$values)*length(e$values)*.Machine$double.eps
  sd * sweep(e$vectors[,keep,drop=FALSE],2,sqrt(e$values[keep]),"*")
}

# Create one replacement profile on the same language axis. A decomposed
# continuous value is a deviation in original units on ONE layer, never a
# replacement of both family composition and within-family exposure.
regression_profile <- function(input, variable, value, layer=NULL) {
  i <- match(variable, vapply(input$model_terms, "[[", "", "variable_id"))
  if(length(i)!=1L || is.na(i)) stop("Select a declared model term")
  term <- input$model_terms[[i]]
  X <- input$X
  split <- input$design$family_decomposition
  if(identical(split$focal_variable_id, variable)) {
    if(is.null(layer) || !layer %in% c("within","between"))
      stop("Choose within- or between-family deviation explicitly")
    if(term$kind!="continuous")
      stop("Supply an explicit category-composition design for a decomposed category")
    if(split[[paste0(layer,"_rank")]]<1L)
      stop(split[[paste0(layer,"_information_reason")]])
    column <- unlist(split[[paste0(layer,"_parameters")]])
    center <- 0
  } else {
    if(!is.null(layer)) stop("No family decomposition was fitted for this variable")
    if(term$kind!="continuous") {
      levels <- term$index_variable_mapping
      if(!is.character(value) || length(value)!=1L ||
         !value %in% vapply(levels, "[[", "", "code_id"))
        stop("Select an observed category code")
      for(l in levels) X[,l$parameter] <- as.numeric(l$code_id==value)
      return(X)
    }
    center <- term$resolved_scale$reference
    column <- term$parameter
  }
  if(!is.numeric(value) || length(value)!=1L || !is.finite(value))
    stop("Supply a single finite measurement in the original unit")
  X[,column] <- (value-center) / term$resolved_scale$amount
  X
}

# Preserve numerical signals as reported, including an absent status.
regression_numerics <- function(fit, warnings=character()) {
  mode <- fit[["mode"]][["mode.status"]]
  misc <- fit[["misc"]][["mode.status"]]
  status <- if (length(mode)) mode else misc
  conflict <- length(mode) && length(misc) && !isTRUE(all.equal(mode,misc))
  if (conflict) status <- NA_integer_
  notes <- unique(c(fit[["misc"]][["warnings"]],fit[["warnings"]],warnings))
  ok <- fit[["ok"]]
  result <- list(mode_status=if(length(status)==1L) status else NA_integer_,
                 solver_ok=if(length(ok)==1L) ok else NA,
                 warnings=as.character(notes))
  if (conflict) result$mode_reports <- list(mode=mode,misc=misc)
  result
}

# These are signals about the solver only, not checks of model adequacy or predictive support.
regression_solver_status <- function(numerics, origin="posterior") {
  if (identical(origin,"prior")) return("not_applicable")
  if (isFALSE(numerics$solver_ok)) return("failed")
  mode <- numerics$mode_status
  if (!isTRUE(numerics$solver_ok) || length(mode)!=1L ||
      !is.numeric(mode) || !is.finite(mode)) return("unknown")
  if (mode!=0 || length(numerics$warnings)) return("warning")
  "ok"
}

# Normalize direct R inputs and legacy freezes as well as new JSON snapshots.
.gaussian_precision <- function(h) {
  if(!length(h)) return(NULL)
  if(length(h)!=1L || !names(h)[1] %in% c("prec","theta1","log precision"))
    stop("Specify Gaussian log precision once")
  h[[1]]
}

.fixed_coordinate <- function(param) {
  if(!isTRUE(param$fixed)) return(NULL)
  x <- param$initial
  if(!is.numeric(x) || length(x)!=1L || !is.finite(x))
    stop("Declare a finite fixed initial value on the internal scale")
  x
}

.pom_thresholds <- function(theta) {
  cuts <- theta
  for(k in seq_len(ncol(theta))[-1L]) cuts[,k] <- cuts[,k-1L]+exp(theta[,k])
  if(any(!is.finite(cuts)) || any(apply(cuts,1,is.unsorted,strictly=TRUE)))
    stop("Unrepresentable ordered thresholds")
  cuts
}

.fixed_pom <- function(outcome, h) {
  ids <- paste0("theta",seq_len(length(outcome$levels)-1L))
  if(length(h) && (is.null(names(h)) || anyDuplicated(names(h)) || !all(names(h)%in%ids)))
    stop("Ordinal coordinates must match the declared cutpoints")
  coord <- lapply(h[ids],.fixed_coordinate)
  free <- vapply(coord,is.null,logical(1))
  if(all(free)) return(NULL)
  if(any(free)) stop("INLA POM requires all cutpoints fixed or all free")
  drop(.pom_thresholds(matrix(unlist(coord),nrow=1L)))
}

# Fit the frozen fixed design (including singular centered-category priors), BM and SPDE.
# Caller-controlled family priors: Gaussian residual precision or ordinal cutpoints.
fit_regression_input <- function(input, num.threads="1:1") {
  z <- input
  unpack_hyper <- function(h) lapply(h, function(param) lapply(param, unlist))
  bm_hyper <- if (!is.null(z$bm_hyper)) unpack_hyper(z$bm_hyper) else NULL
  if (z$outcome$family=="gaussian" && length(z$likelihood_hyper)) {
    prec <- .gaussian_precision(z$likelihood_hyper)
    .fixed_coordinate(prec)
    z$likelihood_hyper <- list(prec=prec)
  }
  control.family <- if (!is.null(z$likelihood_hyper)) list(hyper=unpack_hyper(z$likelihood_hyper)) else list()
  family <- switch(z$outcome$family, bernoulli="binomial", gaussian="gaussian", ordinal="pom")
  if (family == "pom") {
    .fixed_pom(z$outcome,z$likelihood_hyper)
    if (!setequal(z$y, seq_along(z$outcome$levels)))
      stop("INLA POM needs observations in every declared outcome level")
    control.family$control.pom$cdf <- "logit"
  } else {
    control.family$link <- z$outcome$link
  }
  effects <- list(data.frame(base_offset=as.numeric(z$X %*% z$means)))
  A <- list(1)
  rhs <- "offset(base_offset)"
  if (ncol(z$X)) {
    # Whiten the constrained prior so one independent N(0,1) coefficient per
    # positive covariance direction reproduces the declared joint prior.
    transform <- gaussian_coefficient_basis(z$covariance)
    A <- c(A, list(z$X %*% transform))
    effects <- c(effects, list(list(coef_id=seq_len(ncol(transform)))))
    rhs <- c(rhs, "f(coef_id, model='iid', hyper=list(prec=list(initial=0, fixed=TRUE)))")
  }
  varying <- z$family_basis
  precision <- function(setting) {
    if (is.null(setting$tail)) return(list(prec=list(
      initial=-2*log(setting$sigma), fixed=TRUE)))
    list(prec=list(prior="pc.prec", param=c(setting$sigma,setting$tail)))
  }
  if (!is.null(varying$Z)) {
    A <- c(A, list(varying$Z))
    effects <- c(effects, list(list(family_intercept=seq_len(ncol(varying$Z)))))
    intercept_prior <- precision(varying$settings$intercept)
    rhs <- c(rhs, "f(family_intercept, model='iid', hyper=intercept_prior)")
  }
  if (!is.null(varying$D)) {
    A <- c(A, list(varying$D))
    effects <- c(effects, list(list(family_slope=seq_len(ncol(varying$D)))))
    slope_prior <- precision(varying$settings$slope)
    rhs <- c(rhs, "f(family_slope, model='iid', hyper=slope_prior)")
  }
  if (!is.null(z$B)) {
    A <- c(A, list(z$B))
    effects <- c(effects, list(list(branch=seq_len(ncol(z$B)))))
    rhs <- c(rhs, "f(branch, model='iid', hyper=bm_hyper)")
  }
  if (!is.null(z$spatial)) {
    A <- c(A, list(z$spatial$language_A))
    effects <- c(effects, list(list(space=seq_len(ncol(z$spatial$language_A)))))
    spde <- z$spatial$spde
    rhs <- c(rhs, "f(space, model=spde)")
  }
  if (length(A) == 1L && !ncol(z$X)) {
    # INLA requires a latent coordinate. Its zero loading leaves eta exactly zero
    # and the category thresholds fully determine this intercept-only likelihood.
    A <- c(A, list(Matrix::Matrix(0, nrow=length(z$y), ncol=1L, sparse=TRUE)))
    effects <- c(effects, list(list(unused=1L)))
    rhs <- c(rhs, "f(unused, n=1, model='iid', hyper=list(prec=list(initial=0, fixed=TRUE)))")
  }
  stack <- INLA::inla.stack(data=list(y=unname(z$y)), A=A, effects=effects, compress=FALSE,
                             remove.unused=FALSE)
  formula <- as.formula(paste("y ~ -1 +", paste(rhs, collapse=" + ")))
  notes <- character()
  fit <- withCallingHandlers(
    INLA::inla(formula, data=INLA::inla.stack.data(stack), family=family,
      control.family=control.family, control.predictor=list(A=INLA::inla.stack.A(stack)),
      control.compute=list(config=TRUE), num.threads=num.threads),
    warning=function(w) notes <<- c(notes, conditionMessage(w)))
  # Keep the transform for interpreting joint posterior draws on the declared scale.
  components <- c(if(!is.null(z$B)) "phylogeny", if(!is.null(z$spatial)) "space",
                  if(!is.null(varying$Z)) "family_intercept", if(!is.null(varying$D)) "family_slope")
  list(fit=fit, numerics=regression_numerics(fit,notes), input_sha256=z$input_sha256,
       outcome=z$outcome, observed_design=z$X, coefficient_names=colnames(z$X), prior_mean=z$means,
       random_components=components, family_basis=varying, likelihood_hyper=z$likelihood_hyper,
       observation=z$y, aggregation=z$aggregation,
       coefficient_transform=if (ncol(z$X)) transform else NULL, language_keys=names(z$y))
}

# Extract once. All returned matrices have one row per joint draw in the same order.
# Keep the transformation and original model coordinates out of each profile computation.
regression_joint_draws <- function(model, n=1000L, seed=1L) {
  if (isFALSE(model$numerics$solver_ok))
    stop("Solver failed. Inspect model$numerics or use regression_responses for diagnostics.")
  X <- model$observed_design
  slope <- model$family_basis$D
  selection <- list(APredictor=seq_len(nrow(X)))
  if (ncol(X)) selection$coef_id <- seq_len(ncol(model$coefficient_transform))
  if (!is.null(slope)) selection$family_slope <- seq_len(ncol(slope))
  notes <- character()
  samples <- withCallingHandlers(
    INLA::inla.posterior.sample(n,model$fit,intern=TRUE,selection=selection,
                               seed=seed,num.threads=1L),
    warning=function(w) notes <<- c(notes, conditionMessage(w)))
  numerics <- model$numerics
  if (length(notes)) numerics$warnings <- unique(c(numerics$warnings,notes))
  rows <- rownames(samples[[1]]$latent)
  block <- function(name, count) {
    indices <- match(paste0(name,":",seq_len(count)), rows)
    if (anyNA(indices)) stop("Missing posterior coordinates for ",name)
    do.call(rbind,lapply(samples,function(sample) as.numeric(sample$latent[indices])))
  }
  eta <- block("APredictor",nrow(X))
  colnames(eta) <- rownames(X)
  beta <- matrix(numeric(),length(samples),0)
  if(ncol(X)) {
    beta <- sweep(block("coef_id",ncol(model$coefficient_transform)) %*%
                     t(model$coefficient_transform),2,model$prior_mean,"+")
    colnames(beta) <- colnames(X)
  }
  family_slope <- if (!is.null(slope)) block("family_slope",ncol(slope)) else NULL
  hyper <- function(name) {
    vapply(samples,function(s) {
      if (!name %in% names(s$hyperpar)) stop("No joint parameter named ",name)
      unname(s$hyperpar[name])
    },numeric(1))
  }
  thresholds <- sigma <- NULL
  if (model$outcome$family=="ordinal") {
    count <- length(model$outcome$levels)-1L
    fixed <- .fixed_pom(model$outcome,model$likelihood_hyper)
    thresholds <- if(is.null(fixed)) {
      theta <- do.call(cbind,lapply(paste0("theta", seq_len(count), " for POM"),hyper))
      .pom_thresholds(theta)
    } else matrix(rep(fixed,each=nrow(eta)),nrow=nrow(eta))
  }
  if (model$outcome$family=="gaussian") {
    fixed <- .fixed_coordinate(.gaussian_precision(model$likelihood_hyper))
    log_precision <- if(is.null(fixed)) hyper("Log precision for the Gaussian observations") else
      rep(fixed,nrow(eta))
    sigma <- exp(-0.5*log_precision)
    if(any(!is.finite(sigma)) || any(sigma<=0)) stop("Unrepresentable residual SD")
  }
  structure(list(eta=eta,beta=beta,thresholds=thresholds,sigma=sigma,
                 observed_design=X, observation=model$observation,
                 family_slope=family_slope,family_basis=model$family_basis,
                 random_components=model$random_components,seed=seed,origin="posterior",
                 numerics=numerics,input_sha256=model$input_sha256,
                 outcome=model$outcome,language_keys=model$language_keys,
                 aggregation=model$aggregation),class="regression_joint_draws")
}

# Update only the declared predictor contrast, retaining random intercepts and the
# original branch/spatial coordinates. A varying slope moves with its predictor.
regression_profile_eta <- function(draws, profile=NULL) {
  if (is.null(profile)) return(draws$eta)
  X <- draws$observed_design
  if (!is.matrix(profile) || !identical(dimnames(profile), dimnames(X)) ||
      !identical(dim(profile),dim(X)) || any(!is.finite(profile)))
    stop("Profile must have the frozen language and parameter axes, in order")
  if (!identical(dimnames(draws$beta)[[2]],colnames(X)) ||
      !identical(dimnames(draws$eta)[[2]],rownames(X)) ||
      nrow(draws$beta)!=nrow(draws$eta)) stop("Joint draw axes differ from the saved design")
  delta <- profile-X
  eta <- draws$eta + draws$beta %*% t(delta)
  b <- draws$family_basis
  if(!is.null(b$D)) {
    change <- family_predictor_basis(b$roots,delta,colnames(X),b$term,FALSE)$D
    eta <- eta + as.matrix(draws$family_slope %*% Matrix::t(change))
  }
  eta
}

# Standardize responses over the original languages, retaining their fitted random effects.
# A profile is a replacement fixed design with the original language and parameter axes.
regression_responses <- function(model, profiles=list(observed=NULL), reference=NULL,
                                 n=1000L, seed=1L) {
  X <- model$observed_design
  outcome <- model$outcome
  labels <- names(profiles)
  if (!length(labels) || length(labels) != length(profiles) || anyNA(labels) ||
      any(!nzchar(labels)) || anyDuplicated(labels)) stop("Give each profile a distinct name")
  if (!is.null(reference) && !(length(reference)==1L && reference %in% labels))
    stop("Reference must name a supplied profile")
  joint <- inherits(model,"regression_joint_draws")
  origin <- if (joint) model$origin else "posterior"
  status <- regression_solver_status(model$numerics, origin)
  if (status=="failed") {
    # Return a diagnostic result even when no posterior samples could be extracted.
    return(list(outcome=outcome, languages=nrow(X), draws=0L, reference=reference,
                random_components=model$random_components, aggregation=model$aggregation,
                origin=origin, seed=if (joint) model$seed else NULL, input_sha256=model$input_sha256,
                numerics=model$numerics, solver_status=status, estimates=NULL, differences=NULL))
  }
  components <- switch(outcome$family,
    bernoulli=paste(names(outcome$codes)[unlist(outcome$codes)==1], collapse=" / "),
    gaussian=outcome$variable_id, ordinal=unname(unlist(outcome$levels)))
  draws <- if (joint) model else regression_joint_draws(model,n,seed)
  values <- array(NA_real_, c(nrow(draws$eta),length(profiles),length(components)))
  for (j in seq_along(profiles)) {
    eta <- regression_profile_eta(draws,profiles[[j]])
    if(outcome$family=="ordinal") {
      previous <- 0
      for(k in seq_len(ncol(draws$thresholds))) {
        cumulative <- rowMeans(plogis(draws$thresholds[,k]-eta))
        values[,j,k] <- cumulative-previous
        previous <- cumulative
      }
      values[,j,length(components)] <- 1-previous
    } else values[,j,1] <- rowMeans(if(outcome$family=="gaussian") eta else plogis(eta))
  }
  summarize <- function(v, indices, compared) {
    do.call(rbind, lapply(indices, function(j) do.call(rbind, lapply(seq_along(components), function(k) {
      x <- v[,j,k]
      if (compared) x <- x - v[,match(reference,labels),k]
      q <- unname(stats::quantile(x, c(.5,.025,.975)))
      data.frame(profile=labels[j], outcome_component=components[k], median=q[1],
                 lower=q[2], upper=q[3], stringsAsFactors=FALSE)
    }))))
  }
  dimnames(values) <- list(NULL,labels,components)
  list(outcome=outcome, languages=nrow(X), draws=nrow(draws$eta), reference=reference,
       seed=draws$seed, input_sha256=draws$input_sha256, numerics=draws$numerics,
       solver_status=regression_solver_status(draws$numerics, draws$origin),
       standardized_draws=values,
       random_components=draws$random_components, aggregation=draws$aggregation,origin=draws$origin,
       estimates=summarize(values, seq_along(labels), FALSE),
       differences=if (!is.null(reference))
         summarize(values, which(labels!=reference), TRUE) else NULL)
}

# A single likelihood factor per language. Replicated outcomes, marginal
# intervals, or contributions from separate draws cannot substitute for eta.
regression_log_likelihood <- function(draws) {
  if (isFALSE(draws$numerics$solver_ok)) stop("Cannot score a failed fit")
  eta <- draws$eta
  y <- draws$observation
  if(!inherits(draws,"regression_joint_draws") || !identical(draws$origin,"posterior") ||
     !is.matrix(eta) || any(!is.finite(eta)) || anyNA(y) ||
     !identical(names(y),colnames(eta)) || anyDuplicated(names(y)) ||
     !identical(names(y),draws$language_keys))
    stop("Use posterior draws and observations on their original language axis")
  shape <- draws$outcome$family
  logp <- eta
  if(shape=="bernoulli") {
    stopifnot(all(y %in% c(0,1)))
    return(sweep(eta,2,y,"*")-pmax(eta,0)-log1p(exp(-abs(eta))))
  }
  if(shape=="gaussian") {
    stopifnot(length(draws$sigma)==nrow(eta),all(is.finite(draws$sigma)),all(draws$sigma>0))
    logp[] <- dnorm(sweep(eta,2,y,"-"),sd=draws$sigma,log=TRUE)
    return(logp)
  }
  t <- draws$thresholds
  stopifnot(shape=="ordinal",is.matrix(t),nrow(t)==nrow(eta),
    ncol(t)==length(draws$outcome$levels)-1L, all(is.finite(t)),
    all(y %in% seq_len(ncol(t)+1L)),!any(apply(t,1,is.unsorted,strictly=TRUE)))
  for(i in seq_along(y)) {
    k <- y[i]
    lo <- if(k==1L) -Inf else t[,k-1L]
    hi <- if(k>ncol(t)) Inf else t[,k]
    # log(P(lo < Y* <= hi)), avoiding subtraction of nearly equal probabilities.
    logp[,i] <- plogis(hi-eta[,i],log.p=TRUE) + plogis(eta[,i]-lo,log.p=TRUE) +
      log(-expm1(lo-hi))
  }
  logp
}
