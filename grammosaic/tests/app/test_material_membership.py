"""Adoption is shared by tools and HTTP; no model calls or scientific calculations."""

from types import SimpleNamespace

import pytest

from grammosaic.errors import ConflictError
from grammosaic.research.workspace import ResearchService
from tests.fixtures.measurements import definition, install_definitions
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op, seed_trial


def test_unadopted_candidates_cannot_enter_plan_or_exploration(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    service = client.app.state.relationships.research
    install_definitions(
        service, monkeypatch, {"grambank:synthetic": definition("grambank:synthetic")}
    )
    root = f"/api/researches/{research['id']}"
    variable = {"id": "grambank:synthetic", "sha256": "synthetic"}
    from grammosaic.research.materials import material_for
    from tests.fixtures.workspace import trial_item

    material = material_for(
        {key: value for key, value in trial_item(variable).items() if key != "id"}
    )
    requests = [
        ("/plans", op(title="Candidate", variables=[material]), 409),
        ("/exploration/read", {"variables": [material["id"]]}, 400),
        (
            "/exploration/map",
            {"variables": [material["id"]], "sample_variables": [material["id"]]},
            400,
        ),
    ]
    for path, body, status in requests:
        response = client.post(root + path, json=body)
        assert response.status_code == status, response.text
    added = client.post(root + "/bag", json={"variables": [variable]})
    assert added.status_code == 200
    material = added.json()["materials"][0]
    # A known viewing variable does not authorize a hidden unadopted sample variable.
    response = client.post(
        root + "/exploration/read",
        json={"variables": [material["id"]], "sample_variables": [material["id"], "missing"]},
    )
    assert response.status_code == 400, response.text
    trial = seed_trial(client, root, variables=[trial_item(variable)])
    # Removing a shelf entry does not invalidate the already saved trial.
    removed = client.delete(root + "/bag/" + material["id"])
    assert removed.status_code == 200
    assert removed.json()["exclusions"] == []
    assert client.get(root + "/trial").json() == trial


def test_saved_research_and_owned_products_remain_available_after_shelf_removal():
    record = SimpleNamespace(
        payload={
            "bag": ["shelf-material"],
            "materials": [{"id": "shelf-material", "measurement": {"id": "shelf"}}],
            "products": [{"measurement": {"id": "derived"}}],
            "plans": [{"variables": [{"measurement": {"id": "planned"}}]}],
            "trial": {"variables": [{"measurement": {"id": "trial"}}]},
        }
    )
    ResearchService.require_adopted_variables(
        None, record, {"shelf", "derived", "planned", "trial"}
    )
    with pytest.raises(ConflictError, match="材料架"):
        ResearchService.require_adopted_variables(None, record, {"candidate"})
