import json

import pytest

from research_methods.sensitivity import compare_sensitivity


def row(key, value, weight=1.0, *, language=None, group=None, assignment=None):
    return dict(
        unit_key=key,
        language_id=key if language is None else language,
        value=value,
        weight=weight,
        group=group,
        assignment_key=assignment,
    )


def test_alternative_change_decomposes_on_aligned_units():
    baseline = [row("a", 0, assignment="A"), row("b", 10), row("c", 20)]
    alternative = [row("d", 30, 2), row("b", 30, 3), row("a", 10, assignment="B")]
    result = compare_sensitivity(baseline, {"alternative": alternative}, target_key="score")
    comparison = result["alternatives"]["alternative"]
    parts = comparison["decomposition"]
    assert result["baseline"]["estimate"] == pytest.approx(10)
    assert result["baseline"]["groups"][0] == dict(
        group=None,
        estimate=pytest.approx(10),
        contributing_units=3,
        observed_units=3,
        observed_event_count=None,
        weighted_numerator=30,
        weight_denominator=3,
    )
    assert comparison["estimate"] == pytest.approx(160 / 6)
    assert comparison["support"] == dict(
        shared=["a", "b"],
        baseline_only=["c"],
        alternative_only=["d"],
        assignment_changed=["a"],
        value_changed=["a", "b"],
        group_changed=[],
        weight_changed=["b"],
        language_cluster_changed=[],
    )
    assert parts["status"] == "estimated"
    assert parts["remove_baseline_only_delta"] == pytest.approx(-5)
    assert parts["values_and_groups_then_weights"]["first_delta"] == pytest.approx(15)
    assert parts["values_and_groups_then_weights"]["second_delta"] == pytest.approx(5)
    assert parts["add_alternative_only_delta"] == pytest.approx(160 / 6 - 25)
    assert comparison["delta"] == pytest.approx(
        parts["membership_delta"]
        + parts["values_and_groups_then_weights"]["first_delta"]
        + parts["values_and_groups_then_weights"]["second_delta"]
    )


def test_weighted_fixed_code_contrast_preserves_zero_and_missing_group():
    baseline = [row("a", "N", group="ref"), row("b", "N", group="cmp")]
    alternative = [
        row("a", "Y", 3e-200, group="ref"),
        row("a2", "N", 1e-200, group="ref"),
        row("b", "Y", group="cmp"),
        row("missing", None, group="cmp"),
        row("weightless", "Y", 0, group="cmp"),
        row("ignored", "N", group="third"),
    ]
    result = compare_sensitivity(
        baseline,
        {"unchanged": baseline, "change": alternative, "absent": alternative[:2]},
        target_key="response",
        statistic="proportion",
        category="Y",
        contrast=("ref", "cmp"),
    )
    comparisons = result["alternatives"]
    assert result["baseline"]["estimate"] == 0
    assert result["baseline"]["groups"][0]["observed_event_count"] == 0
    assert result["baseline"]["groups"][0]["weighted_numerator"] == 0
    assert comparisons["change"]["estimate"] == pytest.approx(0.25)
    reference, comparison = comparisons["change"]["groups"]
    assert reference["weighted_numerator"] == 3e-200
    assert reference["weight_denominator"] == 4e-200
    assert comparison == dict(
        group="cmp",
        estimate=1,
        contributing_units=1,
        observed_units=2,
        observed_event_count=2,
        weighted_numerator=1,
        weight_denominator=1,
    )
    assert comparisons["unchanged"]["delta"] == 0
    assert comparisons["absent"]["estimate"] is None
    assert comparisons["absent"]["groups"][1]["weight_denominator"] == 0
    assert comparisons["absent"]["groups"][1]["observed_event_count"] == 0
    assert comparisons["absent"]["delta"] is None
    assert comparisons["absent"]["decomposition"]["status"] == "insufficient_support"


def test_mean_can_be_estimated_when_raw_weighted_totals_overflow():
    rows = [row("a", 2, 1e308), row("b", 2, 1e308)]
    result = compare_sensitivity(rows, {"alt": rows}, target_key="weight")
    assert result["baseline"]["estimate"] == 2
    group = result["baseline"]["groups"][0]
    assert group["weighted_numerator"] is None
    assert group["weight_denominator"] is None
    json.dumps(result, allow_nan=False)


