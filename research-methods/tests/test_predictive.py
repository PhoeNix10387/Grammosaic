"""Deterministic independent predictive summaries."""

import pytest

from research_methods.bernoulli.predictive import summarize_predictive_review
from research_methods.bernoulli.predictive_types import LANGUAGE_BERNOULLI_REPLICATION_LAW


def request(**overrides):
    rows = [
        dict(
            language_object_key="b",
            society_object_key="s1",
            weight=0.5,
            y=1,
            family_root="f",
            society_area_label="A",
            source={"id": "original"},
        ),
        dict(
            language_object_key="b",
            society_object_key="s2",
            weight=0.5,
            y=1,
            family_root="f",
            society_area_label="B",
        ),
        dict(
            language_object_key="a",
            society_object_key="s3",
            weight=1.0,
            y=0,
            family_root=None,
            society_area_label="A",
        ),
    ]
    values = dict(
        kind="posterior",
        input_id="frozen-input",
        result_id="original-result",
        contributions=rows,
        probability_draws=[[0.5, 0.5, 0.0], [0.3, 0.3, 1.0]],
        replication_law=LANGUAGE_BERNOULLI_REPLICATION_LAW,
        replication_version="v1",
        components=["fixed", "phylogeny", "space"],
        seed=42,
        draw_count=2,
        replicated_language_y=[[0, 1], [1, 0]],
        nominal_terms={"x": ["one", "two", "one"]},
        provenance={"original_spec": "bound-v3"},
    )
    values.update(overrides)
    return summarize_predictive_review(**values)


def test_language_and_weighted_group_rates_keep_original_denominators():
    review = request()
    assert review.language_object_keys == ("a", "b")
    assert review.language_probabilities[0].probability.draws == (0.0, 1.0)
    assert review.language_probabilities[1].probability.draws == pytest.approx((0.5, 0.3))
    overall = review.groups[0]
    assert overall.denominator_kind == "distinct_languages"
    assert overall.denominator == 2
    assert overall.event_fraction.draws == (0.5, 0.5)
    assert overall.event_fraction.observed == 0.5
    assert overall.event_fraction.fraction_at_or_above_observed == 1
    area = next(g for g in review.groups if g.dimension == "society_area" and g.value == "A")
    assert area.denominator_kind == "original_contribution_weight_sum"
    assert area.denominator == 1.5
    assert area.event_fraction.draws == pytest.approx((1 / 3, 2 / 3))
    assert area.event_fraction.observed == pytest.approx(1 / 3)
    assert area.contribution_indices == (0, 2)
    assert any("overlap" in w for w in review.warnings)
    assert any(g.dimension == "family" and g.value is None for g in review.groups)
    assert review.extreme_probability_share.draws == (0.5, 0.5)
    assert all(sum(row) == 2 for row in review.probability_histogram.counts_by_draw)
    assert review.contributions[0]["source"] == {"id": "original"}
    assert review.input_id == "frozen-input" and review.result_id == "original-result"
    assert review.provenance == {"original_spec": "bound-v3"}
    assert review.model_dump(mode="json")["replicated_language_y"] == [[0, 1], [1, 0]]


def test_fixed_only_prior_can_be_full_model_without_claiming_ppc():
    review = request(kind="prior", result_id=None, replicated_language_y=None, components=["fixed"])
    assert review.status == "probabilities_only"
    assert review.model_scope == "full_model"
    assert review.groups == ()
    assert review.language_probabilities[0].probability.observed is None
    assert any("no observed-data check" in w for w in review.warnings)


def test_shared_language_probabilities_and_explanation():
    review = request(
        replication_law=LANGUAGE_BERNOULLI_REPLICATION_LAW,
        probability_draws=[[0.4, 0.4, 0.1], [0.8, 0.8, 0.3]],
    )
    assert review.language_probabilities[1].probability.draws == (0.4, 0.8)
    assert review.language_probabilities[1].within_language_probability_range.draws == (0, 0)
    assert "one Bernoulli outcome per language" in review.warnings[0]
    with pytest.raises(ValueError, match="shared language-level"):
        request(
            replication_law=LANGUAGE_BERNOULLI_REPLICATION_LAW,
            probability_draws=[[0.1, 0.9, 0.0], [0.2, 0.4, 1.0]],
        )
    with pytest.raises(ValueError, match="must not bind"):
        request(kind="prior")


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"result_id": None}, "result identity"),
        ({"replicated_language_y": [[0, 1, 0], [1, 0, 1]]}, "sorted distinct languages"),
        ({"probability_draws": [[1.1, 0, 0], [0, 0, 0]]}, "Joint probabilities"),
        ({"draw_count": 3}, "Joint probabilities"),
        ({"nominal_terms": {"x": ["one"]}}, "align"),
        ({"components": ["fixed", "fixed"]}, "distinct"),
    ],
)
def test_invalid_draws_or_bindings_are_rejected(changes, message):
    with pytest.raises(ValueError, match=message):
        request(**changes)


