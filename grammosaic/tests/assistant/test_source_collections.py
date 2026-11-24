"""Initial research can read actual collection choices without a prepared sample."""

from types import SimpleNamespace

from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.types import Invocation
from grammosaic.assistant.workflows.capabilities import discoverable_tools
from grammosaic.config import ResourceConfig


def test_current_collections_preserve_the_shared_reader_value_without_preparing():
    ctx = Invocation("owner", "study", {"evidence": None, "view": {}})
    value = {
        "available": True,
        "state": "ready",
        "collections": [{"id": "source-collection", "name": "Published collection"}],
    }
    calls = []

    def status(**kwargs):
        calls.append(kwargs)
        return value

    tools = ResearchTools(
        SimpleNamespace(evidence=None, get=lambda *a: ctx.research),
        ResourceConfig(),
        preparations=SimpleNamespace(assets=SimpleNamespace(status=status)),
    )
    tools.resource_versions = lambda: {}
    skills = SkillRegistry()
    permitted = discoverable_tools(tools.tools)
    assert "data.assets" in permitted
    assert "tools" not in skills.load("analysis", "binary-design")
    result = tools.call(ctx, "data.assets", {})
    assert result.status == "ok"
    assert result.data["value"]["collections"] == value["collections"]
    assert calls == [{}]
    assert tools.call(ctx, "data.assets", {"retry": True}).status == "error"
    assert calls == [{}]


def test_loading_and_stopped_source_read_do_not_claim_ready_or_publish_late_value():
    ctx = Invocation("owner", "study", {"evidence": None, "view": {}})
    tools = ResearchTools(
        SimpleNamespace(evidence=None, get=lambda *a: ctx.research),
        ResourceConfig(),
        preparations=SimpleNamespace(
            assets=SimpleNamespace(status=lambda: {"available": False, "state": "loading"})
        ),
    )
    tools.resource_versions = lambda: {}
    result = tools.call(ctx, "data.assets", {})
    assert result.status == "ok" and result.data["value"]["state"] == "loading"
    assert result.data["value"]["available"] is False

    def stop():
        ctx.cancel()
        return {"available": True, "state": "ready"}

    tools.preparations.assets.status = stop
    before = dict(ctx.results)
    assert tools.call(ctx, "data.assets", {}).status == "error"
    assert ctx.results == before
