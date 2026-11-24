"""Synthetic checks for the one saved relationship posterior material."""

import copy

import numpy as np
import pytest

from research_methods import execution as storage
from research_methods.models.binary.posterior import (
    PosteriorBinding,
    posterior_probability_draws,
    read_shared_posterior,
    standardization_joint_draws,
)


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
