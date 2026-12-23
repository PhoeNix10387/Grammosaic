import json
import math

import numpy as np
import pytest
from scipy.stats import norm

from research_methods.contributions import Contributions, within_between
from research_methods.models import bayesian_regression as br


def test_decompose_measured_units_with_singletons_and_weights():
    x = [[1, 3], [3, 5], [7, 9]]
    d = within_between(x, ["a", "a", "b"], weights=[1, 3, 4])
    np.testing.assert_allclose(d["within"] + d["between"] + d["mean"], x)
    np.testing.assert_allclose(d["within"][2], [0, 0])
    np.testing.assert_allclose(d["mean"], [4.75, 6.75])
    np.testing.assert_allclose(d["group_means"]["a"], [2.5, 4.5])


def test_combined_and_exclusive_contributions_have_different_likelihoods():
    axis = Contributions.align([("language", "a"), ("language", "b")])
    eta = [[-1, 3]]
    for mode, p in [("joint_exposure", 0.7310585786), ("exclusive_candidates", 0.6107577741)]:
        kw = dict(family="bernoulli", interpretation=mode)
        assert axis.expectations(eta, **kw).item() == pytest.approx(p)
        assert axis.log_likelihood(eta, {"language": 1}, **kw).item() == pytest.approx(math.log(p))
        assert axis.log_likelihood(eta, {"language": 0}, **kw).item() == pytest.approx(
            math.log1p(-p)
        )
        assert axis.expectations(eta, family="gaussian", interpretation=mode).item() == 1
        density = axis.log_likelihood(
            eta, {"language": 1}, family="gaussian", sigma=1, interpretation=mode
        )
        assert density.item() == pytest.approx(norm.logpdf(0 if mode == "joint_exposure" else 2))


def test_weighted_candidates_and_extreme_ordered_values():
    keys = [("A", "a"), ("B", "c"), ("A", "b")]
    axis = Contributions.align(keys, weights=dict(zip(keys, [1e308, 1e-150, 1.5e308], strict=True)))
    assert axis.units == ("A", "B")
    assert axis.weights == pytest.approx([0.4, 1, 0.6])
    assert axis.project([1, 2, 6]) == pytest.approx([4, 2])
    x = [[1, 2, 6], [1001, 1002, 1006]]
    options = dict(interpretation="exclusive_candidates", family="ordinal", thresholds=[-2, 1])
    p = axis.expectations(x, **options)
    assert p.shape == (2, 2, 3)
    np.testing.assert_allclose(p.sum(axis=-1), 1)
    f = axis.log_likelihood(x, {"B": "hi", "A": "mid"}, levels=["lo", "mid", "hi"], **options)
    assert np.isfinite(f).all()
    assert math.exp(f[0, 0]) == pytest.approx(p[0, 0, 1])
    assert math.exp(f[0, 1]) == pytest.approx(p[0, 1, 2])
    with pytest.raises(ValueError):
        axis.expectations(x, family="bernoulli", interpretation=None)
    with pytest.raises(ValueError):
        Contributions.align(keys, weights={keys[0]: 2})
    with pytest.raises(ValueError):
        Contributions.align(keys, weights=dict.fromkeys(keys, 0))


def test_relative_weights_same_axes_for_decomposition_and_components(tmp_path):
    keys = [("A", "s"), ("A", "t"), ("B", "b"), ("C", "c"), ("D", "d")]
    rows = [
        dict(language_object_key=k, society_object_key=s, values={"x": v})
        for (k, s), v in zip(keys, [2, 10, 4, 6, 10], strict=True)
    ]
    p = br.GaussianPrior(center=0, sd=1)
    term = br.ContinuousTerm(
        variable_id="x",
        unit="year",
        scale=br.NaturalScale(unit="year", amount=1, reference=0),
        prior=p,
    )
    shared = dict(
        outcome=br.GaussianIdentity(variable_id="Y", unit="mm"),
        outcomes=dict(A=1, B=2, C=3, D=4),
        terms=[term],
        family_roots=dict(A="f", B="f", C="g", D="g"),
        family_effects={"slope_variable": "x", "slope": {"sigma": 0.7}},
        contribution_weights=dict(zip(keys, [1, 3, 1, 1, 1], strict=True)),
        intercept_prior=p,
        decomposition=br.FamilyDecomposition(focal_variable_id="x", between_prior=p),
    )

    def freeze(name, records):
        return json.loads(
            br.freeze_regression_input(tmp_path / name, rows=records, **shared).read_text()
        )

    d = freeze("x.json", rows)
    assert d == freeze("y.json", reversed(rows))
    assert d["weights"] == [0.25, 0.75, 1, 1, 1]
    # Language means 8,4,6,10. Family means 6 and 8. Grand mean 7.
    np.testing.assert_allclose(
        d["design"]["language_matrix"], [[1, 2, -1], [1, -2, -1], [1, -2, 1], [1, 2, 1]]
    )
    assert d["family_effects"]["slope"]["sigma"] == 0.7
    assert "intercept" not in d["family_effects"]
    assert d["aggregation"] == "joint_exposure"
    assert d["exposure_scale"] == "linear_predictor"
    assert d["outcome_observation_count"] == 4 and d["source_contribution_count"] == 5
    assert d["exposure_basis"] is None
    shared["exposure_basis"] = "Quarterly residence visits with the reported durations"
    assert freeze("visits.json", rows)["exposure_basis"] == shared["exposure_basis"]


@pytest.mark.parametrize("unknown", ["   ", np.nan, np.inf, ("north", None)])
def test_unresolved_group_does_not_create_an_apparent_singleton(unknown):
    with pytest.raises(ValueError, match="group membership"):
        within_between([1, 2, 3], ["a", unknown, "a"])


def test_distinct_observed_scopes_are_needed_for_within_language_effects():
    from research_methods.contributions import ScopedObservation, scoped_components

    rows = [
        ScopedObservation("a1", "A", ("v", 1910), ("book",)),
        ScopedObservation("a2", "A", ("w", 1910), ("book",)),
        ScopedObservation("b1", "B", ("v", 1990)),
    ]
    assert scoped_components(rows[1:], [0, 1])["status"] == "no_repeated_language"
    audit = scoped_components(rows, [1, 2, 3])
    assert audit["components"] is None and audit["shared_work_rows"] == {"book": [0, 1]}
    assert audit["unknown_work_rows"] == (2,)
    answer = scoped_components(
        rows,
        [[1, 0], [3, 0], [6, 1]],
        comparability="distinct cited interviews with the same instrument",
        weights=[1, 3, 4],
    )
    np.testing.assert_allclose(answer["components"]["within"], [[-1.5, 0], [0.5, 0], [0, 0]])
    np.testing.assert_allclose(
        answer["components"]["between"], [[-1.75, -0.5], [-1.75, -0.5], [1.75, 0.5]]
    )
    np.testing.assert_array_equal(answer["within_variation"], [True, False])
    assert answer["within_languages"] == ("A",)
    assert answer["between_variation"].all()
    with pytest.raises(ValueError, match="same original"):
        scoped_components([rows[0]] * 15, [1] * 15, comparability="different societies")
    with pytest.raises(ValueError, match="repeated accounts"):
        scoped_components([*rows, ScopedObservation("a3", "A", ("v", 1910))], [1, 0, 0, 1])
