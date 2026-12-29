import json
import math

import numpy as np
import pytest

from research_methods import (
    fit_reduction_values,
    formula,
    inverse_empirical_quantile,
    numerical_value,
    project_reduction_values,
    weighted_distribution,
)


def test_population_pca_projection_and_sign():
    columns = {"a": [1, 2, 3], "b": [2, 4, 6]}
    fit = fit_reduction_values(columns, [True, True], algorithm="pca")
    assert fit["eigenvalues"] == pytest.approx([2])
    assert fit["features"][0]["scale"] == pytest.approx(math.sqrt(2 / 3))
    axis = np.array(fit["components"][0])
    assert axis[np.argmax(abs(axis))] > 0
    scores = [
        project_reduction_values(dict(zip(columns, row, strict=True)), fit)[0]
        for row in zip(*columns.values(), strict=True)
    ]
    assert scores == pytest.approx([-math.sqrt(3), 0, math.sqrt(3)])
    json.dumps(fit, allow_nan=False)


@pytest.mark.parametrize(
    "algorithm,kinds,columns,total",
    [
        ("mca", [False, False], {"a": ["x", "y", "x", "y"], "b": ["u", "u", "v", "v"]}, 1),
        ("famd", [True, False], {"a": [1, 2, 3, 4], "b": ["u", "u", "v", "v"]}, 2),
    ],
)
def test_mixed_and_categorical_inertia(algorithm, kinds, columns, total):
    fit = fit_reduction_values(columns, kinds, algorithm=algorithm)
    assert fit["total_inertia"] == pytest.approx(total)
    with pytest.raises(ValueError, match="unseen_category"):
        project_reduction_values({"a": 2 if kinds[0] else "x", "b": "new"}, fit)


@pytest.mark.parametrize("values", [[1, 1], [1, float("inf")], [None, 2]])
def test_pca_invalid_inputs(values):
    with pytest.raises(ValueError):
        fit_reduction_values({"a": values, "b": [1, 2]}, [True, True], algorithm="pca")


def test_fixed_transforms_and_formula():
    assert numerical_value("affine", 3, multiplier=2, offset=-1) == 5
    assert [numerical_value("bin", v, cutpoints=[0, 10]) for v in [-1, 0, 1, 10, 11]] == [
        "1",
        "1",
        "2",
        "2",
        "3",
    ]
    assert numerical_value("numeric", 100, function="log10") == 2
    with pytest.raises(ValueError):
        numerical_value("numeric", 0)
    assert formula("(x2-x1)**2/2", 2)([2, 6]) == 8
    for expression in ['__import__("os")', "x3", "x1[0]", "9" * 400]:
        with pytest.raises(ValueError):
            formula(expression, 2)


def test_weighted_population_and_empirical_quantile():
    result = weighted_distribution("continuous", [(0, 0.5), (4, 1.5)])
    assert result["numeric"] == {
        "minimum": 0,
        "maximum": 4,
        "q25": 0,
        "median": 4,
        "q75": 4,
        "mean": 3,
        "standard_deviation": math.sqrt(3),
    }
    assert sum(b["weight"] for b in result["histogram"]) == 2
    assert inverse_empirical_quantile([], 0.5) is None
    empty = weighted_distribution("continuous", [])
    assert empty["histogram"] == []
    assert all(v is None for v in empty["numeric"].values())


def test_empirical_quantile_is_independent_of_weight_units():
    for scale in (1.0, 1e-14, 1e100):
        rows = [(0, scale), (10, 9 * scale)]
        assert weighted_distribution("continuous", rows)["numeric"]["median"] == 10
        assert inverse_empirical_quantile(rows, 0.1) == 0


def test_equal_group_median_is_invariant_to_dividing_a_group_into_many_members():
    for n in (1, 500, 2000, 5000):
        for small, big in ((0, 1), (1, 0)):
            rows = [(big, 1 / n)] * n + [(small, 1)]
            result = weighted_distribution("continuous", rows)
            assert result["numeric"]["median"] == 0
            assert result["numeric"]["mean"] == 0.5
            assert result["weight"] == sum(b["weight"] for b in result["histogram"]) == 2
            table = weighted_distribution("ordinal", rows, category_order=[0, 1])
            assert [r["cumulative_proportion"] for r in table["categories"]] == [0.5, 1.0]
    for p in (-0.1, 1.1, math.nan):
        with pytest.raises(ValueError, match="probability"):
            inverse_empirical_quantile([(1, 1)], p)


def test_histogram_assigns_exact_reported_cut_to_upper_bin():
    rows = [(v, 1) for v in (0.1, 0.25, 0.25, 0.4)]
    lower, upper = weighted_distribution("continuous", rows)["histogram"]
    assert lower["upper"] == upper["lower"] == 0.25
    assert (lower["weight"], upper["weight"]) == (1, 3)


def test_display_order_cannot_change_ordinal_cumulative_proportions():
    rows = [("low", 1), ("high", 3)]
    result = weighted_distribution(
        "ordinal", rows, display_order=["high", "low"], category_order=["low", "high"]
    )
    assert [(c["code"], c["cumulative_proportion"]) for c in result["categories"]] == [
        ("high", 1.0),
        ("low", 0.25),
    ]


def test_category_order_is_explicit_scientific_input():
    rows = [("a", 1), ("b", 3), ("z", 0)]
    result = weighted_distribution("ordinal", rows, display_order=["b", "a"])
    assert [c["code"] for c in result["categories"]] == ["b", "a", "z"]
    assert all(c["cumulative_proportion"] is None for c in result["categories"])
    result = weighted_distribution(
        "ordinal", rows, category_labels={"b": "B"}, category_order=["a", "b"]
    )
    assert result["categories"][0]["cumulative_proportion"] == 0.25
    assert result["categories"][1]["label"] == "B"
    assert weighted_distribution("nominal", [])["categories"] == []


