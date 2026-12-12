source(file.path(dirname(normalizePath(sys.frame(1)$ofile)), "../../../validation.R"), local=TRUE)
# Joint approximate posterior draws retain latent-effect uncertainty.
# PSIS removes one language likelihood; it does not validate INLA approximation accuracy.
language_log_likelihood <- function(eta, y) {
  stopifnot(is.matrix(eta),ncol(eta)==length(y),all(y %in% c(0,1)),all(is.finite(eta)))
  # Stable Bernoulli logit likelihood, including large positive/negative predictors.
  sweep(eta,2,y,`*`) - pmax(eta,0) - log1p(exp(-abs(eta)))
}
.unreliable_pareto_k <- function(k, threshold) !is.finite(k) | k >= threshold
psis_language_loo <- function(log_lik, data, seed) {
  stopifnot(requireNamespace("loo",quietly=TRUE),is.matrix(log_lik),
    ncol(log_lik)==nrow(data),!anyDuplicated(data$language_object_key),
    all(is.finite(log_lik)))
  result <- psis_loo(log_lik,data$language_object_key,r_eff=1)
  k <- as.numeric(loo::pareto_k_values(result))
  ess <- as.numeric(loo::psis_n_eff_values(result))
  threshold <- min(1-1/log10(nrow(log_lik)),0.7)
  bad <- .unreliable_pareto_k(k, threshold)
  finite_or_null <- function(x) if(length(x)==1L && is.finite(x)) as.numeric(x) else NULL
  estimates <- result$estimates
  points <- result$pointwise
  list(looic=unname(estimates["looic","Estimate"]),
    elpd_loo=unname(estimates["elpd_loo","Estimate"]),
    p_loo=unname(estimates["p_loo","Estimate"]),
    observations=ncol(log_lik),draws=nrow(log_lik),seed=seed,
    pareto_k_threshold=threshold,bad_pareto_k_count=sum(bad),
    nonfinite_pareto_k_count=sum(!is.finite(k)),reliable=!any(bad),
    mcse_elpd_loo=finite_or_null(loo::mcse_loo(result)),
    observation_unit="language",method="psis_loo",
    posterior_approximation="INLA_joint_configuration_posterior",relative_efficiency=1,
    loo_version=as.character(utils::packageVersion("loo")),
    pointwise=lapply(seq_len(nrow(data)),function(i) list(
      language_object_key=data$language_object_key[[i]],y=as.integer(data$y[[i]]),
      looic=unname(points[i,"looic"]),elpd_loo=unname(points[i,"elpd_loo"]),
      p_loo=unname(points[i,"p_loo"]),pareto_k=finite_or_null(k[[i]]),
      psis_ess=finite_or_null(ess[[i]]))))
}
