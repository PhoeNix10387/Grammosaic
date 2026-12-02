"""Installed-source status has the same identities at HTTP and assistant boundaries."""

from concurrent.futures import Future

from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.workspace import clients, create  # noqa: F401


def test_ready_source_status_preserves_identity_for_http_and_assistant(clients, monkeypatch):
    client, _, config = clients
    assets = client.app.state.preparations.assets
    expected = {
        "available": True,
        "state": "ready",
        "asset_id": "installed-foundation-content",
        "asset_version": "research-data-0.2",
        "collections": [{"id": "original-collection", "name": "Installed original collection"}],
    }
    ready = Future()
    ready.set_result(expected)
    monkeypatch.setattr(assets, "warmup", lambda **kwargs: ready)
    response = client.get("/api/data-assets")
    assert response.status_code == 200, response.text
    for key, value in expected.items():
        assert response.json()[key] == value
    tools = ResearchTools(client.app.state.assistant.store.service, config,
                          preparations=client.app.state.preparations)
    ctx = tools.begin("user_a", create(client)["id"])
    result = tools.call(ctx, "data.assets", {})
    assert result.status == "ok", result.error
    for key, value in expected.items():
        assert result.data["value"][key] == value
    assert result.data["value"] == response.json()
