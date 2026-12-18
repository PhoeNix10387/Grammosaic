# Columns represent the explicitly chosen held-out units. Supply their actual
# likelihood contributions (or appropriate conditional predictive densities).
psis_loo <- function(log_lik, observation_keys, chain_id=NULL, r_eff=NULL) {
  stopifnot(is.matrix(log_lik), ncol(log_lik)==length(observation_keys),
    length(observation_keys)>0L, !anyNA(observation_keys), !anyDuplicated(observation_keys),
    nrow(log_lik)>1L, all(is.finite(log_lik)))
  if (is.null(chain_id) == is.null(r_eff))
    stop("Supply chain_id for MCMC or explicit relative efficiency for these draws.")
  if (!is.null(chain_id)) {
    stopifnot(length(chain_id)==nrow(log_lik), !anyNA(chain_id))
    scaled <- sweep(log_lik, 2L, apply(log_lik, 2L, max), "-")
    r_eff <- loo::relative_eff(exp(scaled), chain_id=chain_id)
  }
  stopifnot(length(r_eff) %in% c(1L, ncol(log_lik)), all(is.finite(r_eff)), all(r_eff>0))
  colnames(log_lik) <- as.character(observation_keys)
  result <- loo::loo(log_lik, r_eff=r_eff, cores=1, save_psis=TRUE)
  rownames(result$pointwise) <- as.character(observation_keys)
  result
}

# Export a reusable, keyed score table. Caller declares the effective training
# unit and how the draws were obtained. Scores.from_loo reads the same fields.
loo_scores <- function(log_lik, observations, observation_unit, chain_id=NULL, r_eff=NULL) {
  keys <- colnames(log_lik)
  if(is.null(keys) || any(!nzchar(keys)) || anyDuplicated(names(observations)) ||
     !setequal(keys,names(observations)) || anyNA(observations) ||
     !is.character(observation_unit) || length(observation_unit)!=1L ||
     !nzchar(observation_unit)) stop("Use the exact observation keys and unit")
  result <- psis_loo(log_lik,keys,chain_id=chain_id,r_eff=r_eff)
  k <- as.numeric(loo::pareto_k_values(result))
  ess <- as.numeric(loo::psis_n_eff_values(result))
  cutoff <- min(1-1/log10(nrow(log_lik)),.7)
  finite <- function(v) if(length(v)==1L && is.finite(v)) unname(v) else NULL
  list(method="psis_loo",observation_unit=observation_unit,observations=length(keys),
       draws=nrow(log_lik),pareto_k_threshold=cutoff,
       bad_pareto_k_count=sum(!is.finite(k) | k>=cutoff),
       elpd_loo=unname(result$estimates["elpd_loo","Estimate"]),
       looic=unname(result$estimates["looic","Estimate"]),
       p_loo=unname(result$estimates["p_loo","Estimate"]),
       mcse_elpd_loo=finite(loo::mcse_loo(result)),
       loo_version=as.character(utils::packageVersion("loo")),
       pointwise=lapply(seq_along(keys), function(i) list(
         observation_key=keys[[i]], y=observations[[keys[[i]]]],
         elpd_loo=unname(result$pointwise[i,"elpd_loo"]),
         p_loo=unname(result$pointwise[i,"p_loo"]),
         pareto_k=finite(k[i]),psis_ess=finite(ess[i]))))
}
