"""Strict current types and consumer shapes; synthetic data, no numerical model calls."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from grammosaic.modeling.methods import additive_contracts as c


@pytest.fixture
def example_packet():
    return json.loads(Path("tests/fixtures/modeling/additive-contract-examples.json").read_text())


def test_arbitrary_terms_explicit_priors_and_strict_roles(example_packet):
    spec = c.parse_specification(example_packet["specification"])
    assert len(spec.terms) == 3
    assert spec.intercept_prior.sd == 1.5
    assert {t.kind for t in spec.terms} == {"nominal", "continuous"}
    for field, value in (("invented", True), ("y_codes", {"absent": False, "present": 1})):
        changed = spec.model_dump(mode="json")
        changed[field] = value
        with pytest.raises(ValidationError):
            c.parse_specification(changed)
    changed = spec.model_dump(mode="json")
    changed["terms"].append(changed["terms"][0])
    with pytest.raises(ValidationError, match="one explicit role"):
        c.parse_specification(changed)


def test_explicit_v3_identity_and_no_old_parameter_conversion(example_packet):
    value = example_packet["specification"]
    assert c.frozen_specification(value).observation_model == c.OBSERVATION_MODEL
    for marker in (None, "contribution-weighted-bernoulli-v1"):
        changed = {**value, "observation_model": marker}
        with pytest.raises(ValueError, match="current language-level relationship"):
            c.frozen_specification(changed)
    for version in (None, "wide-index-binary-nominal-relationship-v2", "unknown"):
        value["version"] = version
        with pytest.raises(ValueError, match="v3"):
            c.parse_specification(value)
    value["version"] = c.CONTRACT
    value["terms"][0]["prior"] = {"center": 0.0, "marginal_sd": 1.5}
    with pytest.raises(ValidationError):
        c.parse_specification(value)


def test_typed_input_result_and_joint_contrast_units(example_packet):
    assert (
        example_packet["evidence_kind"]
        == "synthetic_contract_shapes_not_prepared_not_fitted_not_owned"
    )
    specification = c.parse_specification(example_packet["specification"])
    input_view = c.InputView.model_validate(example_packet["input_view"])
    result = c.ResultView.model_validate(example_packet["result_view"])
    assert input_view.specification == specification == result.input.specification
    assert input_view.execution_code_matches is False
    assert all(not d.posterior_available for d in input_view.planned_contrasts)
    assert all(d.posterior_available for d in result.contrasts)
    assert c.ResultView.model_validate_json(result.model_dump_json()) == result
    assert result.input.design.free_global_intercept is True
    assert all(
        t.centered_prior.within_block_independent is False
        for t in result.input.terms
        if isinstance(t, c.IndexTermView)
    )
    increment = next(
        d.definition for d in result.contrasts if isinstance(d.definition, c.ContinuousIncrement)
    )
    assert increment.original_delta > 0
    bad = result.model_dump(mode="json")
    bad["contrasts"][0]["odds_ratio"]["median"] = 1.1
    with pytest.raises(ValidationError, match="joint log-odds"):
        c.ResultView.model_validate(bad)


def test_nullable_order_is_an_actionable_support_question_not_a_numeric_guess(example_packet):
    value = example_packet["specification"]
    ordinal = next(t for t in value["terms"] if t["kind"] == "nominal")
    ordinal["kind"] = "ordinal"
    ordinal["ordered_code_ids"] = ordinal["order_source"] = None
    spec = c.parse_specification(value)
    assert next(t for t in spec.terms if t.kind == "ordinal").ordered_code_ids is None
    with pytest.raises(ValidationError):
        c.ContinuousSpecificationTerm.model_validate({**value["terms"][0], "kind": "continuous"})


def test_old_family_root_bm_cannot_be_read_as_global_root(example_packet):
    value = example_packet["input_view"]
    assert c.InputView.model_validate(value).phylogeny == "normalized_global_root_bm"
    value["phylogeny"] = "normalized_full_family_root_bm"
    with pytest.raises(ValidationError):
        c.InputView.model_validate(value)