def test_inconsistent_shared_y_and_reweighted_contributions_are_rejected():
    rows = [dict(r) for r in request().contributions]
    rows[1]["y"] = 0
    with pytest.raises(ValueError, match="share one observed Y"):
        request(contributions=rows)
    rows[1]["y"] = 1
    rows[0]["weight"] = 0.25
    with pytest.raises(ValueError, match="sum to one"):
        request(contributions=rows)


def test_contrast_preserves_joint_draws_and_overlapping_language():
    review = request()
    contrast = next(c for c in review.checks if c.kind == "category_contrast")
    assert contrast.statistic.draws == pytest.approx((-2 / 3, 2 / 3))
    assert contrast.statistic.observed == pytest.approx(-2 / 3)
    assert contrast.support["denominator_a"] == 1.5
    assert contrast.support["observed_minus_median"] == pytest.approx(-2 / 3)
    assert contrast.statistic.interval50 == pytest.approx((-1 / 3, 1 / 3))


def test_fixed_continuous_bins_keep_ties_and_original_contribution_weights():
    review = request(continuous_terms={"z": dict(values=[1, 2, 1], transform="identity")})
    bins = [c for c in review.checks if c.kind == "continuous_bin"]
    assert len(bins) == 2
    assert bins[0].support["lower"] == bins[0].support["upper"] == 1
    assert bins[0].support["denominator"] == 1.5
    assert bins[0].statistic.draws == pytest.approx((1 / 3, 2 / 3))
    assert bins[1].statistic.draws == (1.0, 0.0)
    assert (
        request(kind="prior", result_id=None, continuous_terms={"z": dict(values=[1, 2, 1])}).checks
        == review.checks
    )


def test_group_dispersion_includes_singletons_and_overlapping_groups():
    check = next(c for c in request().checks if c.check_id == "group_dispersion:society_area")
    # A has mass 1.5, B .5; variance of rates 1/3 and 1 is 1/12.
    assert check.statistic.observed == pytest.approx(1 / 12)
    assert check.statistic.draws == pytest.approx((1 / 12, 1 / 12))
    assert check.support["single_language_group_count"] == 1


def test_spatial_pairs_share_y_and_missing_coordinates_do_not_renormalize():
    rows = [dict(r) for r in request().contributions]
    rows[0]["society_point"] = dict(latitude=0, longitude=0)
    rows[1]["society_point"] = dict(latitude=0, longitude=90)
    rows[2]["society_point"] = dict(latitude=0, longitude=0)
    checks = [c for c in request(contributions=rows).checks if c.kind == "spatial_disagreement"]
    assert len(checks) == 2
    assert sum(c.support["pair_weight_sum"] for c in checks) == 1
    assert all(c.statistic.draws == (1.0, 1.0) for c in checks)
    assert checks[0].support["lower"] == checks[0].support["upper"] == 0
    rows[1]["society_point"] = None
    checks = [c for c in request(contributions=rows).checks if c.kind == "spatial_disagreement"]
    assert checks[0].support["pair_weight_sum"] == 0.5
    assert checks[0].support["missing_pair_weight"] == 0.5


def test_phylogenetic_distance_uses_frozen_basis_excludes_group_substitutes():
    import numpy as np

    rows = [dict(r) for r in request().contributions]
    for row in rows:
        row["phylogeny_reference_id"] = "edge:" + row["language_object_key"]
    basis = np.array([[1.0, 0], [1.0, 0], [0.0, 1]])
    check = next(
        c
        for c in request(contributions=rows, phylogeny_basis=basis).checks
        if c.kind == "phylogenetic_disagreement"
    )
    assert check.support["lower"] == 2
    assert check.statistic.draws == (1.0, 1.0)
    rows[2]["phylogeny_reference_id"] = "group:missing"
    check = next(
        c
        for c in request(contributions=rows, phylogeny_basis=basis).checks
        if c.kind == "phylogenetic_disagreement"
    )
    assert check.status == "unavailable"
    assert check.support["excluded_language_count"] == 1


