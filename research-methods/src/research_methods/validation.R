# Columns represent the explicitly chosen held-out units. Supply their actual
# likelihood contributions (or appropriate conditional predictive densities).
psis_loo <- function(log_lik, observation_keys, chain_id=NULL, r_eff=NULL) {
  stopifnot(is.matrix(log_lik), is.numeric(log_lik), ncol(log_lik)>0L,
    nrow(log_lik)>1L, all(is.finite(log_lik)))
  if (!is.atomic(observation_keys) || !is.null(dim(observation_keys)) ||
      anyNA(observation_keys) || (is.numeric(observation_keys) && any(!is.finite(observation_keys))))
    stop("Supply one nonmissing observation key per likelihood column.")
  keys <- unname(as.character(observation_keys))
  if (length(keys)!=ncol(log_lik) || anyNA(keys) || any(!nzchar(trimws(keys))) ||
      anyDuplicated(keys))
    stop("Observation keys must be unique and nonblank after conversion to text.")
  if (!is.null(colnames(log_lik)) && !identical(unname(colnames(log_lik)), keys))
    stop("Observation keys must match the likelihood column names in order.")
  colnames(log_lik) <- keys
  if (is.null(chain_id) == is.null(r_eff))
    stop("Supply chain_id for MCMC or explicit relative efficiency for these draws.")
  if (!is.null(chain_id)) {
    stopifnot(length(chain_id)==nrow(log_lik), !anyNA(chain_id))
    scaled <- sweep(log_lik, 2L, apply(log_lik, 2L, max), "-")
    r_eff <- loo::relative_eff(exp(scaled), chain_id=chain_id)
  }
  if (!is.numeric(r_eff) || !is.null(dim(r_eff)) ||
      !length(r_eff) %in% c(1L, ncol(log_lik)) || any(!is.finite(r_eff)) || any(r_eff<=0))
    stop("Supply a positive finite r_eff for all draws or one per observation.")
  if (!is.null(names(r_eff)) && !identical(names(r_eff), keys))
    stop("Named r_eff values must match the likelihood column names in order.")
  result <- loo::loo(log_lik, r_eff=r_eff, cores=1, save_psis=TRUE)
  if (!identical(rownames(result$pointwise), keys))
    stop("Pointwise LOO results do not match the observation keys in order.")
  result
}

# Export a reusable, keyed score table. Caller declares the effective training
# unit and how the draws were obtained. Scores.from_loo reads the same fields.
loo_scores <- function(log_lik, observations, observation_unit, chain_id=NULL, r_eff=NULL) {
  keys <- colnames(log_lik)
  recorded <- function(y) {
    if (!is.atomic(y) || length(y)!=1L || anyNA(y)) return(FALSE)
    if (is.numeric(y)) return(is.finite(y))
    nzchar(trimws(as.character(y)))
  }
  if (is.null(keys) || anyDuplicated(names(observations)) ||
      !setequal(keys,names(observations)) || !all(vapply(observations, recorded, logical(1))) ||
      !is.character(observation_unit) || !recorded(observation_unit))
    stop("Use the exact observation keys, recorded responses and unit.")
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
         pareto_k=finite(k[i]),psis_ess=finite(ess[i]),
         r_eff=unname(result$diagnostics$r_eff[i]))))
}
