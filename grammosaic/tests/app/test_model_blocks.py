"""Shared model composition, draft saving and execution use the same explicit blocks."""

from itertools import product

import pytest
from pydantic import ValidationError

from grammosaic.app.relationships.defaults import design_defaults
from grammosaic.app.relationships.design import ResearchDesign
from grammosaic.research.material_scope import execution_scope
from grammosaic.research.objects import (
    PlanDefinition,
    PlanScope,
    method_readiness,
    to_execution_design,
)
from grammosaic.research.plan_defaults import adopt_starting_design


def definition(*, x=False, bm=False, spatial=False, intercept=False, coefficient=False):
    defaults = design_defaults()
    return dict(
        y_id="grambank:Y",
        y_codes={"no": 0, "yes": 1},
        society_collection_id="EA" if x or spatial else None,
        terms=[
            dict(
                variable_id="dplace:X",
                kind="nominal",
                representation_reason="Original categories",
                code_ids=["a", "b"],
                prior=defaults.category_prior.model_dump(),
            )
        ]
        if x
        else [],
        intercept_prior=defaults.intercept_prior.model_dump(),
        parameters=dict(
            phylogeny=defaults.parameters.phylogeny.model_dump() if bm else None,
            spatial=defaults.parameters.spatial.model_dump() if spatial else None,
        ),
        family_heterogeneity=dict(
            intercept_prior=dict(sigma=1, probability=0.05) if intercept else None,
            coefficient=dict(focal_variable_id="dplace:X", prior=dict(sigma=1, probability=0.05))
            if coefficient
            else None,
        )
        if intercept or coefficient
        else None,
    )


@pytest.mark.parametrize(
    "x,bm,spatial,intercept,coefficient", list(product([False, True], repeat=5))
)
def test_all_explicit_compositions_share_execution_validation(
    x, bm, spatial, intercept, coefficient
):
    value = definition(x=x, bm=bm, spatial=spatial, intercept=intercept, coefficient=coefficient)
    draft = PlanDefinition.model_validate(value)
    if coefficient and not x:
        assert not method_readiness(draft)["complete"]
        with pytest.raises(ValidationError, match="specified X"):
            ResearchDesign.model_validate({**value, "scope": PlanScope().model_dump()})
        return
    assert method_readiness(draft)["complete"]
    assert to_execution_design(draft).model_dump(exclude={"scope"}) == draft.model_dump()
    adopted = adopt_starting_design(
        draft, ["grambank:Y", "dplace:unused"], lambda _: pytest.fail("No source read needed")
    )
    assert adopted == draft


def test_language_only_unrestricted_scope_needs_no_disabled_structure_assets():
    class NoAssets:
        def metadata(self, *_):
            pytest.fail("Unrestricted scope must not load classification or spatial assets")

    scope = PlanScope()
    assert execution_scope(NoAssets(), scope) == scope


def test_social_structure_requires_chosen_collection_but_pure_language_does_not():
    value = definition(spatial=True)
    value["society_collection_id"] = None
    assert not method_readiness(PlanDefinition.model_validate(value))["complete"]
    assert method_readiness(PlanDefinition.model_validate(definition()))["complete"]
