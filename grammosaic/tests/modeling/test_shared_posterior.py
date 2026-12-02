"""Synthetic checks for the one saved relationship posterior material."""

import copy

import numpy as np
import pytest
from research_methods import execution as storage
from research_methods.models.binary.execution import RUNNER
from research_methods.models.binary.posterior import (
    PosteriorBinding,
    posterior_probability_draws,
    read_shared_posterior,
    standardization_joint_draws,
)

from grammosaic.modeling.methods import relationship_runtime as source_binding


@pytest.fixture
def material(tmp_path):
    rows = [dict(language_object_key="a", y=1), dict(language_object_key="b", y=0)]
    value = dict(
        version="relationship-joint-posterior-v1",
        input_id="input",
        observation_model="language-mean-linear-predictor-v1",
        language_keys=["a", "b"],
        observed_y=[1, 0],
        draws=2000,
        sampling_seed=20261021,
        linear_predictors=[[i / 2000, -i / 2000] for i in range(2000)],
        hyperparameter_draws=dict(names=["sigma"], values=[[1.0]] * 2000),
        sampling=dict(method="INLA_joint_configuration_posterior", predictor_block="APredictor"),
        component_coverage=["fixed", "phylogeny", "spatial"],
        runtime=dict(r="synthetic"),
    )
    storage.save(tmp_path / "joint-posterior.json", value)
    binding = PosteriorBinding(
        file="joint-posterior.json", sha256=storage.digest(tmp_path / "joint-posterior.json")
    )
    return tmp_path, rows, value, binding


def test_all_saved_draws_preserve_language_identity_and_sampling_seed(material):
    directory, rows, value, binding = material
    saved = read_shared_posterior(directory, input_id="input", binding=binding, contributions=rows)
    rows = [rows[1], rows[0], rows[1]]
    first = posterior_probability_draws(
        saved, contributions=rows, seed=5, result_id="result", binding=binding
    )
    second = posterior_probability_draws(
        saved, contributions=rows, seed=6, result_id="result", binding=binding
    )
    assert first["probabilities"] == second["probabilities"]
    assert first["seed"] != second["seed"]
    assert first["sampling"]["sampling_seed"] == value["sampling_seed"]
    assert first["sampling"]["selected_draw_count"] == 2000
    assert first["sampling"]["selection"] == "all_saved_draws"
    assert first["sampling"]["material"]["sha256"] == binding.sha256
    assert np.array(first["linear_predictors"]).shape == (2000, 3)
    assert first["linear_predictors"][299] == [-299 / 2000, 299 / 2000, -299 / 2000]


@pytest.mark.parametrize("change", ["identity", "order", "y", "eta", "draws"])
def test_material_boundary_rejects_mismatch(material, change):
    directory, rows, value, binding = material
    value = copy.deepcopy(value)
    if change == "identity":
        value["input_id"] = "other"
    if change == "order":
        value["language_keys"].reverse()
    if change == "y":
        value["observed_y"] = [0, 1]
    if change == "eta":
        value["linear_predictors"].pop()
    if change == "draws":
        value["draws"] = 1999
    storage.save(directory / "joint-posterior.json", value)
    binding = PosteriorBinding(file=binding.file, sha256=storage.digest(directory / binding.file))
    with pytest.raises(ValueError, match="Joint posterior differs"):
        read_shared_posterior(directory, input_id="input", binding=binding, contributions=rows)


def test_missing_and_tampered_material_never_samples(material, monkeypatch):
    directory, rows, value, binding = material
    monkeypatch.setattr(storage, "run_r", lambda *a, **k: pytest.fail("must not sample"))
    with pytest.raises(ValueError, match="material_unavailable"):
        read_shared_posterior(directory, input_id="input", binding=None, contributions=rows)
    storage.save(directory / binding.file, {**value, "input_id": "tampered"})
    with pytest.raises(ValueError, match="hash"):
        read_shared_posterior(directory, input_id="input", binding=binding, contributions=rows)
    (directory / binding.file).unlink()
    with pytest.raises(FileNotFoundError):
        read_shared_posterior(directory, input_id="input", binding=binding, contributions=rows)


