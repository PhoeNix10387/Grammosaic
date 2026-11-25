"""Synthetic family deviation geometry and explicit specification checks."""

import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError
from research_methods.models.binary.execution import RUNNER

from grammosaic.modeling.methods.additive_contracts import Specification
from tests.fixtures.modeling.additive import fixture


def test_explicit_focal_and_pc_priors():
    spec = fixture()[2].model_dump(mode="json")
    config = dict(
        intercept_prior=dict(sigma=1, probability=0.05),
        coefficient=dict(focal_variable_id="X1", prior=dict(sigma=1, probability=0.05)),
    )
    spec["family_heterogeneity"] = config
    assert (
        Specification.model_validate(spec).family_heterogeneity.coefficient.focal_variable_id
        == "X1"
    )
    config["coefficient"]["focal_variable_id"] = "missing"
    with pytest.raises(ValidationError, match="specified X"):
        Specification.model_validate(spec)


def test_family_global_category_geometry_and_language_average():
    root = Path(__file__).resolve().parents[2]
    script = (
        """
    library(Matrix)
    source("__BINARY_R__/../../../dependence/components.R")
    source("__BINARY_R__/language_projection.R")
    source("__BINARY_R__/family_heterogeneity.R")
    K <- 3L
    mapping <- lapply(seq_len(K),function(i) list(code_id=letters[i],parameter=paste0("u",i)))
    p <- list(data=data.frame(family_root=c("a","a","b","b"),
      language_object_key=c("l1","l1","l2","l3"),weight=c(.5,.5,1,1),y=c(1,1,0,1)),
      design=Matrix(cbind(1,rbind(c(1,0,0),c(0,1,0),c(0,0,1),c(1,0,0))),sparse=TRUE),
      metadata=list(specification=list(family_heterogeneity=list(intercept_prior=list(sigma=1,probability=.05),
        coefficient=list(focal_variable_id="x",prior=list(sigma=1,probability=.05)))),
        design=list(columns=c("alpha","u1","u2","u3")),
        terms=list(list(variable_id="x",kind="ordinal",index_variable_mapping=mapping))))
    d <- family_design(p)
    stopifnot(max(abs(d$H %*% t(d$H) - (diag(K)-matrix(1/K,K,K))/2))<1e-12)
    stopifnot(max(abs(colSums(d$H)))<1e-12,ncol(d$D)==4L)
    summarized <- family_summary(d,NULL,p,list(),function(...) list())
    stopifnot(summarized$support[[1]]$languages==1L,
      summarized$support[[1]]$category_languages$a==1L,
      summarized$support[[1]]$category_languages$b==1L,
      summarized$support[[1]]$category_support$a==.5,
      summarized$support[[1]]$category_support$b==.5,
      summarized$support[[1]]$category_support$c==0,
      is.null(summarized$contrasts),is.null(summarized$differences))
    block <- family_stack(p)
    stopifnot(nrow(block$A[[2]])==3L,
      max(abs(as.numeric(block$A[[2]][1,1:2])-colMeans(d$H[1:2,,drop=FALSE])))<1e-12)
    """
    ).replace("__BINARY_R__", str(RUNNER.parent))
    subprocess.run(["Rscript", "-e", script], cwd=root, check=True, capture_output=True, text=True)


