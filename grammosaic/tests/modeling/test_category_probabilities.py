"""Synthetic paired draws only: no R, model calls, fitting or posterior sampling."""

import json
import shutil

import numpy as np
import pytest
from research_methods import execution as storage
from scipy.special import expit

from grammosaic.modeling.methods import additive_service as service
from grammosaic.modeling.methods import category_probabilities as probabilities
from tests.fixtures.modeling.additive_saved import frozen


@pytest.mark.parametrize(
    "kinds,decomposition", [(("nominal", "continuous"), False), (("continuous",), True)]
)
def test_default_probability_summary_reuses_complete_saved_material(
    tmp_path, monkeypatch, kinds, decomposition
):
    from grammosaic.modeling.methods import predictive_service
    from tests.fixtures.modeling import additive_saved

    directory, view, _, _ = frozen(tmp_path, monkeypatch, kinds, decomposition=decomposition)
    original = additive_saved.mock_fit_files
    material_seed = 20261021

    def save_draws(source, output):
        original(source, output)
        meta = service.read_input(source, expected_input_id=view.input_id)
        rows = json.loads((source / "contributions.json").read_text())
        sample = joint(
            meta, rows, dict(draws=2000, seed=material_seed, expected_result_id="pending")
        )
        # Decomposition has both coefficient layers, including a term not in meta.terms.
        continuous = {
            p["parameter"]: np.linspace(-1, 2 + i, 2000).tolist()
            for i, p in enumerate(meta["backend"]["fixed"])
            if p["parameter"] != "alpha"
        }
        posterior_path = output / "joint-posterior.json"
        material = json.loads(posterior_path.read_text())
        material["linear_predictors"] = sample["language_linear_predictors"]
        material["focal_global_coefficients"] = dict(
            category=sample["category_coefficients"], continuous=continuous
        )
        storage.save(posterior_path, material)
        result_path = output / "result.json"
        result = json.loads(result_path.read_text())
        result["joint_posterior"]["sha256"] = storage.digest(posterior_path)
        storage.save(result_path, result)

    monkeypatch.setattr(additive_saved, "mock_fit_files", save_draws)
    output = tmp_path / "result"
    fitted = service.fit_saved(directory, output, expected_input_id=view.input_id)
    posterior_before = (output / "joint-posterior.json").read_bytes()
    monkeypatch.setattr(storage, "run_r", lambda *a, **k: pytest.fail("Must never sample"))
    actual = probabilities.produce_category_probabilities(
        directory,
        output,
        expected_input_id=view.input_id,
        expected_result_id=fitted.result_id,
        on_process_started=lambda pid: pytest.fail("No process should be started"),
    ).result
    review = predictive_service.calculate_predictive_review(
        directory,
        tmp_path / "ppc",
        kind="posterior",
        expected_input_id=view.input_id,
        result_directory=output,
        expected_result_id=fitted.result_id,
    )
    assert actual.draws == review.draw_count == 2000
    assert actual.seed == material_seed
    assert actual.provenance["sampling"] == {
        k: v for k, v in review.provenance["sampling"].items() if k != "consumer_code"
    }
    assert actual.provenance["sampling"]["selection"] == "all_saved_draws"
    assert actual.provenance["sampling"]["material"]["sha256"] == storage.digest(
        output / "joint-posterior.json"
    )
    assert (output / "joint-posterior.json").read_bytes() == posterior_before
    raw = json.loads((output / "category-probabilities" / "joint-draws.json").read_text())
    material = json.loads(posterior_before)
    assert raw["language_linear_predictors"] == material["linear_predictors"]
    assert raw["continuous_coefficients"] == material["focal_global_coefficients"]["continuous"]
    assert raw["category_coefficients"] == material["focal_global_coefficients"]["category"]
    if decomposition:
        assert [curve.estimand for curve in actual.continuous] == ["within_family"]
        assert actual.unavailable[0]["estimand"] == "between_family"
        assert any(name.startswith("beta_between:") for name in raw["continuous_coefficients"])
        support = actual.continuous[0].contrast_support
        assert support.observation_unit == "language"
        assert support.total.observations == view.sample.languages
        assert support.by_society_area == {}
    else:
        term = view.terms[0]
        rows = json.loads((directory / "contributions.json").read_text())
        category = actual.categories[0]
        matches = [r for r in rows if r["values"][category.variable_id] == category.code_id]
        assert category.observation_support.total.observations == len(matches)
        assert category.observation_support.total.languages == len(
            {r["language_object_key"] for r in matches}
        )
        assert category.observation_support.total.weight_sum == pytest.approx(
            sum(r["weight"] for r in matches)
        )
        curve_support = actual.continuous[0].contrast_support
        assert curve_support.observation_unit == "society_contribution"
        assert curve_support.total.observations == view.sample.contributions
        assert (curve_support.q25, curve_support.q75) == (
            actual.continuous[0].q25,
            actual.continuous[0].q75,
        )
        parameter = term.index_variable_mapping[0].parameter
        mapping = {
            m.code_id: np.asarray(raw["category_coefficients"][m.parameter])
            for m in term.index_variable_mapping
        }
        predictions = []
        for col, key in enumerate(raw["language_keys"]):
            observed = sum(
                r["weight"] * mapping[r["values"][term.variable_id]]
                for r in rows
                if r["language_object_key"] == key
            )
            predictions.append(
                expit(
                    np.asarray(raw["language_linear_predictors"])[:, col]
                    - observed
                    + np.asarray(raw["category_coefficients"][parameter])
                )
            )
        values = np.mean(predictions, axis=0)
        assert actual.categories[0].posterior.mean == pytest.approx(np.mean(values))
        assert actual.categories[0].posterior.mean != pytest.approx(np.mean(values[:300]))
    monkeypatch.setattr(
        probabilities,
        "standardization_joint_draws",
        lambda *a, **k: pytest.fail("Read recalculated"),
    )
    assert (
        probabilities.read_category_probabilities(
            directory, output, expected_input_id=view.input_id, expected_result_id=fitted.result_id
        ).result
        == actual
    )
    probability_path = output / "category-probabilities" / "probabilities.json"
    original_summary = probability_path.read_text()
    for field, changed in (
        ("material", dict(file="joint-posterior.json", sha256="0" * 64)),
        ("selected_draw_count", 300),
        ("sampling_seed", 5),
        ("selection", "first_300"),
    ):
        corrupt = json.loads(original_summary)
        corrupt["provenance"]["sampling"][field] = changed
        storage.save(probability_path, corrupt)
        storage.seal(probability_path.parent, probabilities.VERSION)
        with pytest.raises(ValueError, match="posterior material binding"):
            probabilities.read_category_probabilities(
                directory,
                output,
                expected_input_id=view.input_id,
                expected_result_id=fitted.result_id,
            )


