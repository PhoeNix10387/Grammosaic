"""Independent finite examples of crossed scores and keyed covariance propagation."""

import math

import numpy as np
import pytest

from research_methods.completion import Population
from research_methods.completion_analysis import analyze
from research_methods.dependence.inference import ClusterDesign, variance_projection
from research_methods.dependence.phylogeny import bm_branch_basis


def test_cluster_intersection_includes_correction_per_term_and_all_replicates():
    plan = ClusterDesign(["a", "a", "b", "b"], [1, 2, 1, 2])
    assert plan.counts == (2, 2, 4)
    assert len(plan.references) == 2
    a = np.array([1, 1, -1, -1], float)
    v = 2 * (2**2 + (-2) ** 2) + 0 - (4 / 3) * 4
    assert plan.variance(a) == (pytest.approx(v), 1, None)
    samples = np.array([a, 1e-20 * a, [1, -1, -1, 1], np.zeros(4)]).T
    u = plan.variances(samples)
    np.testing.assert_allclose(u[:2], [v, v * 1e-40], rtol=1e-14, atol=0)
    assert np.isnan(u[2:]).all()
    assert plan.variance(samples[:, 2]) == (None, 1, "invalid_sampling_variance")
    one = ClusterDesign([0] * 4, list("abcd"))
    assert one.variance(a) == (None, None, "insufficient_groups")
    assert plan.concentration([1, 2, 1, 0])[0] == {
        "groups": 2,
        "positive_groups": 2,
        "largest_share": 0.75,
        "squared_shares": 0.625,
    }
    with pytest.raises(ValueError):
        ClusterDesign(["a", "b"], ["x"])
    for key in [None, "", " ", np.nan]:
        with pytest.raises(ValueError):
            ClusterDesign(["a", key])


def test_nested_cluster_cancels_its_intersection_and_reordering_does_not_change_inference():
    x = np.array([0.1, -0.3, 0.4, -0.2])
    area = np.array(["N", "N", "S", "S"])
    for p in [np.arange(4), np.array([3, 0, 2, 1])]:
        expected = ClusterDesign(area).variance(x)
        plan = ClusterDesign(area[p], np.array([1, 1, 3, 4])[p])
        assert plan.variance(x[p]) == pytest.approx(expected)
        assert ClusterDesign(area, area).variance(x) == pytest.approx(expected)


def test_crossed_groups_preserve_a_single_outcome_through_member_expansion():
    records = [
        dict(unit_id=str(i), target=i // 2, status="observed", region=i % 2) for i in range(4)
    ]
    frame = Population.from_rows(records, kind="binary", levels=[0, 1])
    plan = frame.complete_case()
    contributions = [
        dict(unit_id=str(i), member_id=f"{i}-{j}", society=i, language=j)
        for i in range(4)
        for j in range(2)
    ]
    options = dict(estimand="mean", event=1, cluster=("society", "language"), members=contributions)
    fit = analyze(plan, **options)
    assert fit.summary["estimate"] == 0.5
    assert fit.sets[0].df == 1
    assert fit.sets[0].variance == pytest.approx(
        4 / 3 * 4 * (1 / 8) ** 2 - 8 / 7 * 8 * (1 / 16) ** 2
    )
    assert any("10.1198/jbes" in r["url"] for r in fit.references)
    for key in ("society", "language"):
        contributions[0][key] = None
        assert analyze(plan, **options).summary["status"] == "point_only"
        contributions[0][key] = 0
    contributions[0]["society"] = 100
    bad = analyze(plan, **options)
    assert bad.summary["estimate"] == 0.5 and bad.summary["interval"] is None
    assert bad.sets[0].problem == "unlinked_repeated_outcome"
    with pytest.raises(ValueError, match="distinct"):
        analyze(plan, estimand="mean", event=1, cluster=["region", "region"])


def test_response_rate_derivative_is_not_assigned_to_an_arbitrary_expanded_cluster():
    records = [
        dict(
            unit_id=str(i),
            target=i % 2 if i < 6 else None,
            status="observed" if i < 6 else "missing",
            post=0,
            s=i,
            lang=i // 2,
        )
        for i in range(8)
    ]
    plan = Population.from_rows(records, kind="binary", levels=[0, 1]).weighted(by=["post"])
    opts = dict(estimand="mean", event=1, cluster=("s", "lang"))
    base = analyze(plan, **opts)
    assert base.summary["estimate"] == 0.5
    rows = [dict(r, member_id=str(r["s"])) for r in records] + [
        dict(records[0], member_id="alt", lang=7)
    ]
    result = analyze(plan, members=rows, **opts)
    assert result.sets[0].problem == "ambiguous_response_cluster"
    assert result.summary["interval"] is None


def test_signed_contrast_shared_root_correct_tree_order_and_geography():
    basis = bm_branch_basis(
        {k: [("root", 0), ("m", 1), (k, 2)] for k in "ab"},
        dict(a=2, b=2),
        [dict(phylogeny_reference_id="edge:" + k, donor_glottocode=k) for k in "baa"],
    )
    geo = {"x": (0, 179), "y": (0, -179), "z": (0, 179)}
    opts = dict(
        independent=0.5,
        grouped={"family": (0.2, dict(x="f", y="f", z="f"))},
        spatial=(0.1, 500, geo),
        phylogeny=(0.2, ["y", "z", "x"], basis),
    )
    check = variance_projection(dict(x=0.5, y=-1, z=0.5), **opts)
    assert check["terms"]["family"]["projected"] == 0
    assert check["terms"]["phylogeny"]["projected"] == pytest.approx(0.2)
    expected = 0.75 + 0.2 + 0.2 * (1 - math.exp(-math.radians(2) * 6371.0088 / 500))
    assert check["variance"] == pytest.approx(expected)
    assert check["ratio"] == pytest.approx(expected / 1.5)
    assert len(check["method_references"]) == 2
    assert variance_projection(dict(y=-1, z=0.5, x=0.5), **opts)["variance"] == pytest.approx(
        expected
    )
    with pytest.raises(ValueError, match="same contribution"):
        variance_projection(dict(x=0.5, y=-1), spatial=opts["spatial"])
    with pytest.raises(ValueError, match="exactly once"):
        variance_projection(dict(x=0.5, y=-1, z=0.5), phylogeny=(1, ["x", "x", "z"], basis))
    with pytest.raises(ValueError, match="positive exponential"):
        variance_projection({"x": 1}, spatial=(1, 0, {"x": (0, 0)}))
    with pytest.raises(ValueError, match="nonnegative"):
        variance_projection({"x": 1}, independent=-1)


def test_aggregate_concentration_is_distinct_from_assumed_covariance():
    coefficients = {"a": 0.5, "b": 0.5}
    grouped = {"language": (0.5, {"a": "same", "b": "same"})}
    x = variance_projection(coefficients, independent=0.5, grouped=grouped)
    assert x["diagonal_only"] == 0.5 and x["ratio"] == 1.5
    assert x["interpretation"] == "sensitivity_under_supplied_covariance"
    assert variance_projection(dict(a=1, b=-1), grouped=grouped)["variance"] == 0


def test_composite_groups_require_known_components():
    assert ClusterDesign([("a", 0), ("b", 0), ("a", 0)]).counts == (2,)
    for missing in [None, " ", np.nan, np.inf, np.datetime64("NaT", "ns"), []]:
        with pytest.raises(ValueError, match="nonmissing cluster"):
            ClusterDesign([("a", 0), ("a", missing)])
    pd = pytest.importorskip("pandas")
    with pytest.raises(ValueError, match="nonmissing cluster"):
        ClusterDesign([1, pd.NA])
