# Local working-model information only: no fixed-effect prior precision or jitter.
suppressPackageStartupMessages(library(Matrix))
ess_failure <- function(code,message) stop(structure(list(message=message,call=NULL,code=code),
  class=c('ess_unavailable','error','condition')))
ess_inverse <- function(S,X) {
  if(any(!is.finite(S)) || any(!is.finite(X))) ess_failure('nonfinite_working_matrix','工作矩阵含非有限值。')
  U <- tryCatch(forwardsolve(t(chol(S)),X),error=function(e)
    ess_failure('working_covariance_not_positive_definite','工作协方差无法正定分解；未加入 jitter。'))
  scale <- sqrt(colSums(U^2))
  if(any(scale==0)) ess_failure('fixed_design_rank_deficient','完整固定设计存在零信息列。')
  information <- crossprod(sweep(U,2,scale,'/'))
  reciprocal_condition <- rcond(information)
  if(!is.finite(reciprocal_condition) || reciprocal_condition<=sqrt(.Machine$double.eps))
    ess_failure('fixed_information_ill_conditioned','完整固定信息矩阵退化或数值条件不可靠；未加入先验。')
  V <- tryCatch(chol2inv(chol(information)),error=function(e)
    ess_failure('fixed_design_rank_deficient','完整固定设计不可逆。'))
  list(V=V/outer(scale,scale),reciprocal_condition=reciprocal_condition)
}
local_ess <- function(X,p,C,contrasts) {
  L <- nrow(X)
  if(is.null(L) || L<1 || length(p)!=L || !identical(dim(C),c(L,L))) ess_failure('matrix_dimension_mismatch','语言设计、概率和协方差维度不同。')
  if(any(!is.finite(C))) ess_failure('nonfinite_covariance','依赖协方差含非有限值。')
  tolerance <- L*.Machine$double.eps*max(1,max(abs(C)))
  if(max(abs(C-t(C)))>tolerance || any(diag(C)<0) ||
      min(eigen(C,symmetric=TRUE,only.values=TRUE)$values)< -tolerance)
    ess_failure('invalid_latent_covariance','依赖协方差不对称或非半正定；未加入扰动。')
  if(any(!is.finite(p)) || any(p<=0 | p>=1)) ess_failure('extreme_probability','条件概率为0、1或非有限值，工作方差不可用；未裁剪概率。')
  D <- 1/(p*(1-p))
  dep <- ess_inverse(diag(D,nrow=L)+C,X)
  ind <- ess_inverse(diag(D+diag(C),nrow=L),X)
  estimates <- lapply(contrasts,function(c) {
    if(length(c)!=ncol(X) || any(!is.finite(c))) ess_failure('contrast_dimension_mismatch','对比未对应完整满秩坐标。')
    vd <- as.numeric(crossprod(c,dep$V%*%c)); vi <- as.numeric(crossprod(c,ind$V%*%c))
    if(!is.finite(vd) || !is.finite(vi) || vd<=0 || vi<=0)
      return(list(status='unavailable',variance_dep=NULL,variance_ind=NULL,ess=NULL,above_languages=FALSE,
        reason=list(code='zero_or_invalid_contrast_variance',message='零对比或对比工作方差不可用。')))
    value <- L*vi/vd
    if(!is.finite(value) || value<=0) return(list(status='unavailable',variance_dep=NULL,
      variance_ind=NULL,ess=NULL,above_languages=FALSE,reason=list(
      code='nonfinite_information_equivalent',message='方差比无法表示有限正的近似 ESS。')))
    list(status='available',variance_dep=vd,variance_ind=vi,ess=value,above_languages=value>L,
      reason=NULL)
  })
  list(estimates=estimates,work_variance=D,information_condition=list(
    dependent_reciprocal=dep$reciprocal_condition,independent_reciprocal=ind$reciprocal_condition))
}

# Cov(Au | Hu=0) at the declared frozen field hyperparameters.
projected_constrained_covariance <- function(Q,A,H) {
  if(any(!is.finite(H))) ess_failure('invalid_spatial_constraint','空间约束含非有限值。')
  factor <- tryCatch(Matrix::Cholesky(Matrix::forceSymmetric(Q),LDL=FALSE),error=function(e)
    ess_failure('spatial_precision_not_positive_definite','保存 SPDE 精度无法正定分解；未加入 jitter。'))
  rhs <- cbind(t(A),t(H))
  solved <- tryCatch(as.matrix(Matrix::solve(factor,rhs,system='A')),error=function(e)
    ess_failure('spatial_precision_solve_failed','保存 SPDE 精度无法可靠求解。'))
  residual <- max(abs(Q%*%solved-rhs))/max(1,max(abs(rhs)))
  if(!is.finite(residual) || residual>1e-7)
    ess_failure('spatial_solve_unreliable','SPDE 精度求解残差过大。')
  n <- nrow(A); qh <- solved[,n+seq_len(nrow(H)),drop=FALSE]
  S <- as.matrix(A%*%solved[,seq_len(n),drop=FALSE])
  cross <- as.matrix(A%*%qh); constraint_variance <- as.matrix(H%*%qh)
  conditional <- tryCatch(S-cross%*%solve(constraint_variance,t(cross)),error=function(e)
    ess_failure('spatial_constraint_rank_deficient','原空间约束的条件方差不可逆。'))
  list(C=(conditional+t(conditional))/2,solve_residual=residual,
    constraint_count=nrow(H))
}