def test_missing_saved_global_coefficients_fail_without_resampling(saved, monkeypatch):
    directory, output, view, _ = saved
    posterior_path = output / "joint-posterior.json"
    material = json.loads(posterior_path.read_text())
    del material["focal_global_coefficients"]
    storage.save(posterior_path, material)
    result_path = output / "result.json"
    raw_result = json.loads(result_path.read_text())
    raw_result["joint_posterior"]["sha256"] = storage.digest(posterior_path)
    storage.save(result_path, raw_result)
    manifest = storage.seal(output, service.c.RESULT_VERSION)
    state = json.loads((output / "state.json").read_text())
    storage.save(output / "state.json", {**state, "result_id": manifest["id"]})
    monkeypatch.setattr(storage, "run_r", lambda *a, **k: pytest.fail("Must never resample"))
    with pytest.raises(ValueError, match="probability_coefficients_unavailable"):
        probabilities.produce_category_probabilities(
            directory, output, expected_input_id=view.input_id, expected_result_id=manifest["id"]
        )
    probability_dir = output / "category-probabilities"
    assert json.loads((probability_dir / "state.json").read_text())["status"] == "failed"
    assert not (probability_dir / "probabilities.json").exists()
    assert not (probability_dir / "manifest.json").exists()
    available = probabilities.read_category_probabilities(
        directory, output, expected_input_id=view.input_id, expected_result_id=manifest["id"]
    )
    assert available.status == "not_computed"
    assert available.result is None
    assert "joint_posterior_probability_coefficients_unavailable" in available.reason
    assert "no automatic resampling or refit" in available.reason


