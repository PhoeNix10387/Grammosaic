"""PSIS-LOO uses synthetic draws only; never fits INLA or reads research stores."""

import json
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError
from research_methods.models.binary.execution import RUNNER

from grammosaic.modeling.methods import relationship_runtime as source_binding
from grammosaic.modeling.methods.loo import LOOAvailability, SavedLOO, validate_loo_sample


def synthetic_loo():
    code = (
        r"""
source('__BINARY_R__/loo.R')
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
    value["looic"] += 1
    with pytest.raises(ValidationError, match="total"):
        SavedLOO.model_validate(value)


def test_old_results_uncomputed_and_nonfinite_pareto_is_unreliable():
    assert LOOAvailability().model_dump() == dict(status="uncomputed", result=None)
    value = synthetic_loo()
    value["pointwise"][0]["pareto_k"] = None
    value.update(bad_pareto_k_count=1, nonfinite_pareto_k_count=1, reliable=False)
    assert not SavedLOO.model_validate(value).reliable
    value["reliable"] = True
    with pytest.raises(ValidationError, match="reliability"):
        SavedLOO.model_validate(value)


def test_beta_bernoulli_analytic_leave_one_out_and_bad_tail():
    code = (
        r"""
source('__BINARY_R__/loo.R')
set.seed(73)
y <- c(1L,1L,1L,0L,0L,0L,0L,0L)
p <- rbeta(2000,1+sum(y),1+sum(1-y))
eta <- matrix(qlogis(p),2000,length(y))
data <- data.frame(language_object_key=as.character(seq_along(y)),y=y)
actual <- psis_language_loo(language_log_likelihood(eta,y),data,73L)
# Beta(1,1) prior: held-out predictive probability uses the other seven observations.
exact <- sum(ifelse(y==1,log((1+sum(y)-1)/(2+length(y)-1)),
  log((1+sum(1-y)-1)/(2+length(y)-1))))
stopifnot(abs(actual$elpd_loo-exact)<.15)
bad <- matrix(0,2000,1)
bad[,1] <- -seq_len(2000)/8
unstable <- suppressWarnings(psis_language_loo(bad,data[1,,drop=FALSE],73L))
stopifnot(!unstable$reliable,unstable$bad_pareto_k_count==1L)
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


def test_saved_loo_lifecycle_preserves_original_sample_sources_and_fact(tmp_path, monkeypatch):
    from research_methods import execution as storage

    from grammosaic.modeling.methods import additive_contracts as contracts
    from grammosaic.modeling.methods import additive_service as service
    from tests.fixtures.modeling.additive_saved import frozen

    directory, input_view, _, _ = frozen(tmp_path, monkeypatch, ("nominal",))
    original_runner = storage.run_r
    template = synthetic_loo()
    saved_loo = None

    def synthetic_runner(action, input_dir, output_dir, **kwargs):
        nonlocal saved_loo
        original_runner(action, input_dir, output_dir, **kwargs)
        if action != "fit":
            return
        contributions = json.loads((output_dir / "input-contributions.json").read_text())
        outcomes = {row["language_object_key"]: row["y"] for row in contributions}
        # Reuse actual loo-package pointwise calculations as synthetic executor output,
        # binding each fixture language explicitly; these are not fitted fixture results.
        points = []
        for index, (key, y) in enumerate(sorted(outcomes.items())):
            point = dict(template["pointwise"][index % len(template["pointwise"])])
            point.update(language_object_key=key, y=y)
            points.append(point)
        saved_loo = dict(template, observations=len(points), pointwise=points)
        for field in ("looic", "elpd_loo", "p_loo"):
            saved_loo[field] = sum(point[field] for point in points)
        result_path = output_dir / "result.json"
        raw = json.loads(result_path.read_text())
        raw["loo"] = saved_loo
        posterior_path = output_dir / "joint-posterior.json"
        posterior = json.loads(posterior_path.read_text())
        posterior["sampling_seed"] = saved_loo["seed"]
        storage.save(posterior_path, posterior)
        raw["joint_posterior"]["sha256"] = storage.digest(posterior_path)
        storage.save(result_path, raw)

    monkeypatch.setattr(storage, "run_r", synthetic_runner)
    result_directory = tmp_path / "result"
    result = service.fit_saved(directory, result_directory, expected_input_id=input_view.input_id)
    original_bytes = (result_directory / "result.json").read_bytes()
    reloaded = service.read_result_view(
        directory,
        result_directory,
        expected_input_id=input_view.input_id,
        expected_result_id=result.result_id,
    )
    assert reloaded == result
    assert reloaded.loo.status == "complete"
    summary = reloaded.loo.result
    assert summary.observations == input_view.sample.languages
    assert summary.source.input_id == input_view.input_id
    assert summary.source.result_id == result.result_id
    assert summary.source.pointer == "/loo"
    assert "pointwise" not in summary.model_dump()
    assert (
        service.read_location(directory, summary.source, result_directory=result_directory)["value"]
        == saved_loo
    )
    fact = next(fact for fact in reloaded.facts if fact.key == "loo")
    located = reloaded.model_dump(mode="json")
    for part in fact.pointer.lstrip("/").split("/"):
        located = located[part]
    assert fact.value == located == reloaded.loo.model_dump(mode="json")
    assert (result_directory / "result.json").read_bytes() == original_bytes
    wrong_binding = reloaded.model_dump(mode="json")
    wrong_binding["loo"]["result"]["source"]["result_id"] = "another-result"
    with pytest.raises(ValidationError, match="locator"):
        contracts.ResultView.model_validate(wrong_binding)


def test_attached_loo_keeps_core_identity_and_reads_exact_source(tmp_path, monkeypatch):
    from research_methods import execution as storage

    from grammosaic.modeling.methods import additive_service as service
    from grammosaic.modeling.methods.model_comparison import read_comparison_member
    from tests.fixtures.modeling.additive_saved import frozen

    actual_runner = storage.run_r
    directory, input_view, _, _ = frozen(tmp_path, monkeypatch, ("nominal",))
    result_directory = tmp_path / "result"
    initial = service.fit_saved(directory, result_directory, expected_input_id=input_view.input_id)
    assert initial.loo.status == "uncomputed"
    core = {
        name: (result_directory / name).read_bytes()
        for name in ("result.json", "manifest.json", "joint-posterior.json")
    }
    # Only the small PSIS calculation executes R, against synthetic saved draws.
    monkeypatch.setattr(storage, "run_r", actual_runner)
    value = service.calculate_loo(
        result_directory,
        expected_input_id=input_view.input_id,
        expected_result_id=initial.result_id,
    )
    assert value.draws == 2000 and value.seed == 20261021
    reloaded = service.read_result_view(
        directory,
        result_directory,
        expected_input_id=input_view.input_id,
        expected_result_id=initial.result_id,
    )
    assert reloaded.result_id == initial.result_id
    assert reloaded.loo.status == "complete"
    assert service.read_location(
        directory,
        reloaded.loo.result.source,
        result_directory=result_directory,
    )["value"] == value.model_dump(mode="json")
    assert all((result_directory / name).read_bytes() == data for name, data in core.items())
    with pytest.raises(ValueError, match="already saved"):
        service.calculate_loo(
            result_directory,
            expected_input_id=input_view.input_id,
            expected_result_id=initial.result_id,
        )

    def read_scores():
        return read_comparison_member(
            directory,
            result_directory,
            input_id=input_view.input_id,
            result_id=initial.result_id,
        ).result.loo

    assert read_scores() == value
    for path, error in (
        (result_directory / "joint-posterior.json", "Joint posterior hash differs"),
        (result_directory / "loo" / "loo.json", "Frozen artifact bytes changed"),
    ):
        data = path.read_bytes()
        path.write_bytes(data + b" ")
        with pytest.raises(ValueError, match=error):
            read_scores()
        path.write_bytes(data)
    request = result_directory / "loo" / "request.json"
    raw = json.loads(request.read_text())
    code = "research_methods/validation.R"
    assert raw["execution_code"][code] == storage.digest(source_binding.code_path(code))
    raw["result_id"] = "wrong-result"
    storage.save(request, raw)
    storage.seal(request.parent, "relationship-loo-v1")
    with pytest.raises(ValueError, match="source binding"):
        service.read_result(
            result_directory,
            expected_input_id=input_view.input_id,
            expected_result_id=initial.result_id,
        )
    with pytest.raises(ValueError, match="source binding"):
        read_scores()


@pytest.mark.parametrize("interrupted", [False, True])
def test_attached_loo_failure_keeps_fitted_result_readable(tmp_path, monkeypatch, interrupted):
    from grammosaic.modeling.methods import additive_service as service
    from tests.fixtures.modeling.additive_saved import frozen

    directory, input_view, _, _ = frozen(tmp_path, monkeypatch, ("nominal",))
    output = tmp_path / "result"
    result = service.fit_saved(directory, output, expected_input_id=input_view.input_id)
    error = (
        InterruptedError("stopped synthetic LOO")
        if interrupted
        else RuntimeError("synthetic LOO failure")
    )

    def fail(*args, **kwargs):
        raise error

    from research_methods import execution

    monkeypatch.setattr(execution, "run_r", fail)
    with pytest.raises(type(error), match=str(error)):
        service.calculate_loo(
            output, expected_input_id=input_view.input_id, expected_result_id=result.result_id
        )
    state = json.loads((output / "loo" / "state.json").read_text())
    assert state["status"] == ("stopped" if interrupted else "failed")
    assert state["error"] == str(error)
    assert (
        service.read_result_view(
            directory,
            output,
            expected_input_id=input_view.input_id,
            expected_result_id=result.result_id,
        )
        == result
    )


@pytest.mark.parametrize("initialization", ["directory", "request", "staged_state"])
def test_loo_initialization_is_unpublished_until_state_exists(
    tmp_path, monkeypatch, initialization
):
    from research_methods import execution as storage

    from grammosaic.modeling.methods import additive_service as service
    from tests.fixtures.modeling.additive_saved import frozen

    directory, input_view, _, _ = frozen(tmp_path, monkeypatch, ("nominal",))
    output = tmp_path / "result"
    initial = service.fit_saved(directory, output, expected_input_id=input_view.input_id)
    sidecar = output / "loo"
    sidecar.mkdir()
    if initialization in {"request", "staged_state"}:
        storage.save(
            sidecar / "request.json",
            dict(input_id=input_view.input_id, result_id=initial.result_id),
        )
    if initialization == "staged_state":
        (sidecar / "state.json.tmp").write_text('{"status": "run')
    monkeypatch.setattr(storage, "run_r", lambda *a, **k: pytest.fail("reads cannot calculate"))
    assert (
        service.read_result_view(
            directory,
            output,
            expected_input_id=input_view.input_id,
            expected_result_id=initial.result_id,
        )
        == initial
    )
    # Once state is published, unexpected data must still fail loudly.
    (sidecar / "state.json").write_text('{"status": "run')
    with pytest.raises(json.JSONDecodeError):
        service.read_result(
            directory=output,
            expected_input_id=input_view.input_id,
            expected_result_id=initial.result_id,
        )
