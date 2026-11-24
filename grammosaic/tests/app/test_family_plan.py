"""Family choices survive material selection and scientific source binding; no fits."""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from grammosaic.app.preparations.review_contracts import BindDesignRequest
from grammosaic.app.relationships.design import ResearchDesign
from grammosaic.research.objects import PlanDefinition, to_execution_design
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import specification
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.measurements import install_definitions
from tests.fixtures.requested_analysis import design_from_specification
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op, plan_content


def family_config():
    return dict(
        intercept_prior=dict(sigma=1, probability=0.05),
        coefficient=dict(focal_variable_id="dplace:X", prior=dict(sigma=1, probability=0.05)),
    )


@pytest.mark.parametrize("decomposed", [False, True])
def test_family_plan_saved_from_materials_and_compiled_without_changing_priors(
    frozen, monkeypatch, decomposed
):
    f = frozen
    service = f.a.app.state.relationships.research
    monkeypatch.setattr(service.evidence, "measurements", lambda _: None)
    monkeypatch.setattr(
        service.evidence, "card", lambda identity: {"parameter": {"Name": identity}, "codes": []}
    )
    descriptions = {v.description.id: v.description for v in f.source.variables}
    install_definitions(service, monkeypatch, descriptions)
    monkeypatch.setattr(
        service.preparations.assets,
        "ready",
        lambda: SimpleNamespace(variables=lambda ids: [descriptions[i] for i in ids]),
    )
    root = f"/api/researches/{f.research['id']}"
    measurements = [{"id": key, "sha256": "synthetic"} for key in descriptions]
    response = f.a.post(root + "/bag", json={"variables": measurements})
    assert response.status_code == 200, response.text
    materials = response.json()["materials"]
    assert all(m["id"] != m["measurement"]["id"] for m in materials)
    design = design_from_specification(specification())
    design.pop("scope")
    design["family_heterogeneity"] = family_config()
    if decomposed:
        design["family_decomposition"] = {
            "focal_variable_id": "dplace:X",
            "between_prior": {"pairwise_log_odds_sd": 0.6},
        }
    saved = f.a.post(root + "/plans", json=op(variables=materials, definition=design))
    assert saved.status_code == 200, saved.text
    plan = saved.json()
    assert plan["definition"]["family_heterogeneity"] == family_config()
    assert f.a.get(root + "/plans/" + plan["id"]).json() == plan
    execution = to_execution_design(PlanDefinition.model_validate(plan["definition"]))
    binding = service.frozen_reviews.bind_design(
        f.owner,
        f.research["id"],
        f.payload["id"],
        BindDesignRequest(**f.ref, design=execution),
    )
    assert binding.specification.family_heterogeneity.model_dump() == family_config()
    assert binding.specification.parameters.model_dump() == design["parameters"]
    assert (
        binding.specification.family_decomposition.model_dump()
        if binding.specification.family_decomposition
        else None
    ) == plan["definition"].get("family_decomposition")
    wrong = {
        **design,
        "family_heterogeneity": {
            **family_config(),
            "coefficient": {
                "focal_variable_id": materials[0]["id"],
                "prior": dict(sigma=1, probability=0.05),
            },
        },
    }
    rejected = f.a.post(root + "/plans", json=op(variables=materials, definition=wrong))
    assert rejected.status_code == (422 if decomposed else 409), rejected.text

    # Removing focal X in the shared plan removes only its coefficient block.
    without_x = {
        **plan["definition"],
        "terms": [],
        "parameters": {"phylogeny": None, "spatial": None},
    }
    response = f.a.patch(
        root + "/plans/" + plan["id"],
        json=op(expected_version=plan["version"], **plan_content(plan, definition=without_x)),
    )
    assert response.status_code == 200, response.text
    changed = response.json()
    assert changed["definition"]["terms"] == []
    assert changed["definition"]["family_decomposition"] is None
    assert changed["definition"]["society_collection_id"] is None
    assert changed["definition"]["family_heterogeneity"] == {
        "intercept_prior": {"sigma": 1, "probability": 0.05},
        "coefficient": None,
    }
    assert to_execution_design(PlanDefinition.model_validate(changed["definition"]))

    # Preparation snapshots only the actual Y, ignoring the retained unused X.
    preparation = service.preparations
    monkeypatch.setattr(service.evidence, "cards", {"grambank:Y": {"sha256": "synthetic"}})
    monkeypatch.setattr(
        preparation.assets,
        "ready",
        lambda *args: SimpleNamespace(
            id="synthetic-assets",
            manifest={"area_catalog_id": "synthetic-area"},
            variables=lambda ids: [descriptions[identity] for identity in ids],
        ),
    )
    monkeypatch.setattr(preparation.assets, "catalog", lambda *args: None)
    queued = []
    monkeypatch.setattr(preparation, "dispatch", queued.append)
    response = f.a.post(
        root + "/plans/" + plan["id"] + "/prepare", json=op(expected_version=changed["version"])
    )
    assert response.status_code == 200, response.text
    assert response.json()["input"]["variables"] == ["grambank:Y"]
    assert response.json()["input"]["society_collection_id"] is None
    assert len(queued) == 1


def test_execution_requires_focal_x_and_explicit_valid_priors():
    design = design_from_specification(specification())
    assert ResearchDesign.model_validate(design).family_heterogeneity is None
    design["family_heterogeneity"] = {
        **family_config(),
        "coefficient": {
            "focal_variable_id": "dplace:absent",
            "prior": dict(sigma=1, probability=0.05),
        },
    }
    with pytest.raises(ValidationError, match="specified X"):
        ResearchDesign.model_validate(design)
    design["family_heterogeneity"] = {
        **family_config(),
        "coefficient": {
            "focal_variable_id": "dplace:X",
            "prior": {"sigma": 0, "probability": 0.05},
        },
    }
    with pytest.raises(ValidationError):
        PlanDefinition.model_validate(
            {key: value for key, value in design.items() if key != "scope"}
        )
