"""Controlled two-level predictions use synthetic paired draws only."""

import numpy as np
import pytest
from scipy.special import expit

from research_methods.models.binary.decomposition_probabilities import validate_saved_definitions
from research_methods.models.binary.probabilities import summarize_joint_draws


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


def test_category_and_continuous_changes_keep_draw_pairing_and_language_weights():
    meta = dict(
        input_id="i",
        specification={},
        counts=dict(languages=2, contributions=3),
        terms=[
            dict(
                variable_id="c",
                representation="index_variables",
                index_variable_mapping=[
                    dict(code_id="a", parameter="u:a"),
                    dict(code_id="b", parameter="u:b"),
                ],
            ),
            dict(
                variable_id="x",
                parameter="beta",
                unit="years",
                resolved_scale=dict(reference=0.0, amount=2.0),
            ),
        ],
    )
    rows = [
        dict(language_object_key=k, weight=w, values=dict(c=c, x=x))
        for k, w, c, x in [("a", 0.5, "a", 0.0), ("a", 0.5, "b", 4.0), ("b", 1.0, "b", 8.0)]
    ]
    eta = np.array([[0.0, 1.0], [1.0, -1.0], [2.0, 0.0]])
    a, b, slope = np.array([-1.0, 0.0, 1.0]), np.array([1.0, 0.0, -1.0]), np.array([0.5, 1.0, 2.0])
    joint = dict(
        input_id="i",
        result_id="r",
        seed=5,
        complete_joint=True,
        language_keys=["a", "b"],
        language_linear_predictors=eta.tolist(),
        category_coefficients={"u:a": a.tolist(), "u:b": b.tolist()},
        continuous_coefficients={"beta": slope.tolist()},
        sampling={},
    )
    result = summarize_joint_draws(meta, rows, joint, expected_result_id="r", seed=5)
    meaning = result.provenance["quantity_semantics"]
    assert meaning["category_probability"]["aggregation"] == "equal_weight_mean_over_languages_within_each_draw"
    assert meaning["category_probability_difference"]["direction"] == "to_minus_from"
    assert meaning["posterior_summary"]["point_statistic"] == "median"
    pa = expit(eta - np.column_stack([0.5 * (a + b), b]) + a[:, None]).mean(axis=1)
    pb = expit(eta - np.column_stack([0.5 * (a + b), b]) + b[:, None]).mean(axis=1)
    assert result.differences[0].posterior.mean == pytest.approx((pb - pa).mean())
    curve = result.continuous[0]
    assert (curve.q25, curve.q75) == (0.0, 8.0)
    p0 = expit(eta + slope[:, None] * (0.0 - np.array([1.0, 4.0]))).mean(axis=1)
    p8 = expit(eta + slope[:, None] * (4.0 - np.array([1.0, 4.0]))).mean(axis=1)
    assert curve.difference.mean == pytest.approx((p8 - p0).mean())
    assert result.draws == 3


def test_independent_probability_import_has_no_application_dependency():
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; "
            "from research_methods.models.binary import posterior, probabilities; "
            "assert not any(n == 'grammosaic' or n.startswith('grammosaic.') "
            "or n == 'research_data' or n.startswith('research_data.') "
            "for n in sys.modules)",
        ],
        check=True,
    )
