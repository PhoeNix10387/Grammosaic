"""Resolve declared choices against miniature owned sources; no numerical work."""

from copy import deepcopy

from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import specification
from tests.fixtures.workspace import clients as clients  # noqa: F401


def test_design_binds_actual_sources_without_inventing_parameters(frozen):
    f = frozen
    original = specification()
    term = original["terms"][0]
    design = {
        key: original[key]
        for key in (
            "y_id",
            "y_codes",
            "society_collection_id",
            "intercept_prior",
            "scope",
            "parameters",
        )
    }
    design["terms"] = [
        {
            "kind": term["kind"],
            "variable_id": term["variable_id"],
            "code_ids": [level["code_id"] for level in term["levels"]],
            "representation_reason": term["representation_reason"],
            "prior": term["prior"],
        }
    ]
    import pytest
    from pydantic import ValidationError

    from grammosaic.app.preparations.review import FrozenAccessError
    from grammosaic.app.preparations.review_contracts import BindDesignRequest
    from grammosaic.app.relationships.design import ResearchDesign

    service = f.a.app.state.relationships.research.frozen_reviews
    binding = service.bind_design(
        f.owner,
        f.research["id"],
        f.payload["id"],
        BindDesignRequest(**f.ref, design=ResearchDesign(**design)),
    )
    value = binding.specification.model_dump(mode="json")
    assert value["source_preparation_id"] == f.source.id
    assert value["parameters"] == design["parameters"]
    assert value["intercept_prior"] == design["intercept_prior"]
    assert value["terms"][0]["prior"] == term["prior"]
    assert value["terms"][0]["source"]["source_preparation_id"] == f.source.id
    for level in value["terms"][0]["levels"]:
        assert level["source"]["source_preparation_id"] == f.source.id
    missing = deepcopy(design)
    del missing["intercept_prior"]
    with pytest.raises(ValidationError):
        ResearchDesign(**missing)
    changed = deepcopy(design)
    changed["terms"][0]["code_ids"] = ["invented", "b"]
    with pytest.raises(FrozenAccessError) as failure:
        service.bind_design(
            f.owner,
            f.research["id"],
            f.payload["id"],
            BindDesignRequest(**f.ref, design=ResearchDesign(**changed)),
        )
    assert failure.value.status_code == 422
    assert (
        failure.value.issues[0].message == "Predictor category is not an original substantive code"
    )
    wrong_y = deepcopy(design)
    wrong_y["y_codes"] = {"unknown-zero": 0, "unknown-one": 1}
    with pytest.raises(FrozenAccessError) as failure:
        service.bind_design(
            f.owner,
            f.research["id"],
            f.payload["id"],
            BindDesignRequest(**f.ref, design=ResearchDesign(**wrong_y)),
        )
    assert (
        failure.value.issues[0].message
        == "Y mapping must use substantive codes in the actual preparation"
    )
    ordered = deepcopy(design)
    ordered["terms"][0].update(kind="ordinal", ordered_code_ids=["b", "a"])
    binding = service.bind_design(
        f.owner,
        f.research["id"],
        f.payload["id"],
        BindDesignRequest(**f.ref, design=ResearchDesign(**ordered)),
    )
    assert binding.specification.terms[0].ordered_code_ids == ["b", "a"]