def test_spatial_interleaved_rows_count_language_pairs_once():
    rows = [dict(r) for r in request().contributions]
    for row in rows:
        row["society_point"] = dict(latitude=0, longitude=0)
    order = [0, 2, 1]
    review = request(
        contributions=[rows[i] for i in order],
        probability_draws=[[0.5, 0, 0.5], [0.3, 1, 0.3]],
        nominal_terms={"x": ["one", "one", "two"]},
    )
    check = next(c for c in review.checks if c.kind == "spatial_disagreement")
    assert check.support["pair_count"] == 1
    assert check.support["pair_weight_sum"] == 1


def test_check_support_uses_source_vocabulary_without_assignment_evidence():
    import json

    rows = [dict(r) for r in request().contributions]
    for i, row in enumerate(rows):
        row["society_area"] = dict(
            assignment_id=f"private-assignment-{i}",
            method="paper_nearest",
            evidence_chain=[
                dict(source="autotyp", fields=["/Area"]),
                dict(
                    source="dplace",
                    fields=["/Latitude", "/Longitude"],
                    record_id=f"private-record-{i}",
                ),
            ],
        )
    review = request(
        contributions=rows,
        nominal_labels={"x": {"one": "First category", "two": "Second category"}},
    )
    contrast = next(c for c in review.checks if c.kind == "category_contrast")
    assert contrast.label == "First category − Second category"
    area = next(c for c in review.checks if c.check_id == "group_dispersion:society_area")
    assert area.support["area_sources"] == dict(
        assignment_methods=["paper_nearest"],
        area_sources=["autotyp"],
        coordinate_sources=["dplace"],
    )
    serialized = json.dumps([c.support for c in review.checks])
    assert "private-assignment" not in serialized
    assert "private-record" not in serialized
    assert "evidence_chain" not in serialized


def test_joint_contrast_detects_failure_when_both_marginal_rates_are_covered():
    rows = [
        dict(
            language_object_key=k,
            society_object_key=k,
            weight=1.0,
            y=y,
            family_root="f",
            society_area_label="A",
        )
        for k, y in [("a", 1), ("b", 0)]
    ]
    # With >= 40 copies the discrete predictive tails retain both endpoints exactly.
    review = request(
        contributions=rows,
        draw_count=100,
        probability_draws=[[0.5, 0.5]] * 100,
        replicated_language_y=[[0, 0]] * 50 + [[1, 1]] * 50,
        nominal_terms={"x": ["one", "two"]},
    )
    groups = [g for g in review.groups if g.dimension == "nominal_x"]
    assert all(
        g.event_fraction.interval[0] <= g.event_fraction.observed <= g.event_fraction.interval[1]
        for g in groups
    )
    check = next(c for c in review.checks if c.kind == "category_contrast")
    assert check.statistic.interval == (0.0, 0.0)
    assert check.statistic.observed == 1


def test_structural_curve_detects_clustered_y_missed_by_replicated_y():
    import numpy as np

    rows = [
        dict(
            language_object_key=k,
            society_object_key=k,
            weight=1.0,
            y=y,
            family_root="f",
            society_area_label="A",
            phylogeny_reference_id="edge:" + k,
            society_point=dict(latitude=0, longitude=longitude),
        )
        for k, y, longitude in [("a", 0, 0), ("b", 0, 0), ("c", 1, 90), ("d", 1, 90)]
    ]
    review = request(
        contributions=rows,
        probability_draws=[[0.5] * 4] * 2,
        replicated_language_y=[[0, 1, 0, 1]] * 2,
        nominal_terms={},
        phylogeny_basis=np.array([[1.0, 0], [1.0, 0], [0.0, 1], [0.0, 1]]),
    )
    for kind in ["spatial_disagreement", "phylogenetic_disagreement"]:
        close = next(c for c in review.checks if c.kind == kind and c.support["upper"] == 0)
        assert close.statistic.observed == 0
        assert close.statistic.interval == (1.0, 1.0)
    spatial = [c for c in review.checks if c.kind == "spatial_disagreement"]
    assert all(c.support["missing_pair_weight"] == 0 for c in spatial)


