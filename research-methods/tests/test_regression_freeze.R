args <- commandArgs(TRUE)
source(args[1])
source(args[2])
for (path in args[-(1:2)]) {
  z <- read_regression_input(path)
  stopifnot(identical(rownames(z$B), names(z$y)), identical(rownames(z$spatial$language_A),names(z$y)),
    max(abs(z$spatial$language_A[2,] - (z$spatial$A[2,]+z$spatial$A[3,])/2)) < 1e-10,
    max(abs(Matrix::rowSums(z$B^2)-1)) < 1e-10,
    abs(sum(z$B[1,]*z$B[3,])-1/3)<1e-10, sum(z$B[1,]*z$B[2,])==0)
  r <- fit_regression_input(z)
  estimates <- r$prior_mean + r$coefficient_transform %*% r$fit$summary.random$coef_id$mean
  stopifnot(estimates[match("beta:x",r$coefficient_names)] > 0, all(is.finite(estimates)),
            nrow(r$fit$summary.random$branch)==ncol(z$B),
            nrow(r$fit$summary.random$space)==ncol(z$spatial$A))
  raised <- z$X
  raised[,"beta:x"] <- raised[,"beta:x"] + 1
  result <- regression_responses(r, list(observed=NULL, raised=raised, identical=NULL),
                                 reference="observed", n=64L, seed=4L)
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
