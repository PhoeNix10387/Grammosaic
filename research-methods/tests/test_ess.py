"""Restricted Bernoulli information diagnostic; no application runner."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src/research_methods/bernoulli"


def test_working_information_contrasts_constraints_and_degenerate_cases():
    code = r"""
source('conditional_information.R')
X <- cbind(1,c(-1.5,-.5,.5,1.5)); p <- rep(.5,4); target <- c(0,1)
base <- local_ess(X,p,diag(4),list(target,-target,3*target))
stopifnot(max(abs(vapply(base$estimates,function(x)x$ess,numeric(1))-4))<1e-12)
rotation <- matrix(c(1,.2,0,2),2)
rotated <- local_ess(X%*%rotation,p,diag(4),list(as.numeric(t(rotation)%*%target)))
stopifnot(abs(base$estimates[[1]]$variance_dep-rotated$estimates[[1]]$variance_dep)<1e-12)
correlated <- local_ess(X,p,.8*matrix(1,4,4)+.2*diag(4),list(target,c(1,0)))
stopifnot(correlated$estimates[[1]]$ess>4, correlated$estimates[[2]]$ess<4)
rank_error <- tryCatch(local_ess(matrix(1,2,2),rep(.5,2),diag(2),list(target)),
  ess_unavailable=function(e)e$code)
stopifnot(rank_error %in% c('fixed_information_ill_conditioned','fixed_design_rank_deficient'))
extreme <- tryCatch(local_ess(X,c(0,.5,.5,.5),diag(4),list(target)),
  ess_unavailable=function(e)e$code)
stopifnot(extreme=='extreme_probability')
bad_shape <- tryCatch(local_ess(X,p,rep(1,4),list(target)),ess_unavailable=function(e)e$code)
stopifnot(bad_shape=='matrix_dimension_mismatch')
invalid <- tryCatch(local_ess(X,p,-diag(4),list(target)),ess_unavailable=function(e)e$code)
stopifnot(invalid=='invalid_latent_covariance')
zero <- local_ess(X,p,diag(4),list(c(0,0)))$estimates[[1]]
stopifnot(zero$status=='unavailable',is.null(zero$ess))
spatial <- projected_constrained_covariance(Matrix::Diagonal(3),Matrix::Diagonal(3),matrix(1,1,3))
stopifnot(max(abs(spatial$C-(diag(3)-matrix(1/3,3,3))))<1e-12)
"""
    completed = subprocess.run(
        ["Rscript", "--vanilla", "-"], input=code, text=True, cwd=ROOT, capture_output=True
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
