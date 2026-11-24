"""Check frozen contribution averaging without fitting or sampling."""

import subprocess
from pathlib import Path

from research_methods.models.binary.execution import RUNNER


def test_predictor_averaging_with_namespace_only_sparse_matrix():
    code = (
        r"""
stopifnot(requireNamespace('Matrix', quietly=TRUE), !'package:Matrix' %in% search())
source('__BINARY_R__/../../../dependence/components.R')
source('__BINARY_R__/language_projection.R')
data <- data.frame(language_object_key=c('b','a','b'),
  weight=c(.5,1,.5), y=c(1,0,1))
projection <- language_projection(data)
x <- matrix(c(2,10,6,4,20,8), nrow=2, byrow=TRUE)
stopifnot(inherits(projection$W, 'dgCMatrix'),
  inherits(projection$W %*% t(x), 'dgeMatrix'))
expected <- matrix(c(4,10,4,6,20,6), nrow=2, byrow=TRUE)
actual <- language_average_predictors(x, projection)
stopifnot(is.matrix(actual), identical(actual, expected))
components <- list(fixed=x, phylogeny=2*x, spatial=-x)
averaged <- lapply(components, language_average_predictors, projection=projection)
stopifnot(identical(averaged$fixed, expected),
  identical(averaged$phylogeny, 2*expected), identical(averaged$spatial, -expected),
  identical(language_average_predictors(Reduce('+',components),projection),
    Reduce('+',averaged)),
  identical(language_average_predictors(x[1,,drop=FALSE],projection),
    expected[1,,drop=FALSE]))
single <- language_projection(data.frame(language_object_key='a',weight=1,y=0))
stopifnot(identical(language_average_predictors(matrix(3,1,1),single),matrix(3,1,1)))
"""
    ).replace("__BINARY_R__", str(RUNNER.parent))
    completed = subprocess.run(
        ["Rscript", "--vanilla", "-"],
        input=code,
        text=True,
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
