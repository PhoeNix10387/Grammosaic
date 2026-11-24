"""Validation and projection of saved joint posterior material; never sample or refit."""

import json
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field

from research_methods.execution import digest
from research_methods.posterior import bernoulli_probability, observation_draws

from .schema import ScientificModel


def component_coverage(specification):
    parameters = specification["parameters"]
    return (
        {"fixed"}
        | ({"phylogeny"} if parameters["phylogeny"] else set())
        | ({"spatial"} if parameters["spatial"] else set())
        | ({"family"} if specification.get("family_heterogeneity") else set())
    )


def validate_shared_posterior(value, *, input_id, contributions, specification=None):
    """Validate saved joint numerical material against explicit observation identities."""
    keys = sorted({row["language_object_key"] for row in contributions})
    outcomes = {row["language_object_key"]: row["y"] for row in contributions}
    eta = np.asarray(value["linear_predictors"], dtype=float)
    hyper = value["hyperparameter_draws"]
    hyper_values = np.asarray(hyper["values"], dtype=float)
    if (
        value["version"] != "relationship-joint-posterior-v1"
        or value["input_id"] != input_id
        or value["observation_model"] != "language-mean-linear-predictor-v1"
        or value["language_keys"] != keys
        or value["observed_y"] != [outcomes[key] for key in keys]
        or type(value["draws"]) is not int
        or value["draws"] != 2000
        or type(value["sampling_seed"]) is not int
        or not 1 <= value["sampling_seed"] < 2**31
        or eta.shape != (value["draws"], len(keys))
        or not np.isfinite(eta).all()
        or hyper_values.shape != (value["draws"], len(hyper["names"]))
        or not np.isfinite(hyper_values).all()
        or value["sampling"].get("method") != "INLA_joint_configuration_posterior"
        or value["sampling"].get("predictor_block") != "APredictor"
        or not isinstance(value["runtime"], dict)
    ):
        raise ValueError("Joint posterior differs from original language sample")
    if specification is not None and (
        not isinstance(value.get("component_coverage"), list)
        or set(value["component_coverage"]) != component_coverage(specification)
        or len(value["component_coverage"]) != len(component_coverage(specification))
    ):
        raise ValueError("Joint posterior components differ from enabled model")
    return value


def sampling_provenance(value, *, result_id, binding):
    """Identify the unchanged saved draw set; no new selection or sampling occurs."""
    return {
        **value["sampling"],
        "sampling_seed": value["sampling_seed"],
        "saved_draw_count": value["draws"],
        "selected_draw_count": value["draws"],
        "selection": "all_saved_draws",
        "material": binding.model_dump() if hasattr(binding, "model_dump") else dict(binding),
        "input_id": value["input_id"],
        "result_id": result_id,
    }


def normalized_category_basis(categories):
    """R contr.helmert(K), normalized by column norm and sqrt(2), with its signs."""
    h = np.zeros((categories, categories - 1))
    for j in range(categories - 1):
        h[: j + 1, j] = -1
        h[j + 1, j] = j + 1
        h[:, j] /= np.sqrt((j + 1) * (j + 2) * 2)
    return h


