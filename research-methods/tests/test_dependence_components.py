"""The same source keys may support reordered rows and several observations per object."""

import shutil
import subprocess
from pathlib import Path

import pytest

from research_methods import dependence


@pytest.mark.skipif(not shutil.which("Rscript"), reason="requires R")
def test_observation_keys_and_sparse_projection():
    script = """
    source(commandArgs(TRUE)[1])
    B <- Matrix::Matrix(diag(2), sparse=TRUE)
    A <- align_observations(B, c("a","b"), c("b","a","b"))
    stopifnot(all(as.matrix(A)==diag(2)[c(2,1,2),]),
      inherits(try(align_observations(B,c("a","b"),"c"),silent=TRUE),"try-error"),
      inherits(try(align_observations(B,c("a","a"),"a"),silent=TRUE),"try-error"))
    projection <- observation_projection(c("b","a","b"), c(.25,1,.75))
    stopifnot(identical(projection$keys,c("a","b")),
      all(as.numeric(projection$W %*% c(2,6,10))==c(6,8)))
    """
    components = Path(dependence.__file__).with_name("components.R")
    subprocess.run(
        ["Rscript", "--vanilla", "-e", script, str(components)],
        check=True,
    )


@pytest.mark.skipif(not shutil.which("Rscript"), reason="requires R-INLA")
def test_spherical_diagnostic_uses_keyed_points_and_conditional_scales():
    script = """
    source(commandArgs(TRUE)[1])
    g <- spherical_spde(c("west","east","repeat"),rep(0,3),c(180,-179,180),
                        3,1000,.5,1,.05,"language")
    selected <- rbind(c("repeat","west"), c("east","west"))
    a <- spherical_diagnostics(g,1000,1,selected)
    b <- spherical_diagnostics(g,1000,2)
    swapped <- g
    swapped$A <- g$A[c(2,1,3),]
    stopifnot(inherits(try(spherical_diagnostics(swapped,1000,1),silent=TRUE),"try-error"))
    rownames(swapped$A) <- g$row_keys
    stopifnot(inherits(try(spherical_diagnostics(swapped,1000,1),silent=TRUE),"try-error"))
    stopifnot(a$point_role=="language",a$nodes==ncol(g$A),
              identical(a$pairs$from,selected[,1]),
              abs(a$pairs$distance_km[2]-6371.0088*pi/180)<1e-9,
              a$pairs$distance_km[1]==0,abs(a$pairs$correlation[1]-1)<1e-10,
              nrow(b$pairs)==3,abs(b$pairs$correlation[1]-a$pairs$correlation[2])<1e-10,
              max(abs(b$sites$variance-4*a$sites$variance))<1e-10,
              inherits(try(spherical_diagnostics(g,0,1),silent=TRUE),"try-error"),
              inherits(try(spherical_diagnostics(g,1,1,cbind("east","?")),silent=TRUE),"try-error"))
    """
    components = Path(dependence.__file__).with_name("components.R")
    subprocess.run(["Rscript", "--vanilla", "-e", script, str(components)], check=True)
