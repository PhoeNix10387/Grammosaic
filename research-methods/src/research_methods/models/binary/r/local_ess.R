args <- commandArgs(trailingOnly=TRUE)
input_dir <- args[[2]]; output_dir <- args[[3]]
script <- sub('^--file=','',grep('^--file=',commandArgs(),value=TRUE)[[1]])
source(file.path(dirname(normalizePath(script)), "../../../dependence/components.R"))
source(file.path(dirname(script),'language_projection.R'))
source(file.path(dirname(script),'local_ess_core.R'))
read_json <- function(path) jsonlite::fromJSON(path,simplifyVector=FALSE)
write_json <- function(x) jsonlite::write_json(x,file.path(output_dir,'ess.json'),auto_unbox=TRUE,
  pretty=TRUE,digits=16,null='null',na='null')
request <- read_json(file.path(output_dir,'request.json'))
meta <- read_json(file.path(input_dir,'input.json'))
result_dir <- request$result_directory
result <- read_json(file.path(result_dir,'result.json'))
stopifnot(identical(meta$specification$observation_model,'language-mean-linear-predictor-v1'),
 identical(result$input_id,request$input_id),
 identical(read_json(file.path(input_dir,'manifest.json'))$id,request$input_id),
 identical(read_json(file.path(result_dir,'manifest.json'))$id,request$result_id))
prepared <- readRDS(file.path(input_dir,'prepared.rds'))
fit <- readRDS(file.path(result_dir,'fit.rds'))
model <- language_prepared(prepared)
X_L <- as.matrix(model$design); L <- nrow(X_L); m <- ncol(X_L)
parameters <- unlist(meta$design$columns)
# Orthonormal category-zero-sum coordinates, followed by every other fixed column.
blocks <- list(); category_columns <- integer(); labels <- character()
for(b in meta$backend$category_blocks) {
 cols <- as.integer(unlist(b$column_indices))+1L; K <- length(cols)
 H <- stats::contr.helmert(K); H <- sweep(H,2,sqrt(colSums(H^2)),'/')
 block <- matrix(0,m,K-1L); block[cols,] <- H; blocks <- c(blocks,list(block))
 category_columns <- c(category_columns,cols)
 labels <- c(labels,paste0(b$name,':zero_sum_coordinate_',seq_len(K-1L)))
}
for(j in setdiff(seq_len(m),category_columns)) {
 column <- matrix(0,m,1L); column[j,1] <- 1; blocks <- c(blocks,list(column))
 labels <- c(labels,parameters[j])
}
T <- do.call(cbind,blocks); X <- X_L%*%T
full_contrasts <- lapply(meta$planned_contrasts,function(d)
  vapply(parameters,function(p) if(is.null(d$parameter_weights[[p]])) 0 else d$parameter_weights[[p]],numeric(1)))
n_contrasts <- length(full_contrasts)
parameter_vectors <- lapply(seq_len(m),function(j) { c <- numeric(m); c[j] <- 1; c })
full_contrasts <- c(full_contrasts,parameter_vectors)
contrasts <- lapply(full_contrasts,function(c) as.numeric(t(T)%*%c))
has_bm <- !is.null(meta$specification$parameters$phylogeny)
has_spatial <- !is.null(meta$specification$parameters$spatial)
conditions <- list(hyperparameters=c(
 if(has_bm) list(phylogeny_sigma=result$phylogeny_sigma$median),
 if(has_spatial) list(spatial_sigma=result$spatial$sigma$median,
 spatial_range_km=result$spatial$range_km$median,
 spatial_range_radians=result$spatial$range_km$median/6371.0088)),
 point_rule='logistic_of_saved_language_linear_predictor_posterior_mean',
 full_columns=as.list(parameters),coordinate_labels=as.list(labels),
 coordinate_transform=lapply(seq_len(nrow(T)),function(i) as.list(T[i,])),language_points=list())