def test_composite_stable_sum_and_binary_validation():
    from research_methods import composite_value

    assert composite_value("count", iter([1, 1, 0])) == 2
    assert composite_value("weighted_mean", iter([2, 6]), weights=iter([3, 1])) == 3
    assert composite_value("sum", [1e16, 1, -1e16]) == 1
    assert composite_value("weighted_mean", [2, 6], weights=[3, 1]) == 3
    assert composite_value("count", [1, 0, 1]) == 2
    assert composite_value("any", [0, 1]) == "1"
    assert composite_value("all", [0, 1]) == "0"
    with pytest.raises(ValueError, match="binary_inputs_required"):
        composite_value("count", [0, 2])


def test_contingency_denominators_and_empty_cells():
    from research_methods import weighted_contingency

    cells = weighted_contingency(
        [("a", "x", 1), ("a", "y", 3), ("b", "x", 2)], ["b", "a"], ["y", "x"]
    )
    assert cells[0]["weight"] == 0
    assert cells[1]["joint_proportion"] == pytest.approx(1 / 3)
    assert cells[1]["row_proportion"] == 1
    assert cells[1]["column_proportion"] == pytest.approx(2 / 3)
    assert weighted_contingency([], ["a"], ["x"])[0]["joint_proportion"] is None


def test_cell_and_margins_preserve_input_positions_weights_and_zeros():
    from research_methods import WeightedContingency

    data = [("a", "x", 0.25), ("a", "y", 0.75), ("b", "x", 2), ("a", "x", 0)]
    t = WeightedContingency(iter(data))
    assert t.indices(row="a", column="x") == (0, 3)
    assert t.indices(row="a") == (0, 1, 3)
    assert t.indices(column="x") == (0, 2, 3)
    assert list(t.indices()) == list(range(4))
    point = t.cell("a", "x")
    assert point == t.table()[0]
    assert point["weight"] == 0.25
    assert point["row_proportion"] == 0.25
    assert point["column_proportion"] == pytest.approx(1 / 9)
    assert point["joint_proportion"] == pytest.approx(1 / 12)
    assert t.indices(row="b", column="y") == ()
    assert t.cell("b", "y")["row_proportion"] == 0
    assert t.cell("empty", "y")["row_proportion"] is None
    assert t.cell("empty", "y")["column_proportion"] == 0
    assert WeightedContingency([("a", "x", 0)]).cell("a", "x")["joint_proportion"] is None


def test_single_cell_needs_no_cartesian_expansion_and_is_order_invariant():
    from research_methods import WeightedContingency

    data = [(str(i), str(i), 0.1) for i in range(10_000)] + [("0", "0", 1e12)]
    for rows in (data, reversed(data)):
        t = WeightedContingency(rows)
        assert t.total == 1e12 + 1000
        assert t.cell("0", "0")["weight"] == 1e12 + 0.1
        assert t.cell("0", "0")["row_proportion"] == 1
        assert t.cell("0", "1")["joint_proportion"] == 0
        assert t.cell(0, 0)["weight"] == 0


@pytest.mark.parametrize("rows", [[(1, -1)], [(1, float("nan"))], [(float("inf"), 1)]])
def test_distribution_rejects_invalid_scientific_inputs(rows):
    with pytest.raises(ValueError):
        weighted_distribution("continuous", rows)


def test_zero_weights_and_explicit_empty_labels():
    result = weighted_distribution("nominal", [("a", 0)], category_labels={"a": ""})
    assert result["categories"][0]["label"] == ""
    assert result["categories"][0]["proportion"] is None


def test_zero_mass_cannot_define_a_numeric_range_or_quantile():
    values = [(-90, 0), (1, 1), (2, 1), (90, 0)]
    supported = weighted_distribution("continuous", values[1:3])
    measured = weighted_distribution("continuous", values)
    assert measured["valid_units"] == 4
    assert measured["numeric"] == supported["numeric"]
    assert measured["histogram"] == supported["histogram"]
    assert inverse_empirical_quantile(values, 0) == 1
    assert inverse_empirical_quantile([(1, 1), (2, 1e-18)], 1) == 2
    assert inverse_empirical_quantile([(99, 0)], 0.5) is None
    empty = weighted_distribution("continuous", [(99, 0)])
    assert empty["valid_units"] == 1 and not empty["histogram"]
    assert all(v is None for v in empty["numeric"].values())


def test_partial_or_duplicate_ranks_do_not_define_a_cumulative_distribution():
    for order in ([], ["low"], ["low", "high", "low"]):
        result = weighted_distribution("ordinal", [("high", 2), ("low", 1)], category_order=order)
        assert len(result["categories"]) == 2
        assert all(c["cumulative_proportion"] is None for c in result["categories"])


def test_table_orders_cannot_duplicate_or_silently_hide_observations():
    from research_methods import weighted_contingency

    result = weighted_contingency([("a", "x", 1), ("b", "y", 2)], ["a", "a"], iter(["x", "x"]))
    assert [(c["row"], c["column"]) for c in result] == [
        ("a", "x"),
        ("a", "y"),
        ("b", "x"),
        ("b", "y"),
    ]
    assert sum(c["joint_proportion"] for c in result) == pytest.approx(1)
    for mass in (-0.5, float("inf"), float("nan")):
        with pytest.raises(ValueError, match="weights"):
            weighted_contingency([("a", "x", mass)], ["a"], ["x"])
