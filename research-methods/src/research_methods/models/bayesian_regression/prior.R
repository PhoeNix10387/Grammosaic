# Independent use on the frozen R design. Draw explicit prior scales only.
# A supplied sigma sequence can also represent a sensitivity scenario.
regression_prior_draws <- function(z,n,seed,bm_sigma=NULL,residual_sigma=NULL,thresholds=NULL) {
  stopifnot(length(n)==1L,is.finite(n),n>0,n==as.integer(n))
  set.seed(seed)
  scale_vector <- function(x) {
    if(!is.numeric(x) || !(length(x)%in%c(1L,n)) || any(!is.finite(x)) || any(x<=0))
      stop("Supply one positive SD, or one per prior draw")
    rep_len(x,n)
  }
  precision_scale <- function(prec) {
    if(isTRUE(prec$fixed) && !is.null(prec$initial))
      return(scale_vector(exp(-.5*prec$initial)))
    if(identical(prec$prior,"pc.prec")) {
      param <- unlist(prec$param)
      if (length(param)!=2L || param[1]<=0 || param[2]<=0 || param[2]>=1)
        stop("Invalid PC precision prior")
      return(rexp(n,-log(param[2])/param[1]))
    }
    stop("Specify prior SD draws for this precision prior")
  }
  type <- z$outcome$family
  sigma <- NULL
  if(type=="gaussian") sigma <- if(is.null(residual_sigma))
    precision_scale(z$likelihood_hyper$prec) else scale_vector(residual_sigma)
  if(type=="ordinal") {
    if(is.null(thresholds)) stop("Supply ordered threshold draws under a declared prior")
    if(is.null(dim(thresholds))) thresholds <- matrix(rep(thresholds,each=n),nrow=n)
    if(nrow(thresholds)!=n || ncol(thresholds)!=length(z$outcome$levels)-1 ||
       any(!is.finite(thresholds)) || any(apply(thresholds,1,is.unsorted,strictly=TRUE)))
       stop("Expected increasing thresholds, one row per draw")
  }
  if(!is.null(z$B)) bm_sigma <- if(is.null(bm_sigma)) precision_scale(z$bm_hyper$prec) else
    scale_vector(bm_sigma)
  beta <- matrix(numeric(),n,0)
  if(ncol(z$X)) {
    transform <- gaussian_coefficient_basis(z$covariance)
    beta <- sweep(matrix(rnorm(n*ncol(transform)),n)%*%t(transform),2,z$means,"+")
    colnames(beta) <- colnames(z$X)
  }
  fixed <- beta%*%t(z$X)
  effects <- list()
  hyper <- list()
  simulate <- function(A,sd) matrix(rnorm(n*ncol(A)),n)*sd
  if(!is.null(z$B)) {
    hyper$bm_sigma <- bm_sigma
    effects$phylogeny <- as.matrix(simulate(z$B,bm_sigma)%*%Matrix::t(z$B))
  }
  slope <- NULL
  if(!is.null(z$family_basis)) {
    b <- z$family_basis
    prior <- function(settings) if(is.null(settings$tail)) scale_vector(settings$sigma) else
        rexp(n,-log(settings$tail)/settings$sigma)
    if(!is.null(b$Z)) {
      hyper$family_intercept <- prior(b$settings$intercept)
      effects$family_intercept <- as.matrix(simulate(b$Z,hyper$family_intercept)%*%Matrix::t(b$Z))
    }
    if(!is.null(b$D)) {
      hyper$family_slope <- prior(b$settings$slope)
      slope <- simulate(b$D,hyper$family_slope)
      effects$family_slope <- as.matrix(slope%*%Matrix::t(b$D))
    }
  }
  if(!is.null(z$spatial)) {
    sim <- prior_spherical_effect(z$spatial$spde,z$spatial$language_A,n)
    effects$space <- sim$effect
    hyper$spatial_range_radians <- sim$range
    hyper$spatial_sigma <- sim$sigma
  }
  eta <- Reduce("+",effects,init=fixed)
  colnames(eta) <- rownames(z$X)
  structure(list(eta=eta,beta=beta,thresholds=thresholds,sigma=sigma,
    observed_design=z$X,observation=z$y,language_keys=names(z$y),
    outcome=z$outcome,aggregation=z$aggregation,random_components=names(effects),
    family_basis=z$family_basis,family_slope=slope,effects=effects,hyper=hyper,
    seed=seed,origin="prior"),class="regression_joint_draws")
}

# Use the mesh's actual PC hyperparameters and linear constraints for each draw.
prior_spherical_effect <- function(spde,A,n) {
  hyper <- spde$f$hyper.default
  pc <- unlist(hyper$theta1$param,use.names=FALSE)
  if (!identical(spde$model,"pcmatern") || spde$n.theta!=2L ||
      !identical(hyper$theta1$prior,"pcmatern") || length(pc)!=3L ||
      any(!is.finite(pc)) || any(pc<=0)) stop("Unsupported mesh prior")
  constraints <- spde$f$extraconstr
  if(isTRUE(spde$f$constr)) constraints <- list(
      A=rbind(constraints$A,rep(1,spde$n.spde)),e=c(constraints$e,0))
  if(is.null(constraints)) stop("Mesh integration constraint unavailable")
  range <- if(isTRUE(hyper$theta1$fixed)) rep(exp(hyper$theta1$initial),n) else
    (pc[1]/rexp(n))^(2/pc[3])
  sigma <- if(isTRUE(hyper$theta2$fixed)) rep(exp(hyper$theta2$initial),n) else rexp(n,pc[2])
  effect <- matrix(NA_real_,n,nrow(A))
  for(i in seq_len(n)) {
    Q <- INLA::inla.spde2.precision(spde,theta=log(c(range[i],sigma[i])))
    field <- INLA::inla.qsample(1L,Q=Q,constr=constraints,seed=sample.int(.Machine$integer.max,1L),
                               num.threads="1:1",logdens=FALSE,compute.mean=FALSE)
    effect[i,] <- as.numeric(A%*%field[,1L])
  }
  list(effect=effect,range=range,sigma=sigma)
}
