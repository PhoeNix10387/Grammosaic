"""Saved-fit category standardization; explicit production, never calculation on reads."""

import json
from pathlib import Path

import numpy as np
from research_methods import execution as storage
from research_methods.models.binary import (
    decomposition_probabilities,
    posterior,
    probabilities,
    probability_types,
)
from research_methods.models.binary.posterior import (
    read_shared_posterior,
    standardization_joint_draws,
)
from research_methods.models.binary.probabilities import (
    continuous_grid as _continuous_grid,
)
from research_methods.models.binary.probabilities import (
    summarize_joint_draws,
)

from . import additive_contracts as c

VERSION = "sample-category-probabilities-v1"
FILES = (
    "category_probabilities.py",
    "additive_contracts.py",
)


def _bindings(input_directory, result_directory, input_id, result_id, *, for_summary=False):
    from .additive_service import read_input, read_result, read_result_probability_binding

    meta = read_input(
        input_directory, expected_input_id=input_id, for_comparison_scores=for_summary
    )
    if for_summary:
        result, manifest = read_result_probability_binding(
            result_directory, expected_input_id=input_id, expected_result_id=result_id
        )
        fit_sha256 = manifest["files"]["fit.rds"]
    else:
        result = read_result(
            result_directory, expected_input_id=input_id, expected_result_id=result_id
        )
        fit_sha256 = storage.digest(Path(result_directory) / "fit.rds")
    contributions = json.loads((Path(input_directory) / "contributions.json").read_text())
    return (
        meta,
        contributions,
        dict(
            input_manifest_sha256=storage.digest(Path(input_directory) / "manifest.json"),
            result_manifest_sha256=storage.digest(Path(result_directory) / "manifest.json"),
            contributions_sha256=storage.digest(Path(input_directory) / "contributions.json"),
            fit_sha256=fit_sha256,
        ),
        result,
    )


def produce_category_probabilities(
    input_directory,
    result_directory,
    *,
    expected_input_id,
    expected_result_id,
    draws=None,
    seed=None,
    stop_requested=lambda: False,
    on_process_started=None,
    joint_draw_provider=None,
):
    """Summarize all sealed posterior draws. Injection supports synthetic checks only."""
    if joint_draw_provider is None and (draws is not None or seed is not None):
        raise ValueError(
            "Probabilities use all saved joint draws and their sampling seed; "
            "do not specify draws or seed"
        )
    if joint_draw_provider is not None:
        draws = 2000 if draws is None else draws
        seed = 20261021 if seed is None else seed
        if type(draws) is not int or not 2 <= draws <= 2000:
            raise ValueError("Expected 2–2000 synthetic joint draws")
        if type(seed) is not int or not 1 <= seed < 2**31:
            raise ValueError("Expected positive R-compatible synthetic seed")
    meta, rows, binding, result = _bindings(
        input_directory, result_directory, expected_input_id, expected_result_id
    )
    if not meta["terms"]:
        raise ValueError("No predictor term in the original input")
    if stop_requested():
        raise InterruptedError("Category probability calculation stopped before reading draws")
    output = Path(result_directory) / "category-probabilities"
    if output.exists():
        raise ValueError("Category probability output already exists")
    output.mkdir()
    state = dict(status="running", input_id=expected_input_id, result_id=expected_result_id)
    storage.save(output / "state.json", state)
    try:
        joint = None
        if joint_draw_provider is None:
            material = read_shared_posterior(
                result_directory,
                input_id=expected_input_id,
                binding=result.joint_posterior,
                contributions=rows,
                specification=meta["specification"],
            )
            joint = standardization_joint_draws(
                material,
                meta=meta,
                contributions=rows,
                result_id=expected_result_id,
                binding=result.joint_posterior,
            )
            draws, seed = material["draws"], material["sampling_seed"]
        request = dict(
            expected_input_id=expected_input_id,
            expected_result_id=expected_result_id,
            result_directory=str(Path(result_directory).resolve()),
            draws=draws,
            seed=seed,
        )
        if joint_draw_provider is None:
            request["joint_posterior"] = result.joint_posterior.model_dump()
        storage.save(output / "request.json", request)
        if joint_draw_provider is not None:
            joint = joint_draw_provider(meta, rows, request)
        storage.save(output / "joint-draws.json", joint)
        if len(joint["language_linear_predictors"]) != draws:
            raise ValueError("Requested joint draw count differs")
        value = summarize_joint_draws(
            meta, rows, joint, expected_result_id=expected_result_id, seed=seed
        )
        value = c.CategoryProbabilityResult.model_validate(value.model_dump())
        value.provenance.update(binding)
        value.provenance["joint_draws_sha256"] = storage.digest(output / "joint-draws.json")
        value.provenance["execution_code"] = {
            name: storage.digest(Path(__file__).with_name(name)) for name in FILES
        }
        value.provenance["execution_code"].update(
            {
                "research_methods/models/binary/" + Path(module.__file__).name: storage.digest(
                    Path(module.__file__)
                )
                for module in (
                    posterior,
                    probabilities,
                    probability_types,
                    decomposition_probabilities,
                )
            }
        )
        if stop_requested():
            raise InterruptedError("Category probability calculation stopped before commit")
        storage.save(
            output / "probabilities.json",
            value.model_dump(
                mode="json",
                exclude={
                    "categories": {"__all__": {"observation_support"}},
                    "continuous": {"__all__": {"contrast_support"}},
                },
            ),
        )
        storage.seal(output, VERSION)
        state.update(status="complete")
        storage.save(output / "state.json", state)
    except BaseException as error:
        state.update(
            status="stopped" if isinstance(error, InterruptedError) else "failed", error=str(error)
        )
        storage.save(output / "state.json", state)
        raise
    return read_category_probabilities(
        input_directory,
        result_directory,
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
        for_summary=False,
    )