if(is.null(conditions$hyperparameters)) conditions$hyperparameters <- structure(list(),names=character())
estimate <- tryCatch({
 if(!isTRUE(fit$ok) || fit$mode$mode.status!=0) ess_failure('saved_fit_not_successful','保存拟合未成功。')
 summary <- fit$summary.linear.predictor
 predictor_rows <- grep('^APredictor[.:][0-9]+$',rownames(summary))
 predictor_indices <- as.integer(sub('^APredictor[.:]','',rownames(summary)[predictor_rows]))
 positions <- predictor_rows[match(seq_len(L),predictor_indices)]
 if(anyNA(positions) || anyDuplicated(positions)) ess_failure('language_predictor_mapping_unavailable','保存 APredictor 无法映射到实际语言观察。')
 eta <- summary$mean[positions]; p <- stats::plogis(eta)
 if(any(!is.finite(eta))) ess_failure('nonfinite_predictor','语言级预测量后验均值非有限。')
 keys <- model$data$language_object_key
 stopifnot(identical(as.list(keys),meta$design$language_keys))
 conditions$language_points <- lapply(seq_len(L),function(i) list(language_key=keys[i],
   linear_predictor_mean=eta[i],probability=p[i],work_variance=NULL,latent_variance=NULL))
 C <- matrix(0,L,L)
 h <- conditions$hyperparameters
 if(any(!is.finite(unlist(h))) || any(unlist(h)<=0)) ess_failure('invalid_hyperparameter_point','保存依赖超参数中位数不可用。')
 if(has_bm) C <- C+as.matrix(h$phylogeny_sigma^2*tcrossprod(model$B))
 if(has_spatial) {
 constraints <- prepared$spde$f$extraconstr
 if(is.null(constraints) || ncol(constraints$A)!=prepared$spde$n.spde || any(constraints$e!=0))
   ess_failure('spatial_constraint_unavailable','保存的零均值网格积分约束不可用。')
 h <- conditions$hyperparameters
 if(any(!is.finite(unlist(h))) || any(unlist(h)<=0)) ess_failure('invalid_hyperparameter_point','保存依赖超参数中位数不可用。')
 Q <- tryCatch(INLA::inla.spde2.precision(prepared$spde,
   theta=log(c(h$spatial_range_radians,h$spatial_sigma))),error=function(e)
   ess_failure('spatial_precision_unavailable','保存 SPDE 不能在声明条件点构造精度矩阵。'))
 spatial <- projected_constrained_covariance(Q,model$A_spatial,constraints$A)
 C <- C+spatial$C
 }
 calculated <- local_ess(X,p,C,contrasts)
 conditions$language_points <- lapply(seq_len(L),function(i) list(language_key=keys[i],
   linear_predictor_mean=eta[i],probability=p[i],work_variance=calculated$work_variance[i],
   latent_variance=C[i,i]))
 conditions$covariance <- list(bm=if(has_bm) 'sigma_squared_times_frozen_language_B_B_transpose' else NULL,
   spatial=if(has_spatial) 'frozen_projected_constrained_inverse_precision' else NULL,
   constraint_count=if(has_spatial) spatial$constraint_count else NULL,
   spatial_solve_residual=if(has_spatial) spatial$solve_residual else NULL,min_latent_variance=min(diag(C)),
   max_latent_variance=max(diag(C)))
 conditions$information_condition <- calculated$information_condition
 calculated$estimates
},ess_unavailable=function(e) lapply(contrasts,function(c) list(status='unavailable',
 variance_dep=NULL,variance_ind=NULL,ess=NULL,above_languages=FALSE,
 reason=list(code=e$code,message=conditionMessage(e)))))
for(i in seq_along(estimate)) {
 if(i<=n_contrasts) estimate[[i]]$definition <- meta$planned_contrasts[[i]] else {
   parameter <- parameters[i-n_contrasts]
   identity <- list(parameter=parameter,variable_id=NULL,code_id=NULL,role='global_intercept')
   for(b in meta$backend$category_blocks) for(mapping in b$mapping) {
     if(mapping$parameter==parameter) identity <- list(parameter=parameter,
       variable_id=b$variable_id,code_id=mapping$code_id,role='centered_category')
   }
   for(term in meta$terms) if(!is.null(term$parameter) && term$parameter==parameter)
     identity <- list(parameter=parameter,variable_id=term$variable_id,code_id=NULL,role='continuous_slope')
   estimate[[i]] <- c(estimate[[i]],identity)
 }
 estimate[[i]]$full_coefficients <- as.list(unname(full_contrasts[[i]]))
 estimate[[i]]$reduced_coefficients <- as.list(contrasts[[i]])
 estimate[[i]]$source <- list(input_id=request$input_id,result_id=request$result_id,
   artifact='ess',pointer=if(i<=n_contrasts) paste0('/estimates/',i-1L) else
     paste0('/parameter_estimates/',i-n_contrasts-1L))
}
status <- vapply(estimate,function(e) e$status=='available',logical(1))
write_json(list(version='conditional-local-contrast-ess-v1',label='ESS',display_label='近似 ESS',
 input_id=request$input_id,result_id=request$result_id,language_observations=L,
 status=if(all(status)) 'available' else if(any(status)) 'partial' else 'unavailable',
 conditions=conditions,estimates=estimate[seq_len(n_contrasts)],
 parameter_estimates=estimate[n_contrasts+seq_len(m)],
 runtime=list(r=R.version.string,INLA=as.character(packageVersion('INLA')),Matrix=as.character(packageVersion('Matrix')))))
cat('Conditional local contrast ESS saved; no fitting or calibration.\n')
