import subprocess
from pathlib import Path

import numpy as np
import pytest

from research_methods import predictive


@pytest.mark.parametrize(
    ("observations", "replicas", "statistic"),
    [
        ([1, 0], [[0, 0], [1, 1]], np.mean),
        ([0.2, -1.5], [[1.2, -0.2], [0.5, -1.4]], np.std),
        (["low", "high"], [["low", "mid"], ["high", "high"]], lambda v: np.mean(v == "high")),
    ],
)
def test_check_replications_uses_observed_keys(observations, replicas, statistic):
    observed = dict(zip(["b", "a"], observations, strict=True))
    result = predictive.check_replications(observed, np.flip(replicas, 1), ["a", "b"], statistic)
    assert result["observed"] == statistic(np.array(observations))
    assert np.allclose(result["draws"], [statistic(np.array(row)) for row in replicas])
    # An order-sensitive statistic also detects accidental positional alignment.
    first = predictive.check_replications(
        observed, np.flip(replicas, 1), ["a", "b"], lambda row: float(row[0] == observations[0])
    )
    assert first["draws"] == tuple(float(row[0] == observations[0]) for row in replicas)


def test_psis_loo_matches_reference_for_continuous_and_ordered_outcomes():
    script = """
    source(commandArgs(TRUE)[1])
    set.seed(8)
    chains <- rep(1:2, each=500)
    eta <- matrix(rnorm(3000, sd=.12), 1000, 3)
    keys <- c("c","a","b")
    gaussian <- dnorm(sweep(eta, 2, c(.22,-.45,.67)), log=TRUE)
    ordinal <- cbind(plogis(-1-eta[,1]), plogis(1-eta[,2])-plogis(-1-eta[,2]),
                     plogis(eta[,3]-1))
    for (ll in list(gaussian, log(ordinal))) {
      actual <- psis_loo(ll, keys, chain_id=chains)
      ref <- loo::loo(ll, r_eff=loo::relative_eff(exp(ll), chain_id=chains))
      stopifnot(isTRUE(all.equal(unname(actual$estimates),unname(ref$estimates))),
                identical(rownames(actual$pointwise), keys))
    }
    """
    path = Path(predictive.__file__).with_name("validation.R")
    subprocess.run(["Rscript", "--vanilla", "-", str(path)], input=script, text=True, check=True)