def read_category_probabilities(
    input_directory, result_directory, *, expected_input_id, expected_result_id, for_summary=True
):
    output = Path(result_directory) / "category-probabilities"
    if not (output / "state.json").is_file():
        return c.CategoryProbabilityAvailability()
    state = json.loads((output / "state.json").read_text())
    if state.get("input_id") != expected_input_id or state.get("result_id") != expected_result_id:
        raise ValueError("Category probability state binding differs")
    if state["status"] != "complete":
        return c.CategoryProbabilityAvailability(
            reason=state.get("error") or "样本参照类别概率尚未完成。"
        )
    if for_summary:
        # Older sidecars only store their input/result bindings in state.
        sealed_id = json.loads((output / "manifest.json").read_text())["id"]
        manifest = storage.verify_consumed_files(
            output, VERSION, sealed_id, {"request.json", "probabilities.json"}
        )
    else:
        manifest = storage.verify(output, VERSION)
    if not {"request.json", "joint-draws.json", "probabilities.json"} <= set(manifest["files"]):
        raise ValueError("Saved category probability artifacts are incomplete")
    meta, rows, binding, result = _bindings(
        input_directory, result_directory, expected_input_id, expected_result_id,
        for_summary=for_summary,
    )
    value = c.CategoryProbabilityResult.model_validate_json(
        (output / "probabilities.json").read_text()
    )
    request = json.loads((output / "request.json").read_text())
    if "joint_posterior" in request:
        sampling = value.provenance.get("sampling", {})
        if (
            result.joint_posterior is None
            or request["joint_posterior"] != result.joint_posterior.model_dump()
            or sampling.get("material") != request["joint_posterior"]
            or sampling.get("input_id") != expected_input_id
            or sampling.get("result_id") != expected_result_id
            or sampling.get("sampling_seed") != value.seed
            or sampling.get("saved_draw_count") != value.draws
            or sampling.get("selected_draw_count") != value.draws
            or sampling.get("selection") != "all_saved_draws"
        ):
            raise ValueError("Saved category probability posterior material binding differs")
    # The original absolute result path is execution provenance; _bindings
    # verifies the actual supplied artifacts and their content identities.
    if (
        request.get("expected_input_id") != expected_input_id
        or request.get("expected_result_id") != expected_result_id
        or request.get("seed") != value.seed
        or request.get("draws") != value.draws
    ):
        raise ValueError("Saved category probability request binding differs")
    if (
        value.input_id != expected_input_id
        or value.result_id != expected_result_id
        or any(value.provenance.get(k) != v for k, v in binding.items())
    ):
        raise ValueError("Saved category probability source binding differs")
    decomposition = meta["specification"].get("family_decomposition")
    focal = decomposition["focal_variable_id"] if decomposition else None
    ordinary_terms = [t for t in meta["terms"] if t["variable_id"] != focal]
    categories, differences = [], []
    for term in ordinary_terms:
        if term.get("representation") != "index_variables":
            continue
        codes = [m["code_id"] for m in term["index_variable_mapping"]]
        categories.extend((term["variable_id"], code) for code in codes)
        differences.extend((term["variable_id"], a, b) for a in codes for b in codes if a != b)
    continuous_ids = [
        t["variable_id"] for t in ordinary_terms if t.get("representation") != "index_variables"
    ]
    for curve, term in zip(
        [v for v in value.continuous if v.estimand == "overall"],
        [t for t in ordinary_terms if t.get("kind") == "continuous"],
        strict=True,
    ):
        geometry = _continuous_grid(
            np.asarray([r["values"][term["variable_id"]] for r in rows], dtype=float),
            np.asarray([r["weight"] for r in rows], dtype=float),
        )
        if (
            curve.observed_min,
            curve.observed_max,
            curve.q25,
            curve.q75,
            [p.value for p in curve.points],
        ) != geometry or curve.unit != term["unit"]:
            raise ValueError("Saved continuous probability definitions differ from frozen input")
    if (
        [v.variable_id for v in value.continuous if v.estimand == "overall"] != continuous_ids
        or any(
            not (v.observed_min <= v.q25 <= v.q75 <= v.observed_max)
            or not v.points
            or v.points[0].value != v.observed_min
            or v.points[-1].value != v.observed_max
            or [p.value for p in v.points] != sorted({p.value for p in v.points})
            or not {v.q25, v.q75} <= {p.value for p in v.points}
            or (v.difference is None) != (v.q25 == v.q75)
            or (v.difference_reason is None) != (v.q25 != v.q75)
            or any(not 0 <= p.posterior.q025 <= p.posterior.q975 <= 1 for p in v.points)
            or (v.difference is not None and not -1 <= v.difference.q025 <= v.difference.q975 <= 1)
            for v in value.continuous
        )
        or [(v.variable_id, v.code_id) for v in value.categories] != categories
        or [(v.variable_id, v.from_code_id, v.to_code_id) for v in value.differences] != differences
        or value.provenance.get("joint_draws_sha256") != manifest["files"]["joint-draws.json"]
        or any(not 0 <= p.posterior.q025 <= p.posterior.q975 <= 1 for p in value.categories)
        or any(not -1 <= p.posterior.q025 <= p.posterior.q975 <= 1 for p in value.differences)
    ):
        raise ValueError("Saved category probability definitions or joint-draw identity differ")
    if decomposition:
        from research_methods.models.binary.decomposition_probabilities import (
            validate_saved_definitions,
        )

        validate_saved_definitions(meta, value)
    from .probability_support import category_observation_support, continuous_contrast_support

    for category in value.categories:
        category.observation_support = c.CategoryObservationSupport.model_validate(
            category_observation_support(rows, category.variable_id, category.code_id)
        )
    for curve in value.continuous:
        curve.contrast_support = c.ContinuousContrastSupport.model_validate(
            continuous_contrast_support(rows, curve, meta["design"].get("family_decomposition"))
        )
    return c.CategoryProbabilityAvailability(status="complete", reason=None, result=value)
