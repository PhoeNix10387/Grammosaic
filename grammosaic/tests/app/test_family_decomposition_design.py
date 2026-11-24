"""Shared decomposition choices retain actual priors and scientific targets."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from grammosaic.app.relationships.design import ResearchDesign
from grammosaic.modeling.methods.method_reading import method_reading
from grammosaic.research.objects import PlanDefinition, to_execution_design
from grammosaic.research.reading import plan_overview


def definition():
    return dict(
        y_id="grambank:Y",
        y_codes={"zero": 0, "one": 1},
        society_collection_id="synthetic",
        intercept_prior={"center": 0, "sd": 1.5},
        parameters={"phylogeny": None, "spatial": None},
        terms=[
            dict(
                variable_id="dplace:X",
                kind="continuous",
                representation_reason="Units",
                unit="unit",
                scale={"kind": "language_weighted_sd"},
                prior={"center": 0.3, "sd": 0.7},
            )
        ],
        family_decomposition=dict(
            focal_variable_id="dplace:X", between_prior={"center": -0.2, "sd": 1.1}
        ),
    )


def test_execution_and_overview_retain_decomposition_and_actual_priors():
    saved = PlanDefinition(**definition())
    execution = to_execution_design(saved)
    assert execution.family_decomposition == saved.family_decomposition
    assert execution.terms[0].prior.sd == 0.7
    plan = dict(
        id="p",
        title="Title",
        question="Question",
        version=1,
        definition=saved.model_dump(mode="json"),
        variables=[],
        scope={},
        analysis_plan_id=None,
        choice_reasons=[],
    )
    overview = plan_overview(
        plan,
        dict(variables=[], objective={}, planned_outputs=[], method_readiness={}, preparation=None),
    )
    assert overview["model"]["family_decomposition"] == saved.family_decomposition.model_dump()
    reading = method_reading(plan["definition"])
    assert reading["family_decomposition"]["within_prior"] == saved.terms[0].prior.model_dump()
    assert (
        reading["family_decomposition"]["between_prior"]
        == saved.family_decomposition.between_prior.model_dump()
    )
    assert reading["probability_outputs"]["status"] == "supported_after_fit"
    assert "between(B_l)" in reading["observation"]["society_linear_predictor"]


@pytest.mark.parametrize("change", ["focal", "prior", "coefficient"])
def test_execution_rejects_scientific_mismatch(change):
    value = deepcopy(definition())
    if change == "focal":
        value["family_decomposition"]["focal_variable_id"] = "dplace:missing"
    elif change == "prior":
        value["family_decomposition"]["between_prior"] = {"pairwise_log_odds_sd": 1}
    else:
        value["terms"].append({**value["terms"][0], "variable_id": "dplace:other"})
        value["family_heterogeneity"] = dict(
            coefficient=dict(
                focal_variable_id="dplace:other", prior={"sigma": 1, "probability": 0.05}
            )
        )
    with pytest.raises(ValidationError):
        ResearchDesign(**value, scope={})
