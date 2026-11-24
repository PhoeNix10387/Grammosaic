"""Controlled two-level predictions use synthetic paired draws only."""

import numpy as np
import pytest
from scipy.special import expit

from grammosaic.modeling.methods.category_probabilities import summarize_joint_draws
from research_methods.models.binary.decomposition_probabilities import validate_saved_definitions


def fixture():
    keys = ["a", "b", "c", "d"]
    scale = dict(reference=10.0, amount=2.0)
    d = dict(
        focal_variable_id="x",
        kind="continuous",
        language_keys=keys,
        language_family_roots=["f", "f", "g", "g"],
        within_parameters=["beta:x"],
        between_parameters=["beta_between:x"],
        within_values=[[-1.0], [1.0], [-2.0], [2.0]],
        between_values=[[-3.0], [-3.0], [3.0], [3.0]],
        overall_mean=[0.0],
        resolved_scale=scale,
        family_support=[],
        within_information_reason=None,
        between_information_reason=None,
    )
    meta = dict(
        input_id="i",
        specification=dict(family_decomposition=dict(focal_variable_id="x")),
        terms=[dict(variable_id="x", kind="continuous", unit="years", resolved_scale=scale)],
        counts=dict(languages=4, contributions=4),
        design=dict(family_decomposition=d),
    )
    rows = [dict(language_object_key=k, weight=1.0, values=dict(x=1.0)) for k in keys]
    joint = dict(
        input_id="i",
        result_id="r",
        seed=5,
        complete_joint=True,
        language_keys=keys,
        language_linear_predictors=np.zeros((3, 4)).tolist(),
        category_coefficients={},
        continuous_coefficients={"beta:x": [0.5, 1.0, 2.0], "beta_between:x": [-1.0, -2.0, -3.0]},
        sampling=dict(method="synthetic"),
    )
    return meta, rows, joint


@pytest.mark.parametrize("varying", [False, True])
def test_two_levels_freeze_other_component_and_pair_draws(varying):
    meta, rows, joint = fixture()
    if varying:
        meta["specification"]["family_heterogeneity"] = dict(
            coefficient=dict(focal_variable_id="x")
        )
        joint["family_effects"] = dict(
            variable_id="x", deviations=dict(slope=np.full((3, 4), 0.7).tolist())
        )
    result = summarize_joint_draws(meta, rows, joint, expected_result_id="r", seed=5)
    assert [c.estimand for c in result.continuous] == ["within_family", "between_family"]
    for curve, observed, slopes in zip(
        result.continuous,
        [[-1, 1, -2, 2], [-3, -3, 3, 3]],
        [[0.5, 1.0, 2.0], [-1.0, -2.0, -3.0]],
        strict=True,
    ):
        offset = 0 if curve.estimand == "within_family" else 10
        slope = np.asarray(slopes) + (0.7 if varying and offset == 0 else 0)
        p = [
            expit(slope[:, None] * ((v - offset) / 2 - np.asarray(observed))).mean(axis=1)
            for v in [curve.q25, curve.q75]
        ]
        assert curve.difference.q025 == pytest.approx(np.quantile(p[1] - p[0], 0.025))
        assert curve.reference_language_keys == joint["language_keys"]
    validate_saved_definitions(meta, result)
    result.continuous[0].fixed_conditions = "changed"
    with pytest.raises(ValueError, match="definitions"):
        validate_saved_definitions(meta, result)


def test_no_within_information_returns_reason_without_curve():
    meta, rows, joint = fixture()
    d = meta["design"]["family_decomposition"]
    d["within_values"] = [[0.0]] * 4
    d["within_information_reason"] = "No within variation"
    result = summarize_joint_draws(meta, rows, joint, expected_result_id="r", seed=5)
    assert [c.estimand for c in result.continuous] == ["between_family"]
    assert result.unavailable[0]["reason"] == "No within variation"


def test_category_focus_is_explicitly_unavailable_not_full_replacement():
    meta, rows, joint = fixture()
    meta["design"]["family_decomposition"]["kind"] = "nominal"
    joint["category_coefficients"] = joint.pop("continuous_coefficients")
    joint["continuous_coefficients"] = {}
    result = summarize_joint_draws(meta, rows, joint, expected_result_id="r", seed=5)
    assert not result.categories and not result.differences and not result.continuous
    assert result.unavailable[0]["estimand"] == "composition_transfer"
    validate_saved_definitions(meta, result)


def test_missing_between_draws_rejected_even_without_between_variation():
    meta, rows, joint = fixture()
    meta["design"]["family_decomposition"]["between_values"] = [[0.0]] * 4
    del joint["continuous_coefficients"]["beta_between:x"]
    with pytest.raises(ValueError, match="coefficient dimensions"):
        summarize_joint_draws(meta, rows, joint, expected_result_id="r", seed=5)


def test_saved_decomposition_read_validates_definitions_without_recalculation(
    tmp_path, monkeypatch
):
    import json

    from grammosaic.modeling.methods import category_probabilities as probabilities
    from grammosaic.modeling.methods import relationship_runtime as storage

    meta, rows, joint = fixture()
    input_dir, result_dir = tmp_path / "input", tmp_path / "result"
    input_dir.mkdir()
    result_dir.mkdir()
    (input_dir / "input.json").write_text(json.dumps(meta))
    monkeypatch.setattr(probabilities, "_bindings", lambda *args: (meta, rows, {}, None))
    actual = probabilities.produce_category_probabilities(
        input_dir,
        result_dir,
        expected_input_id="i",
        expected_result_id="r",
        draws=3,
        seed=5,
        joint_draw_provider=lambda *args: joint,
    )
    assert actual.status == "complete" and len(actual.result.continuous) == 2
    monkeypatch.setattr(
        probabilities,
        "summarize_joint_draws",
        lambda *args, **kwargs: pytest.fail("Read recalculated"),
    )
    assert (
        probabilities.read_category_probabilities(
            input_dir, result_dir, expected_input_id="i", expected_result_id="r"
        )
        == actual
    )
    path = result_dir / "category-probabilities" / "probabilities.json"
    changed = json.loads(path.read_text())
    changed["continuous"][0]["support"]["reference_policy"] = "changed"
    storage.save(path, changed)
    storage._seal(path.parent, probabilities.VERSION)
    with pytest.raises(ValueError, match="definitions"):
        probabilities.read_category_probabilities(
            input_dir, result_dir, expected_input_id="i", expected_result_id="r"
        )