def standardization_joint_draws(value, *, meta, contributions, result_id, binding):
    """Expose paired saved predictors and coefficients for controlled probabilities."""
    unavailable = (
        "joint_posterior_probability_coefficients_unavailable: no automatic resampling or refit"
    )
    source = value.get("focal_global_coefficients")
    if not isinstance(source, dict):
        raise ValueError(unavailable)
    expected = {
        "continuous": {
            p["parameter"] for p in meta["backend"]["fixed"] if p["parameter"] != "alpha"
        },
        "category": {
            m["parameter"] for b in meta["backend"]["category_blocks"] for m in b["mapping"]
        },
    }
    coefficients = {}
    for kind, parameters in expected.items():
        values = source.get(kind)
        # jsonlite serializes an empty named R list as [] rather than {}.
        if values == []:
            values = {}
        if not isinstance(values, dict) or set(values) != parameters:
            raise ValueError(unavailable)
        for draws in values.values():
            array = np.asarray(draws, dtype=float)
            if array.shape != (value["draws"],) or not np.isfinite(array).all():
                raise ValueError("Joint probability coefficients differ from saved predictor draws")
        coefficients[kind] = values

    family_effects = None
    config = (meta["specification"].get("family_heterogeneity") or {}).get("coefficient")
    if config:
        term = next(t for t in meta["terms"] if t["variable_id"] == config["focal_variable_id"])
        roots_by_language = {}
        for row in contributions:
            key, root = row["language_object_key"], row["family_root"]
            if not root or (key in roots_by_language and roots_by_language[key] != root):
                raise ValueError("Frozen family identity differs within language")
            roots_by_language[key] = root
        roots = sorted(set(roots_by_language.values()))
        codes = (
            [m["code_id"] for m in term["index_variable_mapping"]]
            if term["kind"] != "continuous"
            else ["slope"]
        )
        basis = (
            normalized_category_basis(len(codes))
            if term["kind"] != "continuous"
            else np.ones((1, 1))
        )
        raw = value.get("family_coefficients")
        if not isinstance(raw, dict) or "coefficient" not in raw:
            raise ValueError(unavailable)
        family = np.asarray(raw["coefficient"], dtype=float)
        q = basis.shape[1]
        if family.shape != (value["draws"], len(roots) * q) or not np.isfinite(family).all():
            raise ValueError("Joint family coefficients differ from saved predictor draws")
        language_indices = [roots.index(roots_by_language[key]) for key in value["language_keys"]]
        expanded = family.reshape(value["draws"], len(roots), q)[:, language_indices, :]
        family_effects = dict(
            variable_id=term["variable_id"],
            deviations={code: (expanded @ basis[i]).tolist() for i, code in enumerate(codes)},
        )
    return dict(
        input_id=value["input_id"],
        result_id=result_id,
        seed=value["sampling_seed"],
        complete_joint=True,
        language_keys=value["language_keys"],
        language_linear_predictors=value["linear_predictors"],
        category_coefficients=coefficients["category"],
        continuous_coefficients=coefficients["continuous"],
        family_effects=family_effects,
        sampling=sampling_provenance(value, result_id=result_id, binding=binding),
    )


def posterior_probability_draws(value, *, contributions, seed, result_id, binding):
    """Reuse all saved draws; seed controls only subsequent replicated outcomes."""
    draws = value["draws"]
    eta = observation_draws(
        value["linear_predictors"],
        value["language_keys"],
        [row["language_object_key"] for row in contributions],
    )
    return dict(
        phase="posterior",
        input_id=value["input_id"],
        result_id=result_id,
        draws=draws,
        seed=seed,
        observation_model=value["observation_model"],
        complete_joint=True,
        component_coverage=value["component_coverage"],
        probabilities=bernoulli_probability(eta).tolist(),
        linear_predictors=eta.tolist(),
        sampling=sampling_provenance(value, result_id=result_id, binding=binding),
        runtime=value["runtime"],
        conditioning={
            "design": "original_common_sample",
            "weights": "original_1_over_n_language_weights",
            "mesh": "original_prepared_mesh" if "spatial" in value["component_coverage"] else None,
            "missingness": "fixed_observed_pattern",
        },
    )


class PosteriorBinding(ScientificModel):
    file: Literal["joint-posterior.json"]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def read_shared_posterior(directory, *, input_id, binding, contributions, specification=None):
    """Read explicitly supplied saved numerical material and verify its content binding."""
    if binding is None:
        raise ValueError("joint_posterior_material_unavailable: no automatic resampling or refit")
    if isinstance(binding, dict):
        binding = PosteriorBinding.model_validate(binding)
    path = Path(directory) / binding.file
    if digest(path) != binding.sha256:
        raise ValueError("Joint posterior hash differs from fitted result")
    return validate_shared_posterior(
        json.loads(path.read_text()),
        input_id=input_id,
        contributions=contributions,
        specification=specification,
    )
