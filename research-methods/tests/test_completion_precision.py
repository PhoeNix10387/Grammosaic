"""Finite-precision checks for Gaussian completion and completed-data inference."""

import numpy as np
import pytest

from research_methods.completion import Population
from research_methods.completion_analysis import analyze
from research_methods.imputation import multiple_imputation
from research_methods.missing import pool_scalar_estimates


@pytest.mark.parametrize("n", [3, 10, 30])
def test_constant_outcome_cannot_create_an_empirical_scale_or_a_sampling_interval(n):
    rows = [dict(unit_id=str(i), target=0.1, x=i, w=(i + 1) / 10) for i in range(n)]
    rows.append(dict(unit_id="gap", target=None, x=1, w=1.0))
    frame = Population.from_rows(rows, kind="numeric")
    for opts, expected in [
        ({}, 0.1),
        (dict(weight="w"), 0.1),
        (dict(weight="w", terms=["x"], contrast={"x": 1}), 0.0),
        (dict(weight="w", terms=["x"], contrast={"intercept": 1}), 0.1),
    ]:
        observed = analyze(frame.complete_case(), estimand="constant", **opts)
        assert observed.summary["estimate"] == expected
        assert observed.summary["interval"] is None
        assert observed.summary["status"] == "point_only"
    (unavailable,) = frame.conditional({}, seed=115)
    assert unavailable.unsupported == {"gap": "no_residual_scale"}
    (explicit,) = frame.conditional({}, normal_prior=(0.1, 0.2), seed=115)
    assert np.std([d.values["gap"] for d in explicit.repetitions]) > 0


@pytest.mark.parametrize("offset,unit", [(2.0**45, 2.0**-7), (0.0, 1e-190)])
def test_shifted_and_tiny_predictor_scales_preserve_the_design(offset, unit):
    def fit(origin, step, outcome_unit):
        data = [
            dict(unit_id=str(i), x=origin + step * i, target=outcome_unit * (i % 3))
            for i in range(6)
        ]
        data.append(dict(unit_id="gap", x=origin + step * 2, target=None))
        frame = Population.from_rows(data, kind="numeric")
        (s,) = frame.conditional({"x": "numeric"}, seed=12, squares=["x"])
        assert s.details["rank"] == 3
        assert s.details["encoding"]["x"]["scale"] > 0
        return np.array([r.values["gap"] for r in s.repetitions]) / outcome_unit

    assert fit(offset, unit, unit) == pytest.approx(fit(0, 1, 1), abs=1e-12)


@pytest.mark.parametrize("unit", [1.0, 1e-100])
@pytest.mark.parametrize("pattern", [(0, 0, 0, 1, 1), (0, 1, 0, 1, 0)])
def test_cluster_cancellation_depends_on_relative_scale_and_preserves_real_differences(
    unit, pattern
):
    def compare(values):
        rows = [
            dict(unit_id=str(i), target=unit * value, family=str(i // 5))
            for i, value in enumerate(values)
        ]
        donor = multiple_imputation(
            rows, target_kind="numeric", predictor_kinds={}, variance_cluster="family"
        )["complete_case"]
        analysis = analyze(
            Population.from_rows(rows, kind="numeric").complete_case(),
            cluster="family",
            estimand="overall mean",
        )
        return donor, analysis.summary

    donor, result = compare(pattern * 2)
    assert donor["uncertainty_status"] == "zero_within_variance"
    assert result["status"] == "point_only"
    assert result["interval"] is donor["interval"] is None
    assert result["estimate"] / unit == pytest.approx(0.4)
    donor, result = compare(pattern + (0, 0, 1, 1, 1))
    assert donor["uncertainty_status"] == result["status"] == "estimated"
    for summary in [donor, result]:
        assert summary["within_variance"] / unit**2 == pytest.approx(0.01)


def test_identical_sets_keep_valid_within_variances_and_report_failures_separately():
    pooled = pool_scalar_estimates([0.1] * 30, [0.4] * 30, estimand="mean", complete_df=9)
    assert pooled["estimate"] == 0.1 and pooled["between_variance"] == 0
    assert pooled["total_variance"] == 0.4 and pooled["within_variance"] == 0.4
    assert pooled["interval"][0] < 0.1 < pooled["interval"][1]
    records = [dict(unit_id=str(i), target=0.1 if i < 29 else None) for i in range(30)]
    (s,) = multiple_imputation(records, target_kind="numeric", predictor_kinds={})["scenarios"]
    assert s["pooled"]["within_variance_failures"] == {"zero_within_variance": 30}
    assert s["pooled"]["estimate"] == 0.1 and s["pooled"]["interval"] is None


def test_cluster_and_stratum_identities_do_not_merge_boolean_integer_and_real_codes():
    rows = [dict(unit_id=str(i), target=i, g=g, h=i % 2) for i, g in enumerate([1, True, 1.0, "1"])]
    observed = Population.from_rows(rows, kind="numeric").complete_case()
    assert analyze(observed, estimand="mean", cluster="g").cluster_counts == (4,)
    assert analyze(observed, estimand="mean", cluster=("g", "h")).cluster_counts == (4, 2, 4)
    conflict = analyze(observed, estimand="mean", strata="g", standard={1: 1, "1": 1})
    assert conflict.summary["status"] == "failed" and "distinct codes" in conflict.sets[0]
