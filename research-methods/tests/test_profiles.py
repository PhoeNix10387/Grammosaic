"""Reuse a saved design, jointly sampled effects and the original response scale."""

import subprocess
from pathlib import Path

import pytest

from research_methods.diagnostics import inclusion_outcomes
from research_methods.models import bayesian_regression as br


def test_inclusion_uses_explicit_frame_and_resolved_prior(tmp_path):
    import json

    frame = {"x": 1, "y": 0, "z": 1}
    inclusion = inclusion_outcomes(frame, ["y"])
    with pytest.raises(ValueError):
        inclusion_outcomes(frame, ["outside"])
    slope = br.GaussianPrior(center=0.2, sd=2)
    x = br.ContinuousTerm(
        variable_id="event",
        unit="indicator",
        prior=slope,
        scale=br.NaturalScale(reference=0, amount=1, unit="indicator"),
    )
    path = br.freeze_regression_input(
        tmp_path / "inclusion.json",
        rows=[dict(language_object_key=k, values={"event": y}) for k, y in frame.items()],
        outcome=br.BernoulliLogit(variable_id="inclusion", codes={"no": 0, "yes": 1}),
        outcomes={k: "yes" if y else "no" for k, y in inclusion.items()},
        terms=[x],
        intercept_prior=br.GaussianPrior(center=-1, sd=1),
    )
    d = json.loads(path.read_text())
    assert d["design"]["prior_mean"] == [-1, 0.2]
    assert d["design"]["prior_covariance"] == [[1, 0], [0, 4]]
    assert dict(zip(d["design"]["language_keys"], d["y"], strict=True)) == inclusion
    assert d["design"]["language_matrix"] == [[1, 1], [1, 0], [1, 1]]


def test_deviations_profiles_and_category_comparisons_on_saved_draws(tmp_path):
    prior = br.GaussianPrior(center=0, sd=1)
    x = br.ContinuousTerm(
        variable_id="exposure",
        unit="years",
        prior=prior,
        scale=br.NaturalScale(reference=3, amount=2, unit="years"),
    )
    c = br.IndexTerm(
        variable_id="group",
        kind="nominal",
        levels=[{"code_id": k} for k in "AB"],
        prior={"pairwise_sd": 1},
    )
    full = dict(language_keys=[f"L{i}" for i in range(6)])
    keys = full["language_keys"]
    files = []
    for split, roots in [(None, None), ("exposure", 3), ("exposure", 1), ("group", 3)]:
        path = tmp_path / f"test-{len(files)}.json"
        files.append(
            br.freeze_regression_input(
                path,
                rows=[
                    dict(
                        language_object_key=k,
                        society_object_key=s,
                        values={"group": "AB"[i % 2], "exposure": i + int(s)},
                    )
                    for i, k in enumerate(keys)
                    for s in "01"
                ],
                contribution_weights={(k, s): 1 + 2 * int(s) for k in keys for s in "01"},
                outcome=br.BernoulliLogit(variable_id="y", codes={"no": 0, "yes": 1}),
                outcomes={k: "yes" if i % 2 else "no" for i, k in enumerate(keys)},
                terms=[x, c],
                intercept_prior=prior,
                family_roots={k: str(i // roots) for i, k in enumerate(keys)} if roots else None,
                decomposition=br.FamilyDecomposition(
                    focal_variable_id=split,
                    between_prior=prior
                    if split == "exposure"
                    else br.CenteredIndexPrior(pairwise_sd=1),
                )
                if split
                else None,
            )
        )
    program = r"""
args <- commandArgs(TRUE)
source('dependence/components.R')
source('models/bayesian_regression/regression_input.R')
source('models/bayesian_regression/prior.R')
z <- read_regression_input(args[1])
stopifnot(max(abs(z$X[,"beta:exposure"]-((0:5)+.75-3)/2))<1e-12)
a <- regression_profile(z,"group","A")
b <- regression_profile(z,"group","B")
x <- regression_profile(z,"exposure",7)
stopifnot(all(x[,"beta:exposure"]==2),all(a[,"u:group[1]"]==1),all(b[,"u:group[2]"]==1))
draws <- regression_prior_draws(z,100,12)
out <- regression_responses(draws, list(A=a,B=b,current=NULL,X=x),reference="B")
raw <- function(p) rowMeans(plogis(draws$beta%*%t(p)))
stopifnot(max(abs(raw(a)-out$standardized_draws[,"A","yes"]))<1e-12,
  abs(median(raw(a)-raw(b))-out$differences$median[1])<1e-12)
expect_error <- function(x) inherits(try(x,silent=TRUE),"try-error")
stopifnot(expect_error(regression_profile(z,"group","C")))
bad <- draws;bad$beta <- bad$beta[,ncol(bad$beta):1]
stopifnot(expect_error(regression_profile_eta(bad,a)))
z <- read_regression_input(args[2])
draws <- regression_prior_draws(z,100,123)
for(l in c("within","between")){
  prof <- regression_profile(z,"exposure",2,l)
  col <- if(l=="within") "beta:exposure" else "beta_between:exposure"
  stopifnot(all(prof[,col]==1),all(prof[,colnames(prof)!=col]==z$X[,colnames(prof)!=col]))
  stopifnot(max(abs(regression_profile_eta(draws,prof)-draws$beta%*%t(prof)))<1e-12)
}
stopifnot(expect_error(regression_profile(z,"exposure",2)))
z <- read_regression_input(args[3])
stopifnot(expect_error(regression_profile(z,"exposure",2,"within")))
z <- read_regression_input(args[4])
stopifnot(expect_error(regression_profile(z,"group","A","within")))
"""
    done = subprocess.run(
        ["Rscript", "--vanilla", "-", *files],
        text=True,
        input=program,
        cwd=Path(__file__).resolve().parents[1] / "src/research_methods",
        capture_output=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr
