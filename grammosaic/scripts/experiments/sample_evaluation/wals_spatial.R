# 从仓库根目录运行。输入为 wals_spatial.py 冻结的固定名单和回归设计。
methods <- "research-methods/src/research_methods"
source(file.path(methods, "dependence/components.R"))
source(file.path(methods, "models/bayesian_regression/regression_input.R"))
source(file.path(methods, "results.R"))
source("grammosaic/scripts/experiments/sample_evaluation/spatial_reading.R")

prepare <- function(z) {
  # 所有语言都分别置于 A、B 两种设计中，同一组抽样沿用同一份随机效应。
  a <- regression_profile(z, "63A", "63A-2")
  b <- regression_profile(z, "63A", "63A-1")
  n <- length(z$y)
  is_a <- as.numeric(rowSums(abs(z$X-a))==0)
  is_b <- as.numeric(rowSums(abs(z$X-b))==0)
  stopifnot(n==81, all(is_a+is_b==1), sum(is_a)==24, sum(z$y*is_a)==9, sum(z$y*is_b)==39,
            identical(z$outcome$variable_id, "64A"), all(z$means==0), !is.null(z$B))
  basis <- gaussian_coefficient_basis(z$covariance)
  X <- z$X %*% basis
  d <- (a-b) %*% basis
  stopifnot(max(abs(sweep(d, 2, d[1,])))<1e-9)
  B <- as.matrix(z$B)
  Z <- cbind(X, diag(n))

  function(v) {
    # 复原整张地点协方差矩阵。指定距离内的位置对子集仅用于展示。
    from <- match(v$pairs$from, names(z$y))
    to <- match(v$pairs$to, names(z$y))
    stopifnot(identical(v$sites$row_key,names(z$y)), all(from<to),
              length(from)==choose(n,2), !anyDuplicated(cbind(from,to),MARGIN=1L))
    G <- diag(v$sites$variance)
    G[cbind(from,to)] <- v$pairs$covariance
    G[lower.tri(G)] <- t(G)[lower.tri(G)]
    # 两个独立过程的名义标准差均固定为 1。
    K <- tcrossprod(B)+G
    P <- as.matrix(Matrix::bdiag(diag(ncol(X)), solve(K)))
    loss <- function(u) {
      eta <- drop(Z %*% u)
      sum(log1p(exp(eta))-z$y*eta)+sum(u*(P %*% u))/2
    }
    gradient <- function(u) drop(crossprod(Z, plogis(Z %*% u)-z$y)+P %*% u)
    mode <- optim(rep(0,ncol(Z)), loss, gradient, method="BFGS",
                  control=list(reltol=1e-13, maxit=500L))
    stopifnot(mode$convergence==0, max(abs(gradient(mode$par)))<1e-4)
    p <- drop(plogis(Z %*% mode$par))
    R <- chol(P+crossprod(Z,p*(1-p)*Z))

    # 每个设置使用同样四组独立标准正态数。按真实似然和先验校正提议。
    trial <- function(seed) {
      set.seed(seed)
      normals <- matrix(rnorm(40000L*ncol(Z)), ncol=40000L)
      u <- backsolve(R,normals)+mode$par
      eta <- Z %*% u
      logw <- colSums(normals^2-u*(P %*% u))/2-colSums(log1p(exp(eta))-z$y*eta)
      w <- exp(logw-max(logw))
      w <- w/sum(w)
      delta <- d[1,,drop=FALSE] %*% u[seq_len(ncol(X)),,drop=FALSE]
      pa <- plogis(eta+(1-is_a) %*% delta)
      pb <- plogis(eta-is_a %*% delta)
      contrast <- colMeans(pa-pb)*100
      i <- order(contrast)
      mass <- cumsum(w[i])
      quantile_at <- function(q) contrast[i[which(mass>=q)[1L]]]
      c(ess=1/sum(w*w), lo=quantile_at(.025), median=quantile_at(.5),
        hi=quantile_at(.975), pred_a=sum(colMeans(pa)*w)*100,
        pred_b=sum(colMeans(pb)*w)*100, fitted=sum(colMeans(plogis(eta))*w)*100)
    }
    t(sapply(20261226:20261229, trial))
  }
}

args <- commandArgs(trailingOnly=TRUE)
stopifnot(length(args)==1)
out <- file.path(args[1], "outputs")
if (!dir.create(out, showWarnings=FALSE, mode="0700")) stop("请指定尚无输出的实验目录。")
invisible(spatial_reading(file.path(args[1], "input.json"), out, prepare,
  meshes=c(3,7,12,20,30,40), ranges=c(1000,2500,5000),
  target="名词与动词并列形式基本相同（WALS 64A-1）的平均概率差",
  focal="并列与伴随同形（63A-2）", reference="并列与伴随异形（63A-1）",
  method_ids=c("phylogenetic-bm","posterior-completion"),
  catalogue=file.path(methods,"method_references.json"),
  method="固定谱系标准差为 1，采用原始分支因子与设计先验。每次 4 万个高斯提议，按重要性权重计算。"))
