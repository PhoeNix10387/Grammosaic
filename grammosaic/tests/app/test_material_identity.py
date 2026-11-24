"""Material presentation and shelf membership are not scientific exclusions."""

from grammosaic.research.choices import choice_value
from tests.fixtures.measurements import definition, install_definitions
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_rename_remove_exclude_and_restore_share_canonical_material(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.relationships.research
    install_definitions(
        service,
        monkeypatch,
        {
            "grambank:synthetic": definition("grambank:synthetic", name="Original"),
        },
    )
    root = "/api/researches/" + create(client)["id"]
    measurement = {"id": "grambank:synthetic", "sha256": "synthetic"}
    saved = client.post(root + "/bag", json={"variables": [measurement]}).json()
    material = saved["materials"][0]
    identity = material["id"]
    response = client.patch(root + "/materials/" + identity, json=op(name="New name"))
    assert response.status_code == 200, response.text
    renamed = response.json()["materials"][0]
    assert renamed["id"] == identity and renamed["name"] == "New name"
    assert choice_value({"variables": [material]}, "variables") == choice_value(
        {"variables": [renamed]}, "variables"
    )
    removed = client.delete(root + "/bag/" + identity).json()
    assert removed["bag"] == [] and removed["exclusions"] == []
    restored = client.post(root + "/bag", json={"material_ids": [identity]}).json()
    assert restored["materials"][0]["name"] == "New name"
    response = client.post(
        root + "/exclusions",
        json=op(kind="measurement", id=measurement["id"], reason="Concept mismatch"),
    )
    assert response.status_code == 200, response.text
    assert response.json()["bag"] == []
    assert client.post(root + "/bag", json={"material_ids": [identity]}).status_code == 409
    response = client.request(
        "DELETE", root + "/exclusions/measurement/" + measurement["id"], json=op()
    )
    assert response.status_code == 200, response.text
    assert response.json()["exclusions"] == [] and response.json()["bag"] == []
    assert client.post(root + "/bag", json={"material_ids": [identity]}).json()["bag"] == [identity]