@pytest.mark.parametrize("selection", [dict(draws=300), dict(draws=2000), dict(seed=20261021)])
def test_production_does_not_offer_a_second_draw_selection_api(saved, selection):
    directory, output, view, result = saved
    with pytest.raises(ValueError, match="all saved joint draws"):
        probabilities.produce_category_probabilities(
            directory,
            output,
            expected_input_id=view.input_id,
            expected_result_id=result.result_id,
            **selection,
        )
    assert not (output / "category-probabilities").exists()


def test_stop_before_read_and_before_commit_preserves_saved_material(saved, monkeypatch):
    directory, output, view, result = saved
    args = dict(expected_input_id=view.input_id, expected_result_id=result.result_id)
    with pytest.raises(InterruptedError, match="stopped before reading"):
        probabilities.produce_category_probabilities(
            directory, output, stop_requested=lambda: True, **args
        )
    assert not (output / "category-probabilities").exists()
    original = probabilities.summarize_joint_draws
    stopped = False

    def summarize(*args, **kwargs):
        nonlocal stopped
        value = original(*args, **kwargs)
        stopped = True
        return value

    monkeypatch.setattr(probabilities, "summarize_joint_draws", summarize)
    with pytest.raises(InterruptedError, match="before commit"):
        probabilities.produce_category_probabilities(
            directory, output, stop_requested=lambda: stopped, **args
        )
    assert (
        json.loads((output / "category-probabilities" / "state.json").read_text())["status"]
        == "stopped"
    )
    assert not (output / "category-probabilities" / "probabilities.json").exists()


def joint(meta, rows, request):
    keys = sorted({r["language_object_key"] for r in rows})
    coefficients = {}
    draws = request["draws"]
    for term in meta["terms"]:
        if term.get("representation") == "index_variables":
            for i, item in enumerate(term["index_variable_mapping"]):
                coefficients[item["parameter"]] = np.linspace(-2 + i, 1 + 2 * i, draws).tolist()
    return dict(
        input_id=meta["input_id"],
        result_id=request["expected_result_id"],
        seed=request["seed"],
        complete_joint=True,
        language_keys=keys,
        language_linear_predictors=(
            np.tile(np.linspace(-2, 2, len(keys)), (draws, 1)) + np.sin(np.arange(draws))[:, None]
        ).tolist(),
        category_coefficients=coefficients,
        continuous_coefficients={
            t["parameter"]: np.linspace(-1, 2, draws).tolist()
            for t in meta["terms"]
            if t.get("representation") != "index_variables"
        },
        sampling={"method": "synthetic_joint_fixture"},
    )


@pytest.fixture
def saved(tmp_path, monkeypatch):
    directory, view, _, _ = frozen(tmp_path, monkeypatch, ("nominal", "ordinal"))
    output = tmp_path / "result"
    result = service.fit_saved(
        directory,
        output,
        expected_input_id=view.input_id,
        authorization_note="Synthetic fixture only; no R",
    )
    return directory, output, view, result


def test_relocated_probability_result_preserves_identity_and_original_files(saved, tmp_path):
    directory, output, view, result = saved
    probabilities.produce_category_probabilities(
        directory,
        output,
        expected_input_id=view.input_id,
        expected_result_id=result.result_id,
        draws=7,
        seed=5,
        joint_draw_provider=joint,
    )
    relocated = tmp_path / "relocated"
    shutil.copytree(output, relocated)
    before = {p.relative_to(output): p.read_bytes() for p in output.rglob("*") if p.is_file()}
    actual = service.read_result_view(
        directory,
        relocated,
        expected_input_id=view.input_id,
        expected_result_id=result.result_id,
    )
    assert actual.category_probabilities.status == "complete"
    for input_id, result_id in [("wrong", result.result_id), (view.input_id, "wrong")]:
        with pytest.raises(ValueError):
            service.read_result_view(
                directory,
                relocated,
                expected_input_id=input_id,
                expected_result_id=result_id,
            )
    assert before == {
        p.relative_to(relocated): p.read_bytes() for p in relocated.rglob("*") if p.is_file()
    }
    assert all((output / name).read_bytes() == content for name, content in before.items())


