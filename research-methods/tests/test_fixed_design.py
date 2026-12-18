"""Inspect the likelihood support before choosing a response or running a fit."""

import math
from itertools import product

import numpy as np
import pytest

from research_methods.bernoulli.prior import prior_probability_summary
from research_methods.models import bayesian_regression as br

prior = br.GaussianPrior(center=0, sd=1.5)


def setup(kinds):
    terms = []
    rows = [
        dict(language_object_key=f"L{i // 3}", society_object_key=f"S{i}", values={})
        for i in range(6)
    ]
    for j, kind in enumerate(kinds):
        key = f"X{j}"
        if kind == "continuous":
            term = br.ContinuousTerm(
                variable_id=key, unit="years", scale=br.WeightedSD(), prior=prior
            )
        else:
            term = br.IndexTerm(
                variable_id=key,
                kind=kind,
                levels=[{"code_id": "a"}, {"code_id": "b"}],
                prior={"pairwise_sd": 1},
                ordered_code_ids=["b", "a"] if kind == "ordinal" else None,
            )
        terms.append(term)
        for i, row in enumerate(rows):
            row["values"][key] = i ** (j + 1) if kind == "continuous" else "ab"[(i // (j + 1)) % 2]
    return terms, rows


def build(terms, rows, **kw):
    return br.build_predictors(terms, rows, intercept_prior=prior, **kw)


@pytest.mark.parametrize("kinds", list(product(("nominal", "ordinal", "continuous"), repeat=2)))
def test_resolved_design_is_order_independent(kinds):
    terms, rows = setup(kinds)
    original = build(terms, rows)
    for term in terms:
        if isinstance(term, br.IndexTerm):
            term.levels.reverse()
    after = build(terms[::-1], rows)
    design = original["design"]
    assert design == after["design"]
    assert original["planned_contrasts"] == after["planned_contrasts"]
    assert not original["issues"]
    assert len(original["contribution_keys"]) == 6 and sum(original["weights"]) == pytest.approx(2)
    assert design["language_keys"] == ["L0", "L1"]
    assert design["columns"][0] == "alpha" and not design["fitted"]
    assert design["prior_precision_diagonal"][0] == pytest.approx(1 / 1.5**2)
    assert all(not c["posterior_available"] for c in original["planned_contrasts"])
    for term in original["model_terms"]:
        if term["kind"] == "ordinal":
            assert [m["code_id"] for m in term["index_variable_mapping"]] == ["b", "a"]
            assert term["order_used_for_prior"] is False


def test_two_languages_cannot_identify_two_blocks_and_priors_do_not_add_data():
    terms, rows = setup(["nominal", "nominal"])
    d = build(terms, rows)["design"]
    assert d["nullity"] == d["additional_nullity"] == 1
    assert d["structural_modes_removed_by_constraints"] == 2
    assert not d["within_category_block_prior_independent"]
    assert d["between_blocks_prior_independent"]
    assert d["likelihood_unit"] == "original_language"
    for row in rows:
        row["values"]["X1"] = row["values"]["X0"]
    assert all(not c["identified_by_fixed_design"] for c in build(terms, rows)["planned_contrasts"])


def test_final_common_rows_reweight_every_measurement():
    terms, rows = setup(["nominal", "continuous", "continuous"])
    # The eligibility and the overlapping missing reasons belong to sample formation.
    sample = rows[1:]
    result = build(terms, sample)
    w = result["weights"]
    np.testing.assert_allclose(w, [0.5, 0.5, 1 / 3, 1 / 3, 1 / 3])
    for term in result["model_terms"][1:]:
        x = np.array([row["values"][term["variable_id"]] for row in sample])
        dist = term["distribution"]
        assert dist["mean"] == pytest.approx(np.average(x, weights=w))
        assert dist["sd"] == pytest.approx(np.average((x - dist["mean"]) ** 2, weights=w) ** 0.5)
        assert dist["points"][-1]["cumulative_weight_fraction"] == pytest.approx(1)
        assert sum(p["language_weight"] for p in dist["points"]) == pytest.approx(2)


def test_declaration_and_support_failures_are_specific():
    ordinal, rows = setup(["ordinal"])
    ordinal[0].ordered_code_ids = None
    assert build(ordinal, rows)["issues"][0].code == "ordinal_order_unset"
    continuous, rows = setup(["continuous"])
    for row in rows:
        row["values"]["X0"] = 0
    assert build(continuous, rows)["issues"][0].code == "zero_variance"
    rows[0]["values"]["X0"] = "123"
    with pytest.raises(ValueError, match="finite numeric"):
        build(continuous, rows)
    terms, rows = setup(["nominal"])
    terms[0].prior = None
    assert build(terms, rows)["issues"][0].code == "index_prior_unset"
    assert build(terms, rows)["design"] is None
    with pytest.raises(ValueError):
        br.BernoulliLogit(variable_id="event", codes={"a": False, "b": 1})


def test_duplicate_rows_or_inconsistent_language_values_cannot_add_weight():
    terms, rows = setup(["continuous", "continuous"])
    with pytest.raises(ValueError, match="distinct"):
        build(terms, rows + [rows[0]])
    terms[0].source_role = "language"
    with pytest.raises(ValueError, match="Language-level"):
        build(terms, rows)
    for i, row in enumerate(rows):
        row["values"]["X0"] = i // 3
    result = build(terms, rows)
    assert sum(result["weights"]) == pytest.approx(2)
    assert result["model_terms"][0]["resolved_scale"]["reference"] == pytest.approx(0.5)


def test_original_units_and_joint_contrast_vector():
    terms, rows = setup(["nominal", "continuous"])
    terms[1].scale = br.NaturalScale(reference=0, amount=10, unit="years")
    contrasts = build(terms, rows)["planned_contrasts"]
    c = next(c for c in contrasts if c["kind"] == "continuous_increment")
    assert c["original_delta"] == 10 and c["parameter_weights"] == {"beta:X1": 1.0}
    c = next(c for c in contrasts if c["kind"] == "category_comparison")
    assert sorted(c["parameter_weights"].values()) == [-1.0, 1.0]


@pytest.mark.parametrize("n", [2, 3, 5, 20])
def test_category_count_affects_marginal_sd_and_retains_pairwise_sd(n):
    terms, _ = setup(["nominal"])
    terms[0].levels = [br.SourceLevel(code_id=str(i)) for i in range(n)]
    rows = [dict(language_object_key=str(i), values={"X0": str(i)}) for i in range(n)]
    result = build(terms, rows)
    assert result["model_terms"][0]["centered_prior"]["marginal_sd"] == pytest.approx(
        math.sqrt((1 - 1 / n) / 2)
    )
    assert all(c["prior_sd"] == pytest.approx(1) for c in result["planned_contrasts"])
    d = result["design"]
    np.testing.assert_allclose(
        np.asarray(d["constraints"]) @ np.asarray(d["prior_covariance"]), 0, atol=1e-14
    )
    terms[0].prior.pairwise_sd = 1.5
    other = build(terms, rows)["design"]
    assert other["matrix"] == d["matrix"] and other["prior_covariance"] != d["prior_covariance"]


def test_conditional_logit_prior_widens_without_fit():
    baseline = prior_probability_summary(0, 1.5**2)
    assert baseline["probability_q025"] == pytest.approx(0.05, abs=0.001)
    many = prior_probability_summary(0, 1.5**2 + 3 * 0.5 * (1 - 1 / 5) + 3)
    assert many["probability_q025"] < 0.01 and many["probability_q975"] > 0.99
    assert many["probability_outside_001_099"] > baseline["probability_outside_001_099"]
    assert not many["fitted"]


def test_single_language_families_cannot_inform_within_effects():
    terms, rows = setup(["continuous"])
    d = build(
        terms,
        rows,
        decomposition={"focal_variable_id": "X0", "between_prior": {"center": 0, "sd": 2}},
        family_roots={"L0": "F", "L1": "G"},
    )["design"]["family_decomposition"]
    assert d["overall_mean"] == pytest.approx([0])
    assert d["within_rank"] == 0 and d["between_rank"] == 1