def test_inclusion_joint_summaries_preserve_axis_and_undefined_draws():
    from research_methods.bernoulli.inclusion_predictive import summarize_inclusion_predictive

    rows = [
        dict(
            language_object_key=k,
            language_id=k,
            y_code=str(i),
            included=i,
            family_root="f",
            latitude=0,
            longitude=i,
        )
        for i, k in enumerate(["a", "b"])
    ]
    areas = {
        r["language_object_key"]: dict(latitude=0, longitude=r["longitude"], area="A") for r in rows
    }
    probabilities = [[0, 0], [1, 1], [0, 1], [1, 0]]

    def summarize(rows, probabilities):
        return summarize_inclusion_predictive(
            {"0": 0, "1": 1},
            rows,
            areas,
            ["A"],
            probabilities,
            kind="prior",
            result_id=None,
            seed=42,
        )

    value = summarize(rows, probabilities)
    assert value["groups"][0]["included_count"]["draws"] == [0.0, 2.0, 1.0, 1.0]
    assert value["geographic_clustering"]["undefined_draws"] == 2
    assert value["geographic_clustering"]["distribution"]["draws"] == [-1.0, -1.0]
    assert summarize(rows[::-1], [p[::-1] for p in probabilities]) == value
    with pytest.raises(ValueError, match="y options"):
        summarize([dict(rows[0], y_code="2"), rows[1]], probabilities)
    areas["b"]["area"] = "B"
    with pytest.raises(ValueError, match="language_area options"):
        summarize(rows, probabilities)


def test_inclusion_rejects_nonbinary_states_before_integer_conversion():
    from research_methods.bernoulli.inclusion_predictive import summarize_inclusion_predictive

    rows = [dict(language_object_key="a", included=0.2)]
    with pytest.raises(ValueError, match="binary"):
        summarize_inclusion_predictive(
            {"0": 0, "1": 1}, rows, {}, [], [[0.5]], kind="prior", result_id=None, seed=42
        )


def test_nonuniform_exposure_preserves_one_draw_per_language():
    from copy import deepcopy

    rows = deepcopy(request().contributions)
    rows[0]["weight"], rows[1]["weight"] = 0.25, 0.75
    check = request(contributions=rows)
    assert check.weight_sum == 2
    assert check.replicated_language_y == ((0, 1), (1, 0))
    assert check.joint_probability_draws == request().joint_probability_draws


def test_predictive_distance_includes_grafts_by_saved_kind_without_prefix_inference():
    import numpy as np

    rows = [dict(r) for r in request().contributions]
    for row in rows:
        kind = "grafted_leaf" if row["language_object_key"] == "b" else "exact_leaf"
        row.update(
            phylogeny_reference_id="arbitrary-" + row["language_object_key"],
            phylogeny_reference_kind=kind,
            language_phylogeny=dict(
                match_kind=(
                    "parent_language_reference" if kind == "grafted_leaf" else "exact_leaf"
                )
            ),
        )
    check = next(
        c
        for c in request(
            contributions=rows, phylogeny_basis=np.array([[1.0, 0], [1.0, 0], [0.0, 1.0]])
        ).checks
        if c.kind == "phylogenetic_disagreement"
    )
    assert check.status == "available"
    assert check.support["eligible_language_count"] == 2
    assert check.support["borrowed_language_count"] == 1
    assert check.support["grafted_language_count"] == 1


def test_phylogenetic_distance_requires_one_finite_basis_row_per_language():
    import numpy as np
    from scipy.sparse import csr_matrix

    rows = [dict(r, phylogeny_reference_kind="exact_leaf") for r in request().contributions]
    for constructor in (np.array, csr_matrix):
        for values in ([[np.nan], [np.nan], [1]], [[0], [1], [1]]):
            with pytest.raises(ValueError, match="basis"):
                request(contributions=rows, phylogeny_basis=constructor(values))


def test_language_only_observation_has_no_society_key():
    rows = [dict(r) for r in request().contributions]
    del rows[-1]["society_object_key"]
    assert request(contributions=rows).groups[0].society_object_keys == ("s1", "s2")