@pytest.mark.parametrize("kind", ["continuous", "ordinal"])
def test_serialized_family_summary_matches_contract(tmp_path, kind):
    import json

    from grammosaic.modeling.methods.additive_contracts import FamilyResult

    script = (
        r"""
    library(Matrix)
    source("__BINARY_R__/../../../dependence/components.R")
    source("__BINARY_R__/family_heterogeneity.R")
    args <- commandArgs(TRUE)
    kind <- args[1]
    continuous <- kind=="continuous"
    mapping <- lapply(1:3,function(i) list(code_id=letters[i],parameter=paste0("u",i)))
    term <- if(continuous) list(variable_id="x",kind=kind,parameter="slope",
      resolved_scale=list(amount=2,reference=10)) else
      list(variable_id="x",kind=kind,index_variable_mapping=mapping)
    prepared <- list(data=data.frame(family_root=rep("a",3),
      language_object_key=letters[1:3],weight=rep(1,3)),
      design=Matrix(if(continuous) cbind(1,c(-1,0,1)) else cbind(1,diag(3))),
      metadata=list(specification=list(family_heterogeneity=list(intercept_prior=list(sigma=1,probability=.05),
        coefficient=list(focal_variable_id="x",prior=list(sigma=1,probability=.05)))),
        design=list(columns=if(continuous) c("alpha","slope") else c("alpha",paste0("u",1:3))),
        terms=list(term)))
    d <- family_design(prepared)
    posterior <- list(eta=matrix(0,10,3),family_coefficients=list(
      intercept=matrix(seq_len(10)/10,10,1),
      coefficient=matrix(seq_len(10*ncol(d$D))/10,10,ncol(d$D))),
      category_coefficients=list(u1=rep(-1,10),u2=rep(0,10),u3=rep(1,10)),
      continuous_coefficients=list(slope=rep(.5,10)))
    summary <- function(...) list(mean=1,sd=.1,q025=.8,median=1,q975=1.2)
    value <- family_summary(d,posterior,prepared,list(),summary)
    jsonlite::write_json(value,args[2],auto_unbox=TRUE,null="null",na="null",digits=16)
    """
    ).replace("__BINARY_R__", str(RUNNER.parent))
    target = tmp_path / "summary.json"
    subprocess.run(
        ["Rscript", "-e", script, kind, str(target)],
        check=True,
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
    )
    parsed = FamilyResult.model_validate(json.loads(target.read_text()))
    assert len(parsed.support) == 1
    assert parsed.kind == ("continuous" if kind == "continuous" else "categorical")
    assert "contrasts" not in parsed.model_dump()
    assert "differences" not in parsed.model_dump()
    assert parsed.support[0].category_support == (
        None if kind == "continuous" else {"a": 1, "b": 1, "c": 1}
    )


def test_positive_precision_marginal_transform_avoids_numerical_domain_step(tmp_path):
    root = Path(__file__).resolve().parents[2]
    runner = RUNNER.read_text()
    helper = runner[runner.index("summary_marginal <-") : runner.index("\ncontrasts <-")]
    script = (
        helper
        + r"""
    theta <- seq(-4,20,length.out=1001)
    internal <- cbind(theta,stats::dnorm(theta,mean=10,sd=3))
    sigma <- summary_marginal(internal,function(v) exp(-v/2))
    expected_sigma <- exp(-INLA::inla.qmarginal(c(.975,.5,.025),internal)/2)
    stopifnot(all(is.finite(unlist(sigma))),sigma$sd>0,
      max(abs(unlist(sigma[c("q025","median","q975")])-expected_sigma))<1e-10)
    x <- seq(1e-12,1e-6,length.out=1001)
    m <- cbind(x,stats::dgamma(x,shape=5,rate=2e7))
    result <- summary_marginal(m,function(v) 1/sqrt(v))
    expected <- 1/sqrt(INLA::inla.qmarginal(c(.975,.5,.025),m))
    stopifnot(all(is.finite(unlist(result))),result$sd>0,
      max(abs(unlist(result[c("q025","median","q975")])-expected))<1e-10)
    for(transform in list(identity,exp,sqrt,function(v) v*6371.0088)) {
      result <- summary_marginal(m,transform)
      expected <- transform(INLA::inla.qmarginal(c(.025,.5,.975),m))
      stopifnot(max(abs(unlist(result[c("q025","median","q975")])-expected))<1e-10)
    }
    """
    )
    subprocess.run(["Rscript", "-e", script], cwd=root, check=True, capture_output=True, text=True)
