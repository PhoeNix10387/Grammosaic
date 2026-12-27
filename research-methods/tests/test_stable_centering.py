"""Check identities both at zero variation and for representable shifts and increments."""

import json
import math

import numpy as np
import pytest

from research_methods.centering import fit_center
from research_methods.contributions import Contributions, within_between
from research_methods.descriptive import weighted_distribution
from research_methods.diagnostics import replication_checks
from research_methods.models import bayesian_regression as br
from research_methods.reduction import fit_reduction_values, project_reduction_values
from research_methods.sensitivity import compare_sensitivity

PRIOR = br.GaussianPrior(center=0, sd=1)
RAW = br.NaturalScale(reference=0, amount=1, unit="m")


def fixed(columns, scale=RAW, **options):
    terms = [
        br.ContinuousTerm(variable_id=name, unit="m", scale=scale, prior=PRIOR) for name in columns
    ]
    rows = [
        dict(language_object_key=str(i), values=dict(zip(columns, row, strict=True)))
        for i, row in enumerate(zip(*columns.values(), strict=True))
    ]
    return br.build_predictors(terms, rows, intercept_prior=PRIOR, **options)


def checks(x):
    locations = {i: (0, i) for i in range(len(x))}
    return replication_checks(
        dict(enumerate(x)), [[0.1] * len(x), x], list(range(len(x))), locations=locations
    )


@pytest.mark.parametrize("n", [3, 7, 30])
def test_exact_constants_produce_no_dispersion_in_any_representation(n):
    x = [0.1] * n
    summary = weighted_distribution("continuous", [(0.1, 1)] * n)["numeric"]
    assert summary["mean"] == 0.1 and summary["standard_deviation"] == 0
    assert checks(x)["overall"]["observed"] == 0.1
    spatial = checks(x)["spatial"]
    assert spatial["observed"] is None and spatial["undefined_draws"] == 2
    with pytest.raises(ValueError, match="x is constant"):
        fit_reduction_values({"x": x, "y": range(n)}, [True, True], algorithm="pca")
    for scale in [RAW, br.WeightedSD()]:
        blocked = fixed({"x": x}, scale)
        assert blocked["design"] is None
        assert blocked["issues"][0].code == "zero_variance"
        assert blocked["issues"][0].variable_id == "x"
    assert Contributions.align([("a", i) for i in range(n)]).project(x)[0] == 0.1
    split = within_between(x, [i % 2 for i in range(n)], weights=range(1, n + 1))
    np.testing.assert_array_equal(split["between"], 0)
    np.testing.assert_array_equal(split["within"], 0)


@pytest.mark.parametrize("origin,step", [(0, 1e-200), (1e15, 0.125), (1e9, 1)])
def test_scaled_and_translated_increments_are_real(origin, step):
    # The shifted mean can lie between adjacent floats on the original scale.
    y = [0, 1, 3]
    x = [origin + step * v for v in y]
    expected = (np.asarray(y) - np.mean(y)) / np.std(y)
    summary = weighted_distribution("continuous", [(v, 1) for v in x])["numeric"]
    assert summary["standard_deviation"] / step == pytest.approx(math.sqrt(14) / 3)
    spatial = checks(x)["spatial"]
    assert spatial["observed"] == pytest.approx(-0.5)
    assert spatial["defined_draws"] == spatial["undefined_draws"] == 1
    fit = fit_reduction_values({"x": x, "y": y}, [True, True], algorithm="pca")
    assert fit["eigenvalues"] == pytest.approx([2])
    saved = json.loads(json.dumps(fit, allow_nan=False))
    scores = [project_reduction_values(dict(x=v, y=t), saved)[0] for v, t in zip(x, y, strict=True)]
    np.testing.assert_allclose(scores, math.sqrt(2) * expected)
    standardized = fixed({"x": x}, br.WeightedSD())
    np.testing.assert_allclose(np.asarray(standardized["design"]["matrix"])[:, 1], expected)
    natural = fixed({"x": x})
    assert natural["design"]["rank"] == 2
    assert natural["planned_contrasts"][0]["identified_by_fixed_design"]
    assert [row[1] for row in natural["design"]["matrix"]] == x
    aliased = fixed({"x": x, "y": y})
    assert aliased["design"]["rank"] == 2
    assert not any(c["identified_by_fixed_design"] for c in aliased["planned_contrasts"])
    json.dumps(aliased["design"], allow_nan=False)


def test_diagnostic_condition_number_reveals_translation_without_rewriting_priors():
    original = fixed({"x": list(range(8))})
    shifted = fixed({"x": [1e9 + i for i in range(8)]})
    left, right = original["design"], shifted["design"]
    assert left["rank"] == right["rank"] == 2
    assert left["diagnostic_condition_number"] == pytest.approx(
        right["diagnostic_condition_number"]
    )
    assert left["condition_number"] < 10 < 1e15 < right["condition_number"]
    assert left["prior_covariance"] == right["prior_covariance"]
    assert left["prior_mean"] == right["prior_mean"]
    assert original["planned_contrasts"] == shifted["planned_contrasts"]


def test_family_components_and_contrasts_keep_sub_unit_differences():
    families = ["a", "a", "b", "b"]
    for origin, step in [(0, 1e-200), (1e15, 0.125)]:
        x = [origin + i * step for i in range(4)]
        fit = fixed(
            {"x": x},
            decomposition={"focal_variable_id": "x", "between_prior": PRIOR},
            family_roots=dict(zip("0123", families, strict=True)),
        )
        support = fit["design"]["family_decomposition"]
        assert support["within_rank"] == support["between_rank"] == 1
        np.testing.assert_allclose(
            np.asarray(support["within_values"])[:, 0] / step, [-0.5, 0.5, -0.5, 0.5]
        )
        rows = [
            dict(unit_key=str(i), value=v, weight=1, group=families[i]) for i, v in enumerate(x)
        ]
        sensitivity = compare_sensitivity(rows, {}, target_key="x", contrast=("a", "b"))
        assert sensitivity["baseline"]["estimate"] / step == pytest.approx(2)


def test_anchor_choice_is_order_independent_and_ignores_zero_mass_rows():
    left = fit_center([2, 1, -1, 0], [1, 1, 1, 0])
    right = fit_center([-1, 1, 2])
    assert left == right
    assert fit_center([-1e16, 1, 1e16]).mean == 1 / 3


def test_unequal_family_sizes_do_not_create_a_between_family_effect_from_roundoff():
    x = [0.1, 0.2, 0.3] * 8
    result = fixed(
        {"x": x},
        decomposition={"focal_variable_id": "x", "between_prior": PRIOR},
        family_roots={str(i): "a" if i < 3 else "b" for i in range(len(x))},
    )
    support = result["design"]["family_decomposition"]
    assert support["within_rank"] == 1
    assert support["between_rank"] == 0
    assert support["full_fixed_design_rank"] == result["design"]["rank"] == 2