@pytest.mark.parametrize("kind", ["continuous", "nominal"])
def test_saved_family_coefficients_project_to_original_language_order(material, kind):
    _, _, value, binding = material
    codes = ["c", "a", "b"]
    term = dict(variable_id="x", kind=kind, parameter="beta:x")
    mapping = [dict(code_id=code, parameter=f"u:{code}") for code in codes]
    if kind != "continuous":
        term["index_variable_mapping"] = mapping
    meta = dict(
        specification=dict(family_heterogeneity=dict(coefficient=dict(focal_variable_id="x"))),
        terms=[term],
        backend=dict(
            fixed=[dict(parameter="alpha")]
            + ([dict(parameter="beta:x")] if kind == "continuous" else []),
            category_blocks=[] if kind == "continuous" else [dict(mapping=mapping)],
        ),
    )
    rows = [
        dict(language_object_key="b", family_root="root_a"),
        dict(language_object_key="a", family_root="root_b"),
    ]
    value["focal_global_coefficients"] = dict(
        continuous={"beta:x": [0.7] * 2000} if kind == "continuous" else [],
        category={m["parameter"]: [i * 0.3] * 2000 for i, m in enumerate(mapping)}
        if kind != "continuous"
        else [],
    )
    value["family_coefficients"] = dict(
        coefficient=([[1, 5]] if kind == "continuous" else [[1, 2, 5, 8]]) * 2000
    )
    actual = standardization_joint_draws(
        value, meta=meta, contributions=rows, result_id="result", binding=binding
    )
    deviations = actual["family_effects"]["deviations"]
    if kind == "continuous":
        assert deviations["slope"] == [[5.0, 1.0]] * 2000
    else:
        # Original R Helmert columns, with their normalization and category order.
        h = np.array([[-1 / 2, -1 / np.sqrt(12)], [1 / 2, -1 / np.sqrt(12)], [0, 2 / np.sqrt(12)]])
        expected = np.array([[5, 8], [1, 2]]) @ h.T
        for i, code in enumerate(codes):
            np.testing.assert_allclose(deviations[code], np.tile(expected[:, i], (2000, 1)))
        np.testing.assert_allclose(sum(np.array(v) for v in deviations.values()), 0, atol=1e-14)
    assert actual["language_linear_predictors"] is value["linear_predictors"]
    assert actual["seed"] == value["sampling_seed"]
    assert actual["sampling"]["selected_draw_count"] == 2000


@pytest.mark.parametrize("missing", ["globals", "parameter", "family"])
def test_missing_probability_coefficients_are_unavailable_never_sample(
    material, monkeypatch, missing
):
    _, rows, value, binding = material
    monkeypatch.setattr(storage, "run_r", lambda *a, **k: pytest.fail("Must not sample"))
    meta = dict(
        specification=dict(family_heterogeneity=dict(coefficient=dict(focal_variable_id="x"))),
        terms=[dict(variable_id="x", kind="continuous", parameter="beta:x")],
        backend=dict(fixed=[dict(parameter="beta:x")], category_blocks=[]),
    )
    rows = [{**row, "family_root": "f"} for row in rows]
    value["focal_global_coefficients"] = dict(continuous={"beta:x": [0.5] * 2000}, category={})
    value["family_coefficients"] = dict(coefficient=[[0.1]] * 2000)
    if missing == "globals":
        del value["focal_global_coefficients"]
    elif missing == "parameter":
        value["focal_global_coefficients"]["continuous"] = {}
    else:
        del value["family_coefficients"]
    with pytest.raises(ValueError, match="probability_coefficients_unavailable"):
        standardization_joint_draws(
            value, meta=meta, contributions=rows, result_id="result", binding=binding
        )


