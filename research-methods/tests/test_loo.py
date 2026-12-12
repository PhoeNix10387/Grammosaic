"""PSIS-LOO uses synthetic draws only; never fits INLA or reads research stores."""

import json
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from research_methods.models.binary.execution import RUNNER
from research_methods.models.binary.loo import SavedLOO, read_saved_loo, validate_loo_sample


def synthetic_loo():
    code = (
        r"""
source('__BINARY_R__/loo.R')
stopifnot(identical(.unreliable_pareto_k(c(.69,.7,.71,NA,Inf), .7),
                    c(FALSE,TRUE,TRUE,TRUE,TRUE)))
set.seed(12)
eta <- matrix(rnorm(4000,.2,.15),2000,2)
data <- data.frame(language_object_key=c('a','b'),y=c(0L,1L))
log_lik <- language_log_likelihood(eta,data$y)
stopifnot(max(abs(log_lik-cbind(dbinom(0,1,plogis(eta[,1]),log=TRUE),
  dbinom(1,1,plogis(eta[,2]),log=TRUE)))) < 1e-12)
stopifnot(all(is.finite(language_log_likelihood(matrix(c(-1000,1000),1),c(1,0)))))
actual <- psis_language_loo(log_lik,data,12L)
expected <- loo::loo(log_lik,r_eff=1,cores=1)
stopifnot(isTRUE(all.equal(actual$looic,unname(expected$estimates['looic','Estimate']))),
  isTRUE(all.equal(actual$pointwise[[2]]$pareto_k,as.numeric(loo::pareto_k_values(expected)[2]))))
cat(jsonlite::toJSON(actual,auto_unbox=TRUE,null='null',na='null',digits=16))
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
    return json.loads(completed.stdout)


def test_actual_loo_package_and_saved_language_binding():
    value = synthetic_loo()
    parsed = SavedLOO.model_validate(value)
    assert parsed.observations == 2 and parsed.draws == 2000
    assert parsed.reliable and parsed.bad_pareto_k_count == 0
    rows = [
        dict(language_object_key="b", y=1),
        dict(language_object_key="a", y=0),
        dict(language_object_key="b", y=1),
    ]
    validate_loo_sample(parsed, rows)
    with pytest.raises(ValueError, match="identities"):
        validate_loo_sample(parsed, [dict(language_object_key="a", y=1)])
    value["pointwise"][0]["pareto_k"] = value["pareto_k_threshold"]
    with pytest.raises(ValidationError, match="reliability"):
        SavedLOO.model_validate(value)
    value.update(bad_pareto_k_count=1, reliable=False)
    assert not SavedLOO.model_validate(value).reliable
    value["looic"] += 1
    with pytest.raises(ValidationError, match="total"):
        SavedLOO.model_validate(value)


def test_read_saved_material_checks_sampling_and_observations(tmp_path):
    value = synthetic_loo()
    path = tmp_path / "loo.json"
    path.write_text(json.dumps(value))
    rows = [dict(language_object_key="a", y=0), dict(language_object_key="b", y=1)]
    assert read_saved_loo(path, contributions=rows, draws=2000, seed=12).observations == 2
    with pytest.raises(ValueError, match="sampling"):
        read_saved_loo(path, contributions=rows, draws=1000, seed=12)


def test_runner_uses_explicit_saved_draws_without_fit(tmp_path):
    import numpy as np

    from research_methods import execution
    from research_methods.models.binary.loo import run_saved_loo

    directory, output = tmp_path / "result", tmp_path / "loo"
    directory.mkdir()
    output.mkdir()
    eta = np.random.default_rng(12).normal(0.2, 0.15, (2000, 2))
    execution.save(
        directory / "joint.json",
        dict(
            input_id="input",
            language_keys=["a", "b"],
            observed_y=[0, 1],
            linear_predictors=eta.tolist(),
            sampling_seed=12,
        ),
    )
    binding = dict(file="joint.json", sha256=execution.digest(directory / "joint.json"))
    execution.save(directory / "result.json", dict(input_id="input", joint_posterior=binding))
    manifest = execution.seal(directory, "test-synthetic-result")
    execution.save(
        output / "request.json",
        dict(input_id="input", result_id=manifest["id"], joint_posterior=binding),
    )
    run_saved_loo(directory, output)
    value = read_saved_loo(
        output / "loo.json",
        contributions=[dict(language_object_key="a", y=0), dict(language_object_key="b", y=1)],
        draws=2000,
        seed=12,
    )
    assert value.observations == 2
    assert not (directory / "fit.rds").exists()
