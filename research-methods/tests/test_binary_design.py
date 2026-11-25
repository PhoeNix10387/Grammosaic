"""Candidate combinations and scientific invariants; no source preparation or fitting."""

import math

import numpy as np
import pytest

from research_methods.models.binary.design import construct_preview, prior_probability_summary
from research_methods.models.binary.schema import (
    CandidateRow,
    ConstructionRequest,
)


def location(pointer):
    return dict(source_preparation_id="synthetic", artifact="preparation", pointer=pointer)


def request(kinds, *, order=True):
    terms = []
    for i, kind in enumerate(kinds):
        variable = f"X{i + 1}"
        term = dict(
            variable_id=variable,
            kind=kind,
            label=variable,
            source_declared_type=kind,
            source=location(f"/variables/{i + 1}/description"),
            representation_reason="Explicit synthetic research choice",
        )
        if kind == "continuous":
            term.update(
                unit="original units",
                scale=dict(kind="language_weighted_sd"),
                prior=dict(center=0.0, sd=1.0),
            )
        else:
            term.update(
                levels=[
                    dict(code_id=c, label=c, source=location(f"/variables/{i + 1}/codes/{j}"))
                    for j, c in enumerate(["b", "a"])
                ],
                prior=dict(pairwise_log_odds_sd=1.0),
            )
            if kind == "ordinal" and order:
                term.update(
                    ordered_code_ids=["b", "a"], order_source=location(f"/variables/{i + 1}/order")
                )
        terms.append(term)
    return ConstructionRequest.model_validate(
        dict(
            source_preparation_id="synthetic",
            y_id="Y",
            y_codes={"absent": 0, "present": 1},
            terms=terms,
            intercept_prior=dict(center=0.0, sd=1.5),
        )
    )