def test_paired_draw_standardization_preserves_language_model(saved):
    directory, output, view, result = saved
    meta = service.read_input(directory, expected_input_id=view.input_id)
    rows = json.loads((directory / "contributions.json").read_text())
    # One language has societies in distinct categories: preserve original weights.
    focal = meta["terms"][0]
    same_language = [r for r in rows if r["language_object_key"] == rows[0]["language_object_key"]]
    same_language[-1]["values"][focal["variable_id"]] = focal["index_variable_mapping"][1][
        "code_id"
    ]
    request = dict(draws=7, seed=5, expected_result_id=result.result_id)
    draws = joint(meta, rows, request)
    actual = probabilities.summarize_joint_draws(
        meta, rows, draws, expected_result_id=result.result_id, seed=5
    )
    term = meta["terms"][0]
    mapping = {
        m["code_id"]: np.asarray(draws["category_coefficients"][m["parameter"]])
        for m in term["index_variable_mapping"]
    }
    eta = np.asarray(draws["language_linear_predictors"])
    # Explicit full contribution predictor replacement -> weighted eta -> logistic.
    predictions = {}
    wrong_predictions = {}
    for target in mapping:
        languages, wrong = [], []
        for column, key in enumerate(draws["language_keys"]):
            group = [r for r in rows if r["language_object_key"] == key]
            changed = [
                eta[:, column] + mapping[target] - mapping[r["values"][term["variable_id"]]]
                for r in group
            ]
            languages.append(
                expit(sum(r["weight"] * e for r, e in zip(group, changed, strict=True)))
            )
            wrong.append(sum(r["weight"] * expit(e) for r, e in zip(group, changed, strict=True)))
        predictions[target] = np.mean(languages, axis=0)
        wrong_predictions[target] = np.mean(wrong, axis=0)
    for item in actual.categories:
        if item.variable_id == term["variable_id"]:
            assert item.posterior.median == pytest.approx(np.median(predictions[item.code_id]))
    assert any(not np.allclose(predictions[c], wrong_predictions[c]) for c in predictions)
    codes = list(predictions)
    pair = next(
        v
        for v in actual.differences
        if v.variable_id == term["variable_id"]
        and v.from_code_id == codes[0]
        and v.to_code_id == codes[1]
    )
    delta = predictions[codes[1]] - predictions[codes[0]]
    assert pair.posterior.q025 == pytest.approx(np.quantile(delta, 0.025))
    assert pair.posterior.q975 == pytest.approx(np.quantile(delta, 0.975))
    assert not np.allclose(delta, predictions[codes[1]][::-1] - predictions[codes[0]])
    for bad in ("input_id", "result_id", "language_keys", "complete_joint"):
        changed = {**draws, bad: None}
        with pytest.raises(ValueError, match="binding"):
            probabilities.summarize_joint_draws(
                meta, rows, changed, expected_result_id=result.result_id, seed=5
            )
    rows[0]["weight"] = 0.123
    with pytest.raises(ValueError, match="weights"):
        probabilities.summarize_joint_draws(
            meta, rows, draws, expected_result_id=result.result_id, seed=5
        )


def test_explicit_produce_save_and_read_without_resampling(saved, monkeypatch):
    directory, output, view, result = saved
    old_fit = (output / "fit.rds").read_bytes()
    old_result = (output / "result.json").read_bytes()
    assert result.category_probabilities.status == "not_computed"
    actual = probabilities.produce_category_probabilities(
        directory,
        output,
        expected_input_id=view.input_id,
        expected_result_id=result.result_id,
        draws=7,
        seed=5,
        joint_draw_provider=joint,
    )
    monkeypatch.setattr(
        probabilities, "summarize_joint_draws", lambda *a, **k: pytest.fail("Read recalculated")
    )
    reread = service.read_result_view(
        directory, output, expected_input_id=view.input_id, expected_result_id=result.result_id
    )
    assert reread.category_probabilities == actual
    assert len(actual.result.categories) == sum(len(t.index_variable_mapping) for t in view.terms)
    assert len(actual.result.differences) == sum(
        len(t.index_variable_mapping) * (len(t.index_variable_mapping) - 1) for t in view.terms
    )
    assert any(f.pointer.startswith("/category_probabilities/result/") for f in reread.facts)
    assert (output / "fit.rds").read_bytes() == old_fit
    assert (output / "result.json").read_bytes() == old_result
    path = output / "category-probabilities" / "probabilities.json"
    original = json.loads(path.read_text())
    for defect in ("identity", "source", "missing_pair"):
        changed = json.loads(json.dumps(original))
        if defect == "identity":
            changed["result_id"] = "wrong"
        elif defect == "source":
            changed["provenance"]["fit_sha256"] = "wrong"
        else:
            changed["differences"].pop()
        storage.save(path, changed)
        storage.seal(path.parent, probabilities.VERSION)
        with pytest.raises(ValueError, match="binding|definitions"):
            probabilities.read_category_probabilities(
                directory,
                output,
                expected_input_id=view.input_id,
                expected_result_id=result.result_id,
            )


