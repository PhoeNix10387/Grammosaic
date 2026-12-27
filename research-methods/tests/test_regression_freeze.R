args <- commandArgs(TRUE)
source(args[1])
source(args[2])
source(file.path(dirname(args[2]),"prior.R"))
# Component-specific information can disappear even with many distinct units.
rows <- function(K) function(i) K[i,,drop=FALSE]
X <- matrix(1,6,1)
K <- outer(1:6%%2,1:6%%2,"==") * 1
perfect <- .relationship_geometry(X,rows(K),rows(2*K+diag(6)),block_size=2L)
lost <- .relationship_geometry(cbind(X,1:6%%2),rows(K),rows(diag(6)))
saturated <- .relationship_geometry(diag(6),rows(K),rows(K))
stopifnot(abs(perfect$cosine-1)<1e-11,
          is.na(lost$cosine),setequal(lost$absorbed,c("phylogeny","space")),
          identical(saturated$reason,"insufficient_residual_dimensions"))
failed <- regression_numerics(list(ok=FALSE,misc=list(mode.status=2,warnings="aborted")))
stopifnot(failed$mode_status==2,!failed$solver_ok,failed$warnings=="aborted",
          is.na(regression_numerics(list())$mode_status),
          is.na(regression_numerics(list(mode=list(mode.status=1),misc=list(mode.status=0)))$mode_status))
signal <- function(...) regression_solver_status(regression_numerics(list(...)))
stopifnot(signal()=="unknown", signal(ok=FALSE)=="failed",
          signal(ok=TRUE)=="unknown", signal(mode=list(mode.status=0))=="unknown",
          signal(ok=TRUE,mode=list(mode.status=0),misc=list(mode.status=1))=="unknown",
          signal(ok=TRUE,misc=list(mode.status=1))=="warning",
          signal(ok=TRUE,warnings="precision",mode=list(mode.status=0))=="warning",
          signal(ok=TRUE,mode=list(mode.status=0))=="ok",
          regression_solver_status(NULL,"prior")=="not_applicable")
bad <- list(numerics=failed,observed_design=X)
stopifnot(regression_responses(bad)$solver_status=="failed",
          grepl("Solver failed",try(regression_joint_draws(bad),silent=TRUE)))
