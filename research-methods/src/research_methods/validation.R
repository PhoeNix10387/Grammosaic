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
