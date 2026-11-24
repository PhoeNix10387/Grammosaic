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