for (path in args[-(1:2)]) {
  z <- read_regression_input(path)
  stopifnot(identical(z$input_sha256,unname(tools::sha256sum(path))))
  stopifnot(identical(rownames(z$B), names(z$y)), identical(rownames(z$spatial$language_A),names(z$y)),
    max(abs(z$spatial$language_A[2,] - (z$spatial$A[2,]+z$spatial$A[3,])/2)) < 1e-10,
    max(abs(Matrix::rowSums(z$B^2)-1)) < 1e-10,
    abs(sum(z$B[1,]*z$B[3,])-1/3)<1e-10, sum(z$B[1,]*z$B[2,])==0)
  prior <- regression_prior_draws(z,3L,102L,residual_sigma=.8,thresholds=c(-1,1))
  stopifnot(identical(prior$origin,"prior"),
    identical(names(prior$effects),c("phylogeny","space")),
    isTRUE(all.equal(unname(prior$eta),unname(prior$beta%*%t(z$X)+
      prior$effects$phylogeny+prior$effects$space))),
    identical(regression_responses(prior)$origin,"prior"),
    identical(regression_responses(prior)$solver_status,"not_applicable"),
    identical(regression_responses(prior)$input_sha256,z$input_sha256))
  if(z$outcome$family == "gaussian") {
    broken <- jsonlite::read_json(path)
    invalid <- tempfile()
    for (point in list(list(15,NULL),list(15),list(15,20,30),list(TRUE,15))) {
      broken$spatial$points[[1]] <- point
      jsonlite::write_json(broken,invalid,auto_unbox=TRUE,digits=NA)
      stopifnot(grepl("frozen matrix",try(read_regression_input(invalid),silent=TRUE)))
    }
    set.seed(991)
    # Known shared ancestry by parity, with one shared branch of length one.
    n <- length(z$y)
    B <- as.matrix(z$B)
    covariance <- outer(seq_len(n)%%2,seq_len(n)%%2,"==")/3+diag(n)*2/3
    raw <- B%*%matrix(rnorm(ncol(B)*5000),ncol(B))
    err_bm <- max(abs(tcrossprod(raw)/5000-covariance))
    # Sample the constrained SPDE directly and compare with an independent
    # dense conditional covariance, then project its points to language units.
    spde <- z$spatial$spde
    Q <- INLA::inla.spde2.precision(spde,theta=log(c(2000/6371.0088,.8)))
    constraints <- spde$f$extraconstr
    if(isTRUE(spde$f$constr)) constraints <- list(
        A=rbind(constraints$A,rep(1,nrow(Q))),e=c(constraints$e,0))
    V <- solve(as.matrix(Q))
    C <- as.matrix(constraints$A)
    Vc <- V-V%*%t(C)%*%solve(C%*%V%*%t(C),C%*%V)
    draws <- INLA::inla.qsample(5000L,Q=Q,constr=constraints,seed=891,
                               num.threads="1:1",logdens=FALSE,compute.mean=FALSE)
    A <- as.matrix(z$spatial$language_A)
    target <- A%*%Vc%*%t(A)
    # The diagnostic follows individual sites before the language projection.
    points <- as.matrix(z$spatial$A)
    positions <- points%*%Vc%*%t(points)
    diag_sites <- spherical_diagnostics(z$spatial,2000,.8)
    ij <- as.matrix(diag_sites$pairs[c("from","to")])
    stopifnot(max(abs(diag_sites$sites$variance-diag(positions)))<1e-10,
              max(abs(diag_sites$pairs$covariance-positions[ij]))<1e-10,
              max(abs(diag_sites$pairs$correlation-cov2cor(positions)[ij]))<1e-10)
    # Independent, dense projection of the two kernels on exactly this design.
    P <- diag(n)-z$X%*%solve(crossprod(z$X),t(z$X))
    partial <- function(x) {
      K <- P%*%x%*%P
      K-sum(diag(K))/sum(diag(P))*P
    }
    a <- partial(covariance)
    b <- partial(target)
    alignment <- relationship_alignment(z,2000)
    stopifnot(abs(alignment$cosine-sum(a*b)/sqrt(sum(a*a)*sum(b*b)))<1e-8,
              alignment$residual_dimensions==n-2L,alignment$point_role=="society")
    other <- z
    other$B <- other$B[n:1,]
    stopifnot(inherits(try(relationship_alignment(other,2000),silent=TRUE),"try-error"))
    err_field <- max(abs(tcrossprod(A%*%draws)/5000-target))/max(diag(target))
    cat("Simulated BM, spatial covariance max relative errors",err_bm,err_field,"\n")
    stopifnot(err_bm<.1,err_field<.1)
  }
  r <- fit_regression_input(z)
  stopifnot(isTRUE(r$numerics$solver_ok),
            identical(r$numerics$mode_status,r$fit$misc$mode.status),
            identical(r$numerics,regression_joint_draws(r,8L,3L)$numerics))
  stopifnot(identical(r$random_components,c("phylogeny","space")))
  estimates <- r$prior_mean + r$coefficient_transform %*% r$fit$summary.random$coef_id$mean
  stopifnot(estimates[match("beta:x",r$coefficient_names)] > 0, all(is.finite(estimates)),
            nrow(r$fit$summary.random$branch)==ncol(z$B),
            nrow(r$fit$summary.random$space)==ncol(z$spatial$A))
  raised <- z$X
  raised[,"beta:x"] <- raised[,"beta:x"] + 1
  result <- regression_responses(r, list(observed=NULL, raised=raised, identical=NULL),
                                 reference="observed", n=64L, seed=4L)
  stopifnot(identical(result$numerics,r$numerics),
            identical(result$solver_status,regression_solver_status(r$numerics)),
            identical(result$seed,4L),identical(result$input_sha256,z$input_sha256))
  d <- result$differences
  stopifnot(all(result$estimates$lower <= result$estimates$median),
            all(result$estimates$median <= result$estimates$upper),
            all(d$lower[d$profile=="identical"]==0), all(d$upper[d$profile=="identical"]==0),
            tail(d$median[d$profile=="raised"],1)>0)
  if (z$outcome$family!="gaussian") stopifnot(all(result$estimates$lower>=0),
                                                all(result$estimates$upper<=1))
  if (z$outcome$family=="ordinal") stopifnot(identical(unique(d$outcome_component),
                                                         unlist(z$outcome$levels)))
  cat(z$outcome$family, length(z$y), "languages; slope", estimates[length(estimates)], "\n")
}
