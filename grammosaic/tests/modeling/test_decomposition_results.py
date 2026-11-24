"""Synthetic joint draw algebra; no fitting or model calls."""

import numpy as np
import pytest
from research_methods.models.binary.decomposition_results import derive_decomposition

from grammosaic.modeling.methods.family_comparisons import comparison_options
from tests.fixtures.modeling.family_comparisons import family, material


def test_continuous_paired_difference_preserves_covariance_and_units():
    design = dict(
        focal_variable_id="x",
        kind="continuous",
        within_parameters=["w"],
        between_parameters=["b"],
        language_keys=["a", "b"],
        within_values=[[-1], [1]],
        between_values=[[-2], [2]],
        unidentified_parameter_directions=[],
    )
    joint = dict(
        input_id="i",
        draws=3,
        focal_global_coefficients=dict(continuous=dict(w=[1, 2, 3], b=[2, 3, 4])),
    )
    result = derive_decomposition(
        design,
        dict(resolved_scale=dict(original_delta=4, amount=2, original_unit="years")),
        joint,
        input_id="i",
        design_columns=["w", "b"],
    )
    assert [r.estimand for r in result.contrasts] == [
        "within_family",
        "between_family",
        "between_minus_within",
    ]
    assert result.contrasts[-1].log_odds.mean == 2
    assert result.contrasts[-1].log_odds.sd == 0
    assert result.contrasts[-1].original_delta == 4
    assert all(r.identified_by_design for r in result.contrasts)
    with pytest.raises(ValueError, match="identity"):
        derive_decomposition(design, {}, joint, input_id="wrong", design_columns=["w", "b"])


@pytest.mark.parametrize("kind", ["nominal", "ordinal"])
def test_every_direction_and_rank_deficient_contrast(kind):
    design = dict(
        focal_variable_id="x",
        kind=kind,
        codes=["a", "b", "c"],
        within_parameters=["wa", "wb", "wc"],
        between_parameters=["ba", "bb", "bc"],
        language_keys=["a", "b"],
        within_values=[[-1, 1, 0], [1, -1, 0]],
        between_values=[[0, 0, 0], [0, 0, 0]],
        unidentified_parameter_directions=np.eye(6)[2:].tolist(),
    )
    source = dict(
        wa=[-1, -2, -3], wb=[1, 2, 3], wc=[0, 0, 0], ba=[0, 0, 0], bb=[0, 0, 0], bc=[0, 0, 0]
    )
    result = derive_decomposition(
        design,
        {},
        dict(input_id="i", draws=3, focal_global_coefficients=dict(category=source)),
        input_id="i",
        design_columns=list(source),
    )
    assert len(result.contrasts) == 18
    contrasts = {(r.contrast_id, r.estimand): r for r in result.contrasts}
    assert contrasts["a→b", "within_family"].identified_by_design
    assert not contrasts["a→c", "within_family"].identified_by_design
    assert contrasts["a→b", "between_family"].information_reason
    assert (
        contrasts["a→b", "within_family"].log_odds.mean
        == -contrasts["b→a", "within_family"].log_odds.mean
    )


def test_family_eligibility_checks_requested_composition_direction():
    value = family()
    roots = [s.family_root for s in value.support]
    design = dict(
        language_family_roots=[root for root in roots for _ in range(2)],
        within_values=[row for root in roots for row in [[-1, 1, 0], [1, -1, 0]]],
    )
    assert comparison_options(
        value, input_id="i", result_id="r", contrast_id="a→b", decomposition=design
    ).eligible_family_roots == ["ten", "other"]
    # Plenty of category mass but all languages have the same composition.
    design["within_values"] = np.zeros((8, 3)).tolist()
    options = comparison_options(
        value, input_id="i", result_id="r", contrast_id="a→b", decomposition=design
    )
    assert options.eligible_family_roots == []
    assert options.estimand == "within_family"


def test_selected_family_relation_is_within_and_marks_absent_information():
    from grammosaic.modeling.methods import additive_contracts as c
    from grammosaic.modeling.methods.family_comparisons import derive_comparison

    value = family()
    roots = [s.family_root for s in value.support]
    design = dict(
        language_family_roots=roots,
        within_values=np.zeros((4, 3)).tolist(),
    )
    result = derive_comparison(
        value,
        dict(
            index_variable_mapping=[
                dict(code_id=code, parameter=f"u{i + 1}") for i, code in enumerate(value.codes)
            ]
        ),
        material(),
        c.FamilyComparisonRequest(family_root="ten", contrast_id="a→b"),
        input_id="input",
        result_id="result",
        decomposition=design,
    )
    assert result.estimand == "within_family"
    assert "pooling" in result.information_reason


def test_opposite_level_associations_remain_opposite_with_paired_layer_difference():
    design = dict(
        focal_variable_id="x",
        kind="continuous",
        within_parameters=["w"],
        between_parameters=["b"],
        language_keys=["a", "b", "c", "d"],
        within_values=[[-1], [1], [-1], [1]],
        between_values=[[-2], [-2], [2], [2]],
        unidentified_parameter_directions=[],
    )
    term = dict(resolved_scale=dict(original_delta=1, amount=1, original_unit="years"))
    joint = dict(
        input_id="i",
        draws=3,
        focal_global_coefficients=dict(continuous=dict(w=[-3, -2, -1], b=[1, 2, 3])),
    )
    result = derive_decomposition(design, term, joint, input_id="i", design_columns=["w", "b"])
    within, between, difference = result.contrasts
    assert within.log_odds.q975 < 0 < between.log_odds.q025
    assert difference.log_odds.mean == 4
    assert difference.log_odds.sd == 0
    assert difference.parameter_weights == {"b": 1.0, "w": -1.0}


def test_focal_direction_with_full_design_confounding_and_roundoff():
    design = dict(
        focal_variable_id="x",
        kind="continuous",
        within_parameters=["w"],
        between_parameters=["b"],
        language_keys=["a", "b", "c", "d"],
        within_values=[[1e-17], [-1e-17], [0], [0]],
        between_values=[[-2], [-2], [2], [2]],
        unidentified_parameter_directions=[[0, 1, 0], [0, 0, 1]],
    )
    # The alternative predictor duplicates the between-family column.
    design["unidentified_parameter_directions"][1] = [1, 0, -1]
    joint = dict(
        input_id="i",
        draws=3,
        focal_global_coefficients=dict(continuous=dict(w=[-3, -2, -1], b=[1, 2, 3])),
    )
    term = dict(resolved_scale=dict(original_delta=1, amount=1, original_unit="years"))
    within, between, difference = derive_decomposition(
        design, term, joint, input_id="i", design_columns=["adjustment", "w", "b"]
    ).contrasts
    assert not within.has_focal_direction_support and not within.identified_by_design
    assert between.has_focal_direction_support and not between.identified_by_design
    assert "complete fixed design" in between.information_reason
    assert not difference.identified_by_design
