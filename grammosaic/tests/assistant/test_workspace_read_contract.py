"""Workspace readers cross the registered tool output boundary intact."""

from types import SimpleNamespace
from uuid import uuid4

from grammosaic.app.research.contracts import CreateResearch
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_workspace_metadata_survives_registered_dispatch(tools):
    relationship_plans = [{"id": "saved-result", "workspace_plan": {"id": "original-plan"}}]
    tools.service.relationships = SimpleNamespace(
        plans=lambda *args: relationship_plans, jobs=lambda *args: []
    )
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    result = tools.call(tools.begin("alice", study["id"]), "workspace.read", {})
    assert result.status == "ok", result.error
    assert result.data["analyses"] == []
    assert result.data["relationship_plans"] == [{**relationship_plans[0], "jobs": []}]
    assert result.data["reports"] == []
    assert result.data["value"]["id"] == study["id"]


def test_literature_writes_preserve_partial_change_receipts(tools):
    from grammosaic.assistant.skills.registry import SkillRegistry

    for name in ("workspace.literature.add", "workspace.literature.remove"):
        tool = tools.tools[name]
        assert tool.effect == "workspace_write"
        receipt = (
            {"id": "study", "version": 2, "literature": [{"work_id": "work"}]}
            if name.endswith("add")
            else {"id": "study", "version": 3, "removed": {"literature": ["work"]}}
        )
        assert tool.output.model_validate({"value": receipt}).model_dump() == {"value": receipt}
    skill = SkillRegistry().load("literature")
    assert "tools" not in skill