@pytest.mark.parametrize("kinds", [("continuous",), ("nominal", "continuous")])
def test_continuous_paired_curve_and_saved_output(tmp_path, monkeypatch, kinds):
    directory, view, _, _ = frozen(tmp_path, monkeypatch, kinds)
    output = tmp_path / "result"
    result = service.fit_saved(
        directory, output, expected_input_id=view.input_id, authorization_note="Synthetic only"
    )
    actual = probabilities.produce_category_probabilities(
        directory,
        output,
        expected_input_id=view.input_id,
        expected_result_id=result.result_id,
        draws=7,
        seed=5,
        joint_draw_provider=joint,
    ).result
    term = next(t for t in view.terms if t.kind == "continuous")
    curve = actual.continuous[0]
    rows = json.loads((directory / "contributions.json").read_text())
    draws = joint(
        service.read_input(directory, expected_input_id=view.input_id),
        rows,
        dict(draws=7, seed=5, expected_result_id=result.result_id),
    )
    eta = np.asarray(draws["language_linear_predictors"])
    slope = np.asarray(draws["continuous_coefficients"][term.parameter])
    observed = np.asarray(
        [
            sum(
                r["weight"]
                * (r["values"][term.variable_id] - term.resolved_scale.reference)
                / term.resolved_scale.amount
                for r in rows
                if r["language_object_key"] == key
            )
            for key in draws["language_keys"]
        ]
    )
    predictions = [
        expit(
            eta
            + slope[:, None]
            * ((value - term.resolved_scale.reference) / term.resolved_scale.amount - observed)
        ).mean(axis=1)
        for value in (curve.q25, curve.q75)
    ]
    difference = predictions[1] - predictions[0]
    assert curve.difference.q025 == pytest.approx(np.quantile(difference, 0.025))
    assert curve.difference.q975 == pytest.approx(np.quantile(difference, 0.975))
    assert curve.difference.q025 != pytest.approx(
        np.quantile(predictions[1], 0.025) - np.quantile(predictions[0], 0.975)
    )
    assert 41 <= len(curve.points) <= 43
    values = [r["values"][term.variable_id] for r in rows]
    assert curve.points[0].value == min(values)
    assert curve.points[-1].value == max(values)
    assert curve.unit == term.unit
    reread = service.read_result_view(
        directory, output, expected_input_id=view.input_id, expected_result_id=result.result_id
    )
    assert reread.category_probabilities.result == actual
    assert any(f.pointer == "/category_probabilities/result/continuous/0" for f in reread.facts)


def test_continuous_equal_quantiles_and_language_weights(tmp_path, monkeypatch):
    directory, view, _, _ = frozen(tmp_path, monkeypatch, ("continuous",))
    meta = service.read_input(directory, expected_input_id=view.input_id)
    rows = json.loads((directory / "contributions.json").read_text())
    vid = meta["terms"][0]["variable_id"]
    for row in rows:
        row["values"][vid] = 3.0
    rows[-1]["values"][vid] = 12.0
    draws = joint(meta, rows, dict(draws=7, seed=5, expected_result_id="synthetic"))
    actual = probabilities.summarize_joint_draws(
        meta, rows, draws, expected_result_id="synthetic", seed=5
    )
    curve = actual.continuous[0]
    assert curve.q25 == curve.q75 == 3
    assert curve.difference is None
    assert curve.difference_reason
    rows[0]["weight"] = 0.9
    with pytest.raises(ValueError, match="weights"):
        probabilities.summarize_joint_draws(
            meta, rows, draws, expected_result_id="synthetic", seed=5
        )


