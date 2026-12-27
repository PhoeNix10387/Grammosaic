"""Pointwise re-use and the three response densities on named joint draws."""

import json
import subprocess
from pathlib import Path

import pytest

from research_methods.evaluation import PredictionTask, Scores

TASK = PredictionTask("event", "coded", "language", "leave_one_out", "frame")


def test_loo_never_relabels_named_likelihoods_or_relative_efficiencies():
    script = r"""
source("validation.R")
set.seed(77)
ll <- cbind(a=rnorm(500,-.1,.05), b=rnorm(500,-5,.2), c=rnorm(500,-.7,.02))
keys <- colnames(ll)
eff <- c(a=.4,b=.8,c=1)
swapped <- c("b","a","c")
bad <- function(x) inherits(try(x,silent=TRUE),"try-error")
stopifnot(bad(psis_loo(ll,swapped,r_eff=1)),
          bad(psis_loo(ll,keys,r_eff=eff[swapped])),
          bad(psis_loo(ll,keys,r_eff=c(a=.8))),
          bad(psis_loo(ll,keys,r_eff=unname(eff[-1]))),
          bad(psis_loo(ll,keys,r_eff=matrix(eff))),
          bad(psis_loo(ll,keys,r_eff=c(1,0,1))),
          bad(psis_loo(ll,keys,r_eff=c(1,Inf,1))))
for (invalid in list(c("a","a","c"), c("a"," ","c"), c("a",NA,"c"),
                     c(1,1+1e-15,2), c(1,Inf,2))) {
  stopifnot(bad(psis_loo(unname(ll),invalid,r_eff=1)))
}
obs <- c(c=3,b=2,a=1)
stopifnot(bad(loo_scores(ll,c(a=1,b=2,c=Inf),"unit",r_eff=1)),
          bad(loo_scores(ll,c(a="1",b="2",c=" "),"unit",r_eff=1)),
          bad(loo_scores(ll,obs,"unit",r_eff=eff[swapped])))
ref <- loo::loo(ll,r_eff=unname(eff),cores=1)
direct <- psis_loo(unname(ll),keys,r_eff=eff)
stopifnot(isTRUE(all.equal(ref$pointwise,direct$pointwise)))
saved <- loo_scores(ll[,swapped],obs,"unit",r_eff=eff[swapped])
for (i in seq_along(swapped)) {
  key <- swapped[i]
  point <- saved$pointwise[[i]]
  stopifnot(identical(point$observation_key,key), identical(point$y,obs[[key]]),
            identical(point$r_eff,eff[[key]]),
            isTRUE(all.equal(point$elpd_loo,unname(ref$pointwise[key,"elpd_loo"]))),
            isTRUE(all.equal(point$psis_ess,unname(loo::psis_n_eff_values(ref)[match(key,keys)]))))
}
"""
    subprocess.run(
        ["Rscript", "--vanilla", "-"],
        input=script,
        text=True,
        cwd=Path(__file__).resolve().parents[1] / "src/research_methods",
        check=True,
    )


def test_real_loo_saved_axes_and_distributions_without_refit(tmp_path):
    prompt = r"""
source("validation.R")
source("models/bayesian_regression/regression_input.R")
set.seed(12)
m <- matrix(rnorm(4000,.2,.15),2000,2,dimnames=list(NULL,c("a","b")))
draws <- structure(list(eta=m,observation=c(a=0,b=1),language_keys=c("a","b"),
    outcome=list(family="bernoulli"),origin="posterior"),class="regression_joint_draws")
log_lik <- regression_log_likelihood(draws)
stopifnot(max(abs(log_lik-cbind(dbinom(0,1,plogis(m[,1]),log=TRUE),
  dbinom(1,1,plogis(m[,2]),log=TRUE)))) < 1e-12)
actual <- loo_scores(log_lik,rev(draws$observation),"language",r_eff=1)
expected <- loo::loo(log_lik,r_eff=1,cores=1)
stopifnot(isTRUE(all.equal(actual$looic,unname(expected$estimates['looic','Estimate']))),
  isTRUE(all.equal(actual$pointwise[[2]]$pareto_k,as.numeric(loo::pareto_k_values(expected)[2]))))
bad <- function(x) inherits(try(x,silent=TRUE),"try-error")
stopifnot(bad(loo_scores(log_lik,c(a=0,c=1),"language",r_eff=1)))
draws$origin <- "prior"; stopifnot(bad(regression_log_likelihood(draws)))
draws$origin <- "posterior"; draws$eta <- m[,2:1]
stopifnot(bad(regression_log_likelihood(draws)))
draws$eta <- m;draws$eta[1,] <- c(1000,-1000)
stopifnot(max(abs(regression_log_likelihood(draws)[1,]+1000))<1e-9)
draws$outcome$family <- "gaussian";draws$sigma <- seq(1.2,2,length.out=nrow(m))
g <- regression_log_likelihood(draws)
stopifnot(max(abs(g[,2]-dnorm(1,draws$eta[,2],draws$sigma,log=TRUE)))<1e-9)
draws$outcome <- list(family="ordinal",levels=c("x","y","z"))
draws$thresholds <- cbind(rep(-1,nrow(m)),rep(.5,nrow(m)))
draws$observation <- c(a=1,b=2)
o <- regression_log_likelihood(draws)
stopifnot(all(is.finite(o)),
  max(abs(o[-1,2]-log(plogis(.5-m[-1,2])-plogis(-1-m[-1,2]))))<1e-10)
cat(jsonlite::toJSON(actual,auto_unbox=TRUE,null='null',na='null',digits=16))
"""
    completed = subprocess.run(
        ["Rscript", "--vanilla", "-"],
        input=prompt,
        text=True,
        cwd=Path(__file__).resolve().parents[1] / "src/research_methods",
        capture_output=True,
    )
    assert completed.returncode == 0, completed.stderr
    saved = tmp_path / "scores.json"
    saved.write_text(completed.stdout)
    scores = Scores.from_loo(json.loads(saved.read_text()), task=TASK)
    assert {k: r["y"] for k, r in scores.index().items()} == {"a": 0, "b": 1}
    assert all(p["psis_ess"] > 0 for p in scores.points)
    with pytest.raises(ValueError, match="unit"):
        Scores.from_loo({**json.loads(saved.read_text()), "observation_unit": "society"}, task=TASK)


def test_missing_and_boundary_diagnostics_remain_visible():
    result = {
        "pareto_k_threshold": 0.7,
        "pointwise": [
            {"observation_key": i, "elpd_loo": -1.0, "y": 0, "pareto_k": k}
            for i, k in enumerate([0.69, 0.7, 0.71, None, float("inf")])
        ],
    }
    scores = Scores.from_loo(result, task=TASK)
    assert [r["diagnostic"] for r in scores.points] == [
        "within_threshold",
        "unstable",
        "unstable",
        "diagnostic_unavailable",
        "diagnostic_unavailable",
    ]
