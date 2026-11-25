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
  list(y=setNames(unlist(d$y), langs), X=X, W=W, B=B, spatial=geo, outcome=d$outcome,
       bm_hyper=d$bm_hyper, likelihood_hyper=d$likelihood_hyper,
       covariance=covariance, means=means, contribution_keys=d$contribution_keys)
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
    sd <- sqrt(diag(z$covariance))
    e <- eigen(z$covariance / outer(sd, sd), symmetric=TRUE)
    keep <- e$values > max(e$values) * length(e$values) * .Machine$double.eps
    transform <- sd * sweep(e$vectors[,keep,drop=FALSE], 2, sqrt(e$values[keep]), "*")
    A <- c(A, list(z$X %*% transform))
    effects <- c(effects, list(list(coef_id=seq_len(ncol(transform)))))
    rhs <- c(rhs, "f(coef_id, model='iid', hyper=list(prec=list(initial=0, fixed=TRUE)))")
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
  list(fit=fit, outcome=z$outcome, observed_design=z$X, coefficient_names=colnames(z$X), prior_mean=z$means,
       coefficient_transform=if (ncol(z$X)) transform else NULL, language_keys=names(z$y))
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
  deltas <- lapply(profiles, function(x) {
    if (is.null(x)) return(NULL)
    if (!is.matrix(x) || !identical(dimnames(x), dimnames(X)) ||
        !identical(dim(x), dim(X)) || any(!is.finite(x)))
      stop("Profile must have the frozen language and parameter axes, in order")
    x - X
  })
  components <- switch(outcome$family,
    bernoulli=paste(names(outcome$codes)[unlist(outcome$codes)==1], collapse=" / "),
    gaussian=outcome$variable_id, ordinal=unname(unlist(outcome$levels)))
  selected <- list(APredictor=seq_len(nrow(X)))
  if (ncol(X)) selected$coef_id <- seq_len(ncol(model$coefficient_transform))
  draws <- INLA::inla.posterior.sample(n, model$fit, intern=TRUE, selection=selected,
                                        num.threads=1L, seed=seed)
  latent_names <- rownames(draws[[1]]$latent)
  position <- function(term, count) {
    indices <- match(paste0(term, ":", seq_len(count)), latent_names)
    if (anyNA(indices)) stop("Posterior sample lacks requested fitted coordinates")
    indices
  }
  eta_idx <- position("APredictor", nrow(X))
  if (ncol(X)) coef_idx <- position("coef_id", ncol(model$coefficient_transform))
  if (outcome$family=="ordinal") {
    theta_idx <- match(paste0("theta", seq_len(length(components)-1L), " for POM"),
                       names(draws[[1]]$hyperpar))
    if (anyNA(theta_idx)) stop("Missing joint POM thresholds")
  }
  values <- array(NA_real_, c(length(draws),length(profiles),length(components)))
  for (i in seq_along(draws)) {
    draw <- draws[[i]]
    base <- as.numeric(draw$latent[eta_idx])
    if (ncol(X))
      beta <- model$prior_mean + model$coefficient_transform %*% draw$latent[coef_idx]
    if (outcome$family=="ordinal") {
      theta <- draw$hyperpar[theta_idx]
      cut <- cumsum(c(theta[1], exp(theta[-1])))
    }
    for (j in seq_along(profiles)) {
      eta <- if (is.null(deltas[[j]]) || !ncol(X)) base else
        base + as.numeric(deltas[[j]] %*% beta)
      values[i,j,] <- switch(outcome$family,
        gaussian=mean(eta), bernoulli=mean(plogis(eta)),
        ordinal=diff(c(0, vapply(cut, function(k) mean(plogis(k-eta)), numeric(1)), 1)))
    }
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
  list(outcome=outcome, languages=nrow(X), draws=length(draws), reference=reference,
       estimates=summarize(values, seq_along(labels), FALSE),
       differences=if (!is.null(reference))
         summarize(values, which(labels!=reference), TRUE) else NULL)
}
