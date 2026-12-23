# Source dependence/components.R first. Read the frozen keys in their saved order.
read_regression_input <- function(path) {
  d <- jsonlite::read_json(path, simplifyVector=FALSE)
  stopifnot(identical(d$version, "bayesian-regression-input-v1"))
  matrix_rows <- function(x) do.call(rbind, lapply(x, unlist, use.names=FALSE))
  langs <- unlist(d$design$language_keys)
  keys <- vapply(d$contribution_keys, "[[", "", 1L)
  p <- observation_projection(keys, unlist(d$weights))
  W <- p$W[match(langs, p$keys), , drop=FALSE]
  X <- if (length(d$design$columns)) matrix_rows(d$design$language_matrix) else matrix(numeric(), length(langs), 0L)
  colnames(X) <- unlist(d$design$columns)
  rownames(X) <- langs
  covariance <- if (ncol(X)) matrix_rows(d$design$prior_covariance) else matrix(numeric(),0L,0L)
  means <- as.numeric(unlist(d$design$prior_mean))
  B <- geo <- NULL
  if (!is.null(d$bm)) {
    entries <- matrix_rows(d$bm$entries)
    B <- Matrix::sparseMatrix(i=entries[,1]+1L, j=entries[,2]+1L, x=entries[,3],
      dims=unlist(d$bm$shape), dimnames=list(langs, unlist(d$bm$latent_ids)))
  }
  if (!is.null(d$spatial)) {
    points <- matrix_rows(d$spatial$points)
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
       weight_rule=d$weight_rule, model_terms=d$model_terms)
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
regression_numerics <- function(fit) {
  mode <- fit[["mode"]][["mode.status"]]
  misc <- fit[["misc"]][["mode.status"]]
  status <- if (length(mode)) mode else misc
  if (length(mode) && length(misc) && !isTRUE(all.equal(mode,misc))) status <- NA_integer_
  notes <- unique(c(fit[["misc"]][["warnings"]],fit[["warnings"]]))
  ok <- fit[["ok"]]
  list(mode_status=if(length(status)==1L) status else NA_integer_,
       solver_ok=if(length(ok)==1L) ok else NA,
       warnings=as.character(notes))
}

# Fit the frozen fixed design (including singular centered-category priors), BM and SPDE.
# Caller-controlled family priors: Gaussian residual precision or ordinal cutpoints.
fit_regression_input <- function(input, num.threads="1:1") {
  z <- input
  unpack_hyper <- function(h) lapply(h, function(param) lapply(param, unlist))
  bm_hyper <- if (!is.null(z$bm_hyper)) unpack_hyper(z$bm_hyper) else NULL
  control.family <- if (!is.null(z$likelihood_hyper)) list(hyper=unpack_hyper(z$likelihood_hyper)) else list()
  family <- switch(z$outcome$family, bernoulli="binomial", gaussian="gaussian", ordinal="pom")
  if (family == "pom") {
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
  fit <- INLA::inla(formula, data=INLA::inla.stack.data(stack), family=family,
    control.family=control.family, control.predictor=list(A=INLA::inla.stack.A(stack)),
    control.compute=list(config=TRUE), num.threads=num.threads)
  # Keep the transform for interpreting joint posterior draws on the declared scale.
  components <- c(if(!is.null(z$B)) "phylogeny", if(!is.null(z$spatial)) "space",
                  if(!is.null(varying$Z)) "family_intercept", if(!is.null(varying$D)) "family_slope")
  list(fit=fit, numerics=regression_numerics(fit), outcome=z$outcome, observed_design=z$X, coefficient_names=colnames(z$X), prior_mean=z$means,
       random_components=components, family_basis=varying, likelihood_hyper=z$likelihood_hyper,
       observation=z$y, aggregation=z$aggregation,
       coefficient_transform=if (ncol(z$X)) transform else NULL, language_keys=names(z$y))
}

# Extract once. All returned matrices have one row per joint draw in the same order.
# Keep the transformation and original model coordinates out of each profile computation.
regression_joint_draws <- function(model, n=1000L, seed=1L) {
  X <- model$observed_design
  slope <- model$family_basis$D
  selection <- list(APredictor=seq_len(nrow(X)))
  if (ncol(X)) selection$coef_id <- seq_len(ncol(model$coefficient_transform))
  if (!is.null(slope)) selection$family_slope <- seq_len(ncol(slope))
  samples <- INLA::inla.posterior.sample(n,model$fit,intern=TRUE,selection=selection,
                                         seed=seed,num.threads=1L)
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
    theta <- do.call(cbind,lapply(paste0("theta", seq_len(count), " for POM"),hyper))
    thresholds <- theta
    for(k in seq_len(count)[-1]) thresholds[,k] <- thresholds[,k-1L]+exp(theta[,k])
  }
  if (model$outcome$family=="gaussian") {
    precision <- model$likelihood_hyper$prec
    log_precision <- if (isTRUE(precision$fixed)) {
      if(is.null(precision$initial)) stop("Declare fixed Gaussian log precision explicitly")
      rep(as.numeric(precision$initial),nrow(eta))
    } else hyper("Log precision for the Gaussian observations")
    sigma <- exp(-0.5*log_precision)
  }
  structure(list(eta=eta,beta=beta,thresholds=thresholds,sigma=sigma,
                 observed_design=X, observation=model$observation,
                 family_slope=family_slope,family_basis=model$family_basis,
                 random_components=model$random_components,seed=seed,origin="posterior",
                 numerics=model$numerics,outcome=model$outcome,language_keys=model$language_keys,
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
  components <- switch(outcome$family,
    bernoulli=paste(names(outcome$codes)[unlist(outcome$codes)==1], collapse=" / "),
    gaussian=outcome$variable_id, ordinal=unname(unlist(outcome$levels)))
  draws <- if (inherits(model,"regression_joint_draws")) model else regression_joint_draws(model,n,seed)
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
       standardized_draws=values,
       random_components=draws$random_components, aggregation=draws$aggregation,origin=draws$origin,
       estimates=summarize(values, seq_along(labels), FALSE),
       differences=if (!is.null(reference))
         summarize(values, which(labels!=reference), TRUE) else NULL)
}

# A single likelihood factor per language. Replicated outcomes, marginal
# intervals, or contributions from separate draws cannot substitute for eta.
regression_log_likelihood <- function(draws) {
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