def test_disjoint_support_can_estimate_delta_but_cannot_decompose():
    result = compare_sensitivity([row("a", 1)], {"alt": [row("b", 6)]}, target_key="outcome")
    comparison = result["alternatives"]["alt"]
    assert comparison["delta"] == 5
    assert comparison["decomposition"]["status"] == "no_shared_units"
    assert comparison["decomposition"]["membership_delta"] is None


def test_bootstrap_draws_languages_jointly_and_is_order_invariant():
    baseline = [row("a1", 0, language="a"), row("a2", 10, language="a"), row("b", 5)]
    alternative = [dict(item, value=item["value"] + 2) for item in baseline]
    options = dict(target_key="score", bootstrap_replicates=200, seed=9)
    result = compare_sensitivity(baseline, {"alt": alternative}, **options)
    reverse = compare_sensitivity(baseline[::-1], {"alt": alternative[::-1]}, **options)
    assert result == reverse
    json.dumps(result, allow_nan=False)
    bootstrap = result["alternatives"]["alt"]["bootstrap"]
    assert bootstrap["clusters"] == 2
    assert bootstrap["baseline"]["interval"] == pytest.approx([5, 5])
    assert bootstrap["delta"]["interval"] == pytest.approx([2, 2])
    assert bootstrap["delta"]["successful_replicates"] == 200


def test_bootstrap_reports_sparsity_and_untagged_language():
    baseline = [row("a", 1, group="ref"), row("b", 2, group="cmp")]
    without_language = [dict(baseline[0], unit_key="society", language_id=None)]
    result = compare_sensitivity(
        baseline,
        {"sparse": baseline, "society": without_language},
        target_key="score",
        contrast=("ref", "cmp"),
        bootstrap_replicates=100,
        seed=2,
    )
    sparse = result["alternatives"]["sparse"]["bootstrap"]
    assert 2 <= sparse["delta"]["successful_replicates"] < 100
    assert sparse["delta"]["interval"] == [0, 0]
    society = result["alternatives"]["society"]["bootstrap"]
    assert society["status"] == "missing_language_cluster"
    assert society["delta"] == dict(successful_replicates=0, interval=None)


def test_rejects_nonunique_units():
    with pytest.raises(ValueError, match="unique"):
        compare_sensitivity([row("a", 1)] * 2, {"alt": []}, target_key="target")


def test_other_sample_cannot_supply_missing_language_replication():
    # Two societies for one language still supply just one resampling unit.
    small = [row("a1", 1, language="A"), row("a2", 3, language="A")]
    full = [*small, row("b", 5), row("c", 2)]
    sparse = small + [row("b", None), row("c", 2, weight=0)]
    for before, after, side in ((full, sparse, "alternative"), (sparse, full, "baseline")):
        comparison = compare_sensitivity(
            before, {"alt": after}, target_key="score", bootstrap_replicates=100, seed=5
        )["alternatives"]["alt"]
        result = comparison["bootstrap"]
        assert comparison["delta"] is not None
        assert result["endpoint_clusters"][side] == 1
        assert result["status"] == "insufficient_language_clusters"
        assert result[side]["interval"] is None
        assert result["delta"]["interval"] is None
        other = "baseline" if side == "alternative" else "alternative"
        assert result[other]["interval"] is not None


def test_unit_can_switch_language_in_point_comparison():
    result = compare_sensitivity(
        [row("a", 1)],
        {"alt": [row("a", 2, language="b")]},
        target_key="target",
        bootstrap_replicates=100,
    )
    comparison = result["alternatives"]["alt"]
    assert comparison["delta"] == 1
    assert comparison["decomposition"]["values_and_groups_then_weights"]["first_delta"] == 1
    assert comparison["support"]["language_cluster_changed"] == ["a"]
    assert comparison["bootstrap"]["status"] == "changed_language_cluster"
    assert comparison["bootstrap"]["delta"]["interval"] is None


@pytest.mark.parametrize("field", ["unit_key", "language_id", "group", "assignment_key"])
def test_whitespace_cannot_create_a_shared_identity(field):
    a = row("a", 0)
    with pytest.raises(ValueError, match="nonempty"):
        compare_sensitivity([dict(a, **{field: "   "})], {"alt": [a]}, target_key="mean")
