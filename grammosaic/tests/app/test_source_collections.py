"""Installed-source status has the same identities at HTTP and assistant boundaries."""

from concurrent.futures import Future
from types import SimpleNamespace

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.types import Invocation
from tests.fixtures.workspace import clients as clients  # noqa: F401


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
    ctx = Invocation("owner", "study", {"evidence": None, "view": {}})
    tools = ResearchTools(
        SimpleNamespace(evidence=None, get=lambda *args: ctx.research),
        config,
        preparations=client.app.state.preparations,
    )
    tools.resource_versions = lambda: {}
    result = tools.call(ctx, "data.assets", {})
    assert result.status == "ok", result.error
    for key, value in expected.items():
        assert result.data["value"][key] == value
    assert result.data["value"] == response.json()