def test_runner_persists_once_then_loo_consumes_material(tmp_path):
    """Persist once, then score the saved material in a separate calculation."""
    import subprocess

    root = RUNNER.parent
    runner = (root / "additive_runner.R").read_text()
    section = runner[
        runner.index("posterior_seed <-") : runner.index(
            'write_json(list(version="wide-relationship-result'
        )
    ]
    script = tmp_path / "handoff.R"
    script.write_text(
        """
args <- commandArgs(trailingOnly=TRUE)
output_dir <- args[[1]]
write_json <- function(x,path) jsonlite::write_json(x,path,auto_unbox=TRUE,digits=16)
has_bm <- has_spatial <- TRUE
fit <- prepared <- NULL
indices <- 1:2
calls <- 0L
joint_posterior_predictors <- function(...) {
  calls <<- calls+1L
  list(eta=matrix(seq_len(4000)/4000,2000,2),
    hyper_draws=matrix(1,2000,1,dimnames=list(NULL,"sigma")),
    sampling=list(method="INLA_joint_configuration_posterior",predictor_block="APredictor"))
}
language_prepared <- function(...) list(data=data.frame(language_object_key=c("a","b"),y=c(1,0)))
authorization <- list(input_id="synthetic-input")
runtime <- list(r="synthetic")
source(file.path(args[[2]],"loo.R"))
source(file.path(args[[2]],"../../../dependence/components.R"))
source(file.path(args[[2]],"family_heterogeneity.R"))
backend <- list(category_blocks=list(),fixed=list())
"""
        + section
        + "\nstopifnot(calls==1L)\n"
        + section
        + "\nstopifnot(calls==1L)\n"
        + "saved_posterior <- jsonlite::fromJSON(posterior_path)\n"
        + "loo_result <- psis_language_loo(language_log_likelihood("
        + "saved_posterior$linear_predictors,saved_posterior$observed_y),"
        + "posterior_data,saved_posterior$sampling_seed)\n"
        + "stopifnot(calls==1L,loo_result$draws==2000)\n"
        + "write_json(list(loo=loo_result,log_lik=rows(language_log_likelihood("
        + "saved_posterior$linear_predictors,saved_posterior$observed_y))),"
        + 'file.path(output_dir,"scoring.json"))'
    )
    subprocess.run(
        ["Rscript", str(script), str(tmp_path), str(root)],
        check=True,
        capture_output=True,
        text=True,
    )

    import json

    saved = json.loads((tmp_path / "joint-posterior.json").read_text())
    binding = PosteriorBinding(
        file="joint-posterior.json", sha256=storage.digest(tmp_path / "joint-posterior.json")
    )
    material = read_shared_posterior(
        tmp_path,
        input_id="synthetic-input",
        binding=binding,
        contributions=[dict(language_object_key="a", y=1), dict(language_object_key="b", y=0)],
    )
    eta = np.array(material["linear_predictors"])
    scored = json.loads((tmp_path / "scoring.json").read_text())
    expected = eta * np.array(saved["observed_y"]) - np.logaddexp(0, eta)
    np.testing.assert_allclose(scored["log_lik"], expected, atol=1e-14)
    assert [point["language_object_key"] for point in scored["loo"]["pointwise"]] == saved[
        "language_keys"
    ]


def test_posterior_service_reuses_saved_material_without_r(tmp_path, monkeypatch):
    import json

    from grammosaic.modeling.methods import additive_service, predictive_service
    from tests.fixtures.modeling.additive_saved import frozen

    source, view, _, _ = frozen(tmp_path, monkeypatch, ("nominal",))
    result_dir = tmp_path / "fit"
    result = additive_service.fit_saved(
        source,
        result_dir,
        expected_input_id=view.input_id,
        authorization_note="Synthetic fixture, no INLA",
    )
    monkeypatch.setattr(
        storage, "run_r", lambda *a, **k: pytest.fail("posterior PPC must not sample")
    )
    args = dict(
        kind="posterior",
        expected_input_id=view.input_id,
        result_directory=result_dir,
        expected_result_id=result.result_id,
    )
    checks = [
        predictive_service.calculate_predictive_review(
            source, tmp_path / f"ppc-{seed}", seed=seed, **args
        )
        for seed in (5, 6)
    ]
    raws = [
        json.loads((tmp_path / f"ppc-{seed}" / "probability-draws.json").read_text())
        for seed in (5, 6)
    ]
    code = "research_methods/predictive.py"
    assert raws[0]["sampling"]["consumer_code"][code] == storage.digest(source_binding.code_path(code))
    assert raws[0]["probabilities"] == raws[1]["probabilities"]
    assert checks[0].draw_count == 2000
    with pytest.raises(ValueError, match="all saved joint draws"):
        predictive_service.calculate_predictive_review(
            source,
            tmp_path / "partial",
            seed=5,
            draws=300,
            **args,
        )
    assert checks[0].groups[0].event_fraction.draws != checks[1].groups[0].event_fraction.draws
    manifest = json.loads((result_dir / "manifest.json").read_text())
    assert (
        checks[0].provenance["sampling"]["material"]["sha256"]
        == manifest["files"]["joint-posterior.json"]
    )
    monkeypatch.setattr(
        predictive_service,
        "posterior_probability_draws",
        lambda *a, **k: pytest.fail("completed read must not calculate"),
    )
    assert (
        predictive_service.calculate_predictive_review(source, tmp_path / "ppc-5", seed=5, **args)
        == checks[0]
    )
