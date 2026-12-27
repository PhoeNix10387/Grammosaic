"""Independent selectors and round trips for codes with identical display text."""

import json
import math
from decimal import Decimal

import numpy as np
import pytest

from research_methods.contrast_support import concentration, observed_sides, work_overlap
from research_methods.contributions import Contributions, within_between
from research_methods.dependence.inference import ClusterDesign, variance_projection
from research_methods.descriptive import WeightedContingency, weighted_distribution
from research_methods.diagnostics import inclusion_outcomes, replicate, replication_checks
from research_methods.measurement_values import _cluster_key
from research_methods.posterior import observation_draws, ordinal_log_likelihood
from research_methods.reduction import fit_reduction_values, project_reduction_values
from research_methods.robustness import group_contrasts
from research_methods.sensitivity import compare_sensitivity

LEVELS = [1, "1", True, 1.0]


@pytest.mark.parametrize("interpretation", ["joint_exposure", "exclusive_candidates"])
def test_observed_ordinal_labels_survive_both_likelihood_paths(interpretation):
    observed = [1, "1"]
    ll = ordinal_log_likelihood([[10, -10]], observed, thresholds=[0], levels=observed)
    np.testing.assert_allclose(ll, -math.log1p(math.exp(10)))
    axis = Contributions.align([("A", "a"), ("B", "b"), ("A", "c")])
    projected = axis.log_likelihood(
        [[10, -10, 10]],
        dict(zip(axis.units, observed, strict=True)),
        family="ordinal",
        thresholds=[0],
        levels=observed,
        interpretation=interpretation,
    )
    np.testing.assert_allclose(projected, ll)


def test_ordinal_simulation_preserves_native_levels_and_observation_alignment():
    eta = [[-1500, -500, 500, 1500]]
    options = dict(levels=LEVELS, thresholds=[-1000, 0, 1000])
    draws = replicate(eta, family="ordinal", seed=10, **options)
    assert list(map(type, draws[0])) == [int, str, bool, float]
    assert list(map(type, observation_draws(draws, LEVELS, LEVELS[::-1])[0])) == [
        float,
        bool,
        str,
        int,
    ]
    np.testing.assert_allclose(ordinal_log_likelihood(eta, draws[0], **options), 0, atol=1e-150)
    with pytest.raises(ValueError, match="Unmapped"):
        ordinal_log_likelihood([[0]], [True], levels=[1, 2], thresholds=[0])
    with pytest.raises(ValueError, match="missing"):
        observation_draws([[1]], [True], [1])
    with pytest.raises(ValueError, match="distinct"):
        replicate([[0]], family="ordinal", seed=10, levels=[1, np.int64(1)], thresholds=[0])


def test_rank_labels_and_cell_positions_are_keyed_by_type():
    table = weighted_distribution(
        "ordinal",
        [(x, i) for i, x in enumerate(LEVELS, 1)],
        category_order=LEVELS,
        category_labels={1: "integer", "1": "text"},
    )["categories"]
    assert [type(row["code"]) for row in table] == [int, str, bool, float]
    assert [row["label"] for row in table] == ["integer", "text", "True", "1.0"]
    assert [row["cumulative_proportion"] for row in table] == [0.1, 0.3, 0.6, 1.0]
    grid = WeightedContingency([(1, "1", 1), ("1", 1, 3)])
    assert grid.row_totals == {1: 1, "1": 3}
    assert grid.indices(row=1) == (0,)
    assert grid.indices(column=np.int64(1)) == (1,)
    assert grid.indices(row=True) == ()
    assert grid.cell(1, "1")["joint_proportion"] == 0.25
    assert grid.cell(True, "1")["row_proportion"] is None


def test_raw_dictionary_outputs_reject_equal_python_keys_before_merging():
    with pytest.raises(ValueError, match="dictionary keys"):
        WeightedContingency([(1, "a", 1), (True, "b", 2)])
    with pytest.raises(ValueError, match="dictionary keys"):
        within_between([1, 2], [1, 1.0])
    with pytest.raises(ValueError, match="dictionary keys"):
        inclusion_outcomes([1, True], [True])
    with pytest.raises(ValueError, match="dictionary keys"):
        replication_checks(
            {"a": 0, "b": 1}, [[0, 1]], ["a", "b"], groups={"g": {"a": 1, "b": True}}
        )


@pytest.mark.parametrize("missing", [None, " ", np.nan, np.inf, Decimal("Infinity"), (), []])
def test_partial_composite_identities_cannot_form_groups(missing):
    with pytest.raises(ValueError):
        _cluster_key(("present", (1, missing)))


def test_crossed_membership_and_support_use_identical_typed_identities():
    design = ClusterDesign(LEVELS, [("z", x) for x in LEVELS])
    assert design.counts == (4, 4, 4)
    assert design.variance([1, -1, 2, -2])[0] == pytest.approx(40 / 3)
    assert ClusterDesign([np.int64(1), 1, np.float64(1), 1.0]).counts == (2,)
    assert concentration(LEVELS)["groups"] == 4
    assert work_overlap([[1], [True]], [1, True])["works"] == 2
    result = observed_sides([1, True], [1, True], contrast=(1, True))
    assert result["supported"] and result["shared"] == 0
    with pytest.raises(ValueError, match="same contribution keys"):
        variance_projection({1: 1}, grouped={"source": (1, {True: "g"})})


def test_mixed_categorical_projection_survives_frozen_json():
    fit = fit_reduction_values({"x": LEVELS, "y": [0, 1, 2, 3]}, [False, True], algorithm="famd")
    saved = json.loads(json.dumps(fit, allow_nan=False))
    codes = [s["category"] for s in saved["features"] if s["variable_id"] == "x"]
    assert set(map(type, codes)) == {bool, int, str, float}
    scores = [project_reduction_values(dict(x=x, y=0), saved) for x in LEVELS]
    assert len(set(map(tuple, scores))) == 4
    other = fit_reduction_values({"x": [1, 2, 1], "y": [0, 1, 2]}, [False, True], algorithm="famd")
    with pytest.raises(ValueError, match="unseen_category"):
        project_reduction_values({"x": "1", "y": 0}, other)


def rows(values):
    return [
        dict(unit_key=str(i), weight=1, group=g, value=y, block="A")
        for i, (g, y) in enumerate(zip(LEVELS, values, strict=False))
    ]


def test_fixed_event_and_changed_codes_in_alternatives():
    first = rows(LEVELS)
    second = rows(LEVELS[::-1])
    result = compare_sensitivity(
        first, {"other": second}, target_key="y", statistic="proportion", category=1
    )
    assert result["baseline"]["estimate"] == 0.25
    assert result["alternatives"]["other"]["support"]["value_changed"] == list("0123")
    contrast = group_contrasts(
        first, strata=["block"], contrast=(True, 1), statistic="proportion", category=1
    )
    assert contrast["estimate"] == 1
    assert contrast["rows"] == [0, 2]
    assert [type(side["group"]) for side in contrast["all"]["groups"]] == [bool, int]


def test_absent_typed_code_and_zero_on_one_side_have_different_meanings():
    options = dict(target_key="y", statistic="proportion", category="1")
    with pytest.raises(ValueError, match="observed type"):
        compare_sensitivity(rows([0, 1]), {}, **options)
    result = compare_sensitivity(rows([0, 1]), {"text": rows(["0", "1"])}, **options)
    assert result["baseline"]["estimate"] == 0
    assert result["alternatives"]["text"]["estimate"] == 0.5
