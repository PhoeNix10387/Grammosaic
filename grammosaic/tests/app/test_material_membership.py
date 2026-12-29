"""Adoption is shared by tools and HTTP; no model calls or scientific calculations."""

from types import SimpleNamespace

import pytest

from grammosaic.errors import ConflictError
from grammosaic.research.workspace import ResearchService
from tests.fixtures.measurements import definition, install_definitions
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


def test_unadopted_candidates_cannot_enter_exploration(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    service = client.app.state.research
    install_definitions(
        service, monkeypatch, {"grambank:synthetic": definition("grambank:synthetic")}
    )
    root = f"/api/researches/{research['id']}"
    variable = {"id": "grambank:synthetic", "sha256": "synthetic"}
    from grammosaic.research.materials import material_for

    material = material_for(
        {"measurement": variable, "name": "Candidate", "scope": {"kind": "language"}}
    )
    requests = [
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
    removed = client.delete(root + "/bag/" + material["id"])
    assert removed.status_code == 200
    assert removed.json()["exclusions"] == []
    assert removed.json()["materials"] == [material]


def test_saved_research_and_owned_products_remain_available_after_shelf_removal():
    record = SimpleNamespace(
        payload={
            "bag": ["shelf-material"],
            "materials": [{"id": "shelf-material", "measurement": {"id": "shelf"}}],
            "products": [{"measurement": {"id": "derived"}}],
        }
    )
    ResearchService.require_adopted_variables(None, record, {"shelf", "derived"})
    with pytest.raises(ConflictError, match="保存到本研究"):
        ResearchService.require_adopted_variables(None, record, {"candidate"})