def test_quantiles_use_equal_languages_not_equal_contribution_rows():
    # Twenty societies of one low-valued language must not outweigh seven languages.
    values = np.asarray([0.0] * 20 + [100.0] * 7)
    weights = np.asarray([1 / 20] * 20 + [1.0] * 7)
    low, high, q25, q75, grid = probabilities._continuous_grid(values, weights)
    assert (low, high, q25, q75) == (0, 100, 100, 100)
    assert grid[0] == 0 and grid[-1] == 100
    assert np.quantile(values, 0.75) < q75


def test_focal_family_probability_replaces_global_and_family_coefficients(saved):
    directory, _, view, result = saved
    meta = service.read_input(directory, expected_input_id=view.input_id)
    rows = json.loads((directory / "contributions.json").read_text())
    term = meta["terms"][0]
    request = dict(draws=7, seed=5, expected_result_id=result.result_id)
    material = joint(meta, rows, request)
    eta = np.asarray(material["language_linear_predictors"])
    codes = [m["code_id"] for m in term["index_variable_mapping"]]
    deviations = {code: np.full_like(eta, (i * 2 - 1) * 0.7) for i, code in enumerate(codes)}
    meta["specification"]["family_heterogeneity"] = dict(
        coefficient=dict(focal_variable_id=term["variable_id"])
    )
    with pytest.raises(ValueError, match="family coefficients missing"):
        probabilities.summarize_joint_draws(
            meta, rows, material, expected_result_id=result.result_id, seed=5
        )
    material["family_effects"] = dict(
        variable_id=term["variable_id"], deviations={k: v.tolist() for k, v in deviations.items()}
    )
    actual = probabilities.summarize_joint_draws(
        meta, rows, material, expected_result_id=result.result_id, seed=5
    )
    for target in codes:
        global_target = np.asarray(
            material["category_coefficients"][
                next(
                    m["parameter"] for m in term["index_variable_mapping"] if m["code_id"] == target
                )
            ]
        )
        language_probabilities = []
        for j, key in enumerate(material["language_keys"]):
            changed = eta[:, j].copy()
            for row in [r for r in rows if r["language_object_key"] == key]:
                code = row["values"][term["variable_id"]]
                parameter = next(
                    m["parameter"] for m in term["index_variable_mapping"] if m["code_id"] == code
                )
                changed += row["weight"] * (
                    global_target
                    + deviations[target][:, j]
                    - np.asarray(material["category_coefficients"][parameter])
                    - deviations[code][:, j]
                )
            language_probabilities.append(expit(changed))
        found = next(
            v
            for v in actual.categories
            if v.variable_id == term["variable_id"] and v.code_id == target
        )
        assert found.posterior.median == pytest.approx(
            np.median(np.mean(language_probabilities, axis=0))
        )


def test_saved_probability_summary_verifies_consumed_bytes_without_loading_fit(saved, monkeypatch):
    directory, output, view, result = saved
    args = {"expected_input_id": view.input_id, "expected_result_id": result.result_id}
    probabilities.produce_category_probabilities(
        directory, output, **args, draws=7, seed=5, joint_draw_provider=joint
    )
    before = service.read_result_view(directory, output, **args)
    hashed = []
    digest = storage.digest

    def track(path):
        hashed.append(path.name)
        return digest(path)

    monkeypatch.setattr(storage, "digest", track)
    unconsumed = [
        directory / "prepared.rds", output / "fit.rds", output / "progress.json",
        output / "category-probabilities" / "joint-draws.json",
    ]
    for path in unconsumed:
        path.write_bytes(b"deliberately invalid original unconsumed by a summary")

    assert service.read_result_view(directory, output, **args, for_summary=True) == before
    assert {"codebooks.json", "result.json", "contributions.json", "probabilities.json"} <= set(hashed)
    assert not {path.name for path in unconsumed} & set(hashed)
    with pytest.raises(ValueError, match="prepared.rds"):
        service.read_result_view(directory, output, **args)
    with pytest.raises(ValueError, match="fit.rds"):
        service.read_result(output, **args)

    summary = output / "category-probabilities" / "probabilities.json"
    summary.write_bytes(b"invalid consumed summary")
    with pytest.raises(ValueError, match="probabilities.json"):
        service.read_result_view(directory, output, **args, for_summary=True)