def rows(kinds):
    result = []
    # Two original languages, three societies each. Same language Y locator is repeated.
    for n in range(6):
        language = "L0" if n < 3 else "L1"
        code = "absent" if n < 3 else "present"
        cells = {
            "Y": dict(
                status="usable",
                value=0 if n < 3 else 1,
                code_id=code,
                observation=location(f"/Y/{language}"),
            )
        }
        for i, kind in enumerate(kinds):
            if kind == "continuous":
                value, category = float(n ** (i + 1)), None
            else:
                category = "a" if (n // (i + 1)) % 2 else "b"
                value = category
            cells[f"X{i + 1}"] = dict(
                status="usable",
                value=value,
                code_id=category,
                observation=location(f"/X{i + 1}/{n}"),
            )
        result.append(
            CandidateRow.model_validate(
                dict(
                    language_object_key=language,
                    society_object_key=f"S{n}",
                    cells=cells,
                    wide_locations=[location(f"/rows/{n}")],
                )
            )
        )
    return result


@pytest.mark.parametrize(
    "kinds",
    [
        ["continuous"],
        ["nominal"],
        ["nominal", "nominal"],
        ["continuous", "continuous"],
        ["nominal", "continuous", "continuous"],
        ["ordinal", "nominal", "continuous"],
    ],
)
def test_combination_matrix_is_candidate_only_and_preserves_language_weight(kinds):
    preview = construct_preview(request(kinds), rows(kinds))
    assert preview.status == "candidate"
    assert preview.sample["languages"] == 2
    assert preview.sample["contributions"] == 6
    assert preview.sample["weight_sum"] == pytest.approx(2)
    assert preview.scientific_decisions_pending == []
    assert preview.design["fitted"] is False
    for term in preview.model_terms:
        assert term["source_declared_type"] == term["kind"]
    for contrast in preview.planned_contrasts:
        assert not contrast["posterior_available"]
        assert contrast["conditioning"] == "other_predictors_and_dependence_effects_held_fixed"
    assert preview.design["columns"][0] == "alpha"
    assert preview.design["free_global_intercept"]
    assert preview.design["prior_precision_diagonal"][0] == pytest.approx(1 / 1.5**2)


def test_two_languages_cannot_identify_two_nominal_blocks_despite_symmetric_proper_priors():
    preview = construct_preview(request(["nominal", "nominal"]), rows(["nominal", "nominal"]))
    assert preview.design["nullity"] == 1
    assert preview.design["structural_modes_removed_by_constraints"] == 2
    assert preview.design["additional_nullity"] == 1
    assert preview.design["within_category_block_prior_independent"] is False
    assert preview.design["between_blocks_prior_independent"] is True
    assert preview.design["likelihood_unit"] == "original_language"
    assert len(preview.design["language_matrix"]) == 2
    assert any(not c["identified_by_fixed_design"] for c in preview.planned_contrasts)
    np.testing.assert_allclose(preview.design["prior_precision_diagonal"], [1 / 1.5**2, 2, 2, 2, 2])
    covariance = np.asarray(preview.design["prior_covariance"])
    np.testing.assert_allclose(covariance[1:3, 1:3], [[0.25, -0.25], [-0.25, 0.25]])
    np.testing.assert_allclose(covariance[1:3, 3:5], 0)
    np.testing.assert_allclose(np.asarray(preview.design["constraints"]) @ covariance, 0)
    matrix = np.asarray(preview.design["matrix"])
    np.testing.assert_allclose(matrix[:, 1:3].sum(axis=1), 1)
    np.testing.assert_allclose(matrix[:, 3:5].sum(axis=1), 1)
    assert len(preview.model_terms) == 2  # No Cartesian-product variable.
    assert all(c["prior_log_odds_sd"] == pytest.approx(1) for c in preview.planned_contrasts)


def test_collinear_nominal_variables_expose_extra_nullity_and_unidentified_comparisons():
    data = rows(["nominal", "nominal"])
    for row in data:
        row.cells["X2"].code_id = row.cells["X1"].code_id
        row.cells["X2"].value = row.cells["X1"].value
    preview = construct_preview(request(["nominal", "nominal"]), data)
    assert preview.design["additional_nullity"] == 1
    assert all(not c["identified_by_fixed_design"] for c in preview.planned_contrasts)


def test_common_missingness_reweights_then_standardizes_all_continuous_terms():
    kinds = ["nominal", "continuous", "continuous"]
    req, data = request(kinds), rows(kinds)
    data[0].cells["X3"].status = "source_missing"
    preview = construct_preview(req, data)
    assert preview.sample["contributions"] == 5
    assert preview.sample["source_usable_pairs_before_analysis_validation"]["X2"] == 6
    assert preview.sample["all_missing_reasons"] == {"X3:source_missing": 1}
    weights = [row["weight"] for row in preview.contributions]
    np.testing.assert_allclose(weights, [0.5, 0.5, 1 / 3, 1 / 3, 1 / 3])
    for term in preview.model_terms:
        if term["kind"] != "continuous":
            continue
        values = np.asarray([row["values"][term["variable_id"]] for row in preview.contributions])
        expected = np.average(values, weights=weights)
        variance = np.average((values - expected) ** 2, weights=weights)
        assert term["resolved_scale"]["reference"] == pytest.approx(expected)
        assert term["resolved_scale"]["amount"] == pytest.approx(math.sqrt(variance))
        distribution = term["distribution"]
        assert distribution["scope"] == "final_common_contributions"
        assert distribution["points"][-1]["cumulative_weight_fraction"] == pytest.approx(1)
        assert sum(point["language_weight"] for point in distribution["points"]) == pytest.approx(2)


def test_nominal_reorder_keeps_mapping_and_ordinal_uses_explicit_order_without_spacing():
    kinds = ["ordinal", "nominal", "continuous"]
    req, data = request(kinds), rows(kinds)
    before = construct_preview(req, data)
    req.terms.reverse()
    for term in req.terms:
        if term.kind in {"nominal", "ordinal"}:
            term.levels.reverse()
    after = construct_preview(req, data)
    assert before.design == after.design
    assert before.planned_contrasts == after.planned_contrasts
    assert [m["code_id"] for m in before.model_terms[0]["index_variable_mapping"]] == ["b", "a"]
    assert before.model_terms[0]["order_used_for_prior"] is False


def test_missing_order_zero_variance_and_unset_prior_have_specific_reasons():
    preview = construct_preview(request(["ordinal"], order=False), rows(["ordinal"]))
    assert {issue.code for issue in preview.issues} == {"ordinal_order_unset"}
    data = rows(["continuous"])
    for row in data:
        row.cells["X1"].value = 0.0
    preview = construct_preview(request(["continuous"]), data)
    assert {issue.code for issue in preview.issues} == {"zero_variance"}
    req = request(["nominal"])
    req.terms[0].prior = None
    preview = construct_preview(req, rows(["nominal"]))
    assert {issue.code for issue in preview.issues} == {"index_prior_unset"}
    assert preview.design is None


def test_repeated_expansion_preserves_sources_without_increasing_language_weight():
    data = rows(["continuous"])
    expanded = data[0].model_copy(deep=True)
    expanded.wide_locations[0]["pointer"] = "/rows/expanded"
    data.append(expanded)
    preview = construct_preview(request(["continuous"]), data)
    assert preview.sample["contributions"] == 6
    assert preview.sample["weight_sum"] == pytest.approx(2)
    assert len(preview.contributions[0]["wide_locations"]) == 2
    expanded.cells["X1"].observation["pointer"] = "/different-original-observation"
    conflict = construct_preview(request(["continuous"]), data)
    assert "conflicting_contribution_facts" in {issue.code for issue in conflict.issues}
    assert conflict.status == "blocked"


def test_natural_units_and_joint_contrast_vectors_are_explicit():
    req = request(["nominal", "continuous"])
    obj = req.model_dump(mode="json")
    obj["terms"][1]["scale"] = dict(
        kind="natural_unit", reference=0.0, amount=10.0, unit="original units"
    )
    preview = construct_preview(
        ConstructionRequest.model_validate(obj), rows(["nominal", "continuous"])
    )
    contrast = next(c for c in preview.planned_contrasts if c["kind"] == "continuous_increment")
    assert contrast["original_delta"] == 10.0
    assert contrast["parameter_weights"] == {"beta:X2": 1.0}
    contrast = next(c for c in preview.planned_contrasts if c["kind"] == "category_comparison")
    assert sorted(contrast["parameter_weights"].values()) == [-1.0, 1.0]


def test_source_identity_binary_mapping_and_measurement_are_not_silently_changed():
    req, data = request(["continuous"]), rows(["continuous"])
    data[0].cells["X1"].code_id = "123"
    preview = construct_preview(req, data)
    assert "continuous_measurement_required" in {issue.code for issue in preview.issues}
    obj = req.model_dump(mode="json")
    obj["y_codes"]["absent"] = False
    with pytest.raises(ValueError):
        ConstructionRequest.model_validate(obj)
    data[0].wide_locations[0]["source_preparation_id"] = "other"
    # Caller provenance is opaque and does not authorize or block scientific input.
    assert construct_preview(req, data).issues


@pytest.mark.parametrize("categories", [2, 3, 5, 10])
def test_category_number_changes_marginal_sd_but_preserves_pairwise_sd(categories):
    req = request(["nominal"])
    obj = req.model_dump(mode="json")
    obj["terms"][0]["levels"] = [
        dict(code_id=str(i), label=str(i), source=location(f"/codes/{i}"))
        for i in range(categories)
    ]
    req = ConstructionRequest.model_validate(obj)
    data = []
    for i in range(categories):
        row = rows(["nominal"])[i % 6].model_copy(deep=True)
        row.society_object_key = f"S{i}"
        row.cells["X1"].code_id = str(i)
        row.cells["X1"].value = str(i)
        row.cells["X1"].observation["pointer"] = f"/X1/{i}"
        data.append(row)
    if categories < 4:
        # Keep both Y outcomes in the smallest synthetic sample.
        data[-1].language_object_key = "L1"
        data[-1].cells["Y"] = rows(["nominal"])[3].cells["Y"]
    preview = construct_preview(req, data)
    assert preview.status == "candidate"
    assert preview.model_terms[0]["centered_prior"]["marginal_sd"] == pytest.approx(
        math.sqrt((1 - 1 / categories) / 2)
    )
    assert all(c["prior_log_odds_sd"] == pytest.approx(1) for c in preview.planned_contrasts)
    np.testing.assert_allclose(
        np.asarray(preview.design["constraints"]) @ np.asarray(preview.design["prior_covariance"]),
        0,
        atol=1e-14,
    )


def test_prior_probability_check_reports_combination_widening_without_fit():
    baseline = prior_probability_summary(0, 1.5**2)
    assert baseline["probability_q025"] == pytest.approx(0.05, abs=0.001)
    many = prior_probability_summary(0, 1.5**2 + 3 * 0.5 * (1 - 1 / 5) + 3)
    assert many["probability_q025"] < 0.01
    assert many["probability_q975"] > 0.99
    assert many["probability_outside_001_099"] > baseline["probability_outside_001_099"]
    assert not many["fitted"]


def test_prior_configuration_changes_preview_without_changing_design():
    req = request(["nominal"])
    before = construct_preview(req, rows(["nominal"]))
    req.terms[0].prior.pairwise_log_odds_sd = 1.5
    after = construct_preview(req, rows(["nominal"]))
    assert before.preview_id != after.preview_id
    assert before.design["matrix"] == after.design["matrix"]
    assert before.design["prior_covariance"] != after.design["prior_covariance"]


def test_direct_scientific_inputs_require_no_application_evidence():
    req = request(["continuous"]).model_dump(mode="json")
    req.pop("source_preparation_id")
    for term in req["terms"]:
        term.pop("source")
        term.pop("representation_reason")
    data = [row.model_dump(mode="json") for row in rows(["continuous"])]
    for row in data:
        row.pop("wide_locations")
        for cell in row["cells"].values():
            cell.pop("observation")
    result = construct_preview(
        ConstructionRequest.model_validate(req), [CandidateRow.model_validate(row) for row in data]
    )
    assert result.status == "candidate"
    assert result.sample["weight_sum"] == pytest.approx(2)
    assert result.design["language_matrix"][0][1] == pytest.approx(
        -result.design["language_matrix"][1][1]
    )


def test_decomposition_uses_equal_language_family_means_on_resolved_scale():
    req = request(["continuous"])
    result = construct_preview(
        req,
        rows(["continuous"]),
        decomposition={"focal_variable_id": "X1", "between_prior": {"center": 0, "sd": 2}},
        family_roots={"L0": "F", "L1": "G"},
    )
    meta = result.design["family_decomposition"]
    assert meta["overall_mean"] == pytest.approx([0])
    assert meta["within_rank"] == 0
    assert meta["between_rank"] == 1
    assert meta["weight_policy"] == "equal_languages_within_family_and_overall"


@pytest.mark.parametrize("mixed", [False, True])
def test_language_predictor_has_same_aggregation_without_application_identity(mixed):
    kinds = ["continuous", "continuous"] if mixed else ["continuous"]
    spec = request(kinds).model_dump(mode="json")
    spec.pop("source_preparation_id")
    for i, term in enumerate(spec["terms"]):
        term["source_role"] = "language" if i == 0 else "society"
        term["source"] = None
    candidates = rows(kinds)
    for row in candidates:
        value = 2.0 if row.language_object_key == "L0" else 6.0
        row.cells["X1"].value = value
        row.cells["X1"].observation = None
    if not mixed:
        candidates = [candidates[0], candidates[3]]
        for row in candidates:
            row.society_object_key = None
    preview = construct_preview(ConstructionRequest.model_validate(spec), candidates)
    assert preview.status == "candidate"
    assert preview.sample["languages"] == 2
    assert preview.sample["weight_sum"] == pytest.approx(2)
    assert preview.design["likelihood_unit"] == "original_language"
    np.testing.assert_allclose(np.asarray(preview.design["language_matrix"])[:, 1], [-1, 1])
    assert len(preview.design["language_matrix"]) == 2
    assert len(preview.design["matrix"]) == (6 if mixed else 2)


def test_binary_preview_and_outcome_free_design_share_columns_and_constraints():
    from research_methods.models.bayesian_regression import (
        CenteredIndexPrior,
        FamilyDecomposition,
        IndexTerm,
        build_predictors,
    )

    kinds = ["nominal", "continuous"]
    req = request(kinds)
    observations = rows(kinds)
    roots = {row.language_object_key: row.language_object_key for row in observations}
    binary = construct_preview(
        req,
        observations,
        family_roots=roots,
        decomposition={"focal_variable_id": "X1", "between_prior": {"pairwise_log_odds_sd": 2}},
    )
    assert binary.status == "candidate"
    category, continuous = req.terms
    term = IndexTerm(
        **category.model_dump(exclude={"prior"}), prior=CenteredIndexPrior(pairwise_sd=1)
    )
    predictors = build_predictors(
        [term, continuous],
        [
            {k: row[k] for k in ("language_object_key", "society_object_key", "values")}
            for row in binary.contributions
        ],
        intercept_prior=req.intercept_prior,
        family_roots=roots,
        decomposition=FamilyDecomposition(
            focal_variable_id="X1", between_prior=CenteredIndexPrior(pairwise_sd=2)
        ),
    )
    assert predictors["issues"] == []
    assert predictors["weights"] == [row["weight"] for row in binary.contributions]
    assert predictors["design"] == {
        key: value
        for key, value in binary.design.items()
        if key not in {"fixed_part_prior_predictive", "prior_predictive_scope"}
    }
