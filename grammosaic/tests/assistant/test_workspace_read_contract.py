"""Workspace readers cross the registered tool output boundary intact."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.research.contracts import CreateResearch
from grammosaic.assistant.tasks.context import backend_research
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import ConflictError, NotFoundError
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_workspace_metadata_survives_registered_dispatch(tools):
    relationship_plans = [{"id": "saved-result", "workspace_plan": {"id": "original-plan"}}]
    tools.service.relationships = SimpleNamespace(
        plans=lambda *args, **kwargs: [{**plan, "jobs": []} for plan in relationship_plans]
    )
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    result = tools.call(tools.begin("alice", study["id"]), "workspace.read", {})
    assert result.status == "ok", result.error
    assert result.data["analyses"] == []
    assert result.data["relationship_plans"] == [{**relationship_plans[0], "jobs": []}]
    assert result.data["reports"] == []
    assert result.data["value"]["id"] == study["id"]


def test_assistant_read_keeps_scientific_state_and_ignores_browser_navigation(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    identity = study["id"]
    with tools.service.database.session() as session:
        row = tools.service.owned(session, "alice", identity)
        row.view = {**row.view, "analysis_scroll": 123, "inspector": "evidence"}
        row.view_version += 1
        session.commit()

    browser = tools.service.get("alice", identity)
    ctx = tools.begin("alice", identity)
    assert tools.read_current(ctx) == backend_research(browser)
    assert browser["view"]["analysis_scroll"] == 123
    assert ctx.research["view"]["analysis_scroll"] is None
    assert ctx.research["view_version"] == browser["view_version"]

    with tools.service.database.session() as session:
        row = tools.service.owned(session, "alice", identity)
        row.view = {**row.view, "analysis_scroll": -1}
        row.payload = {key: value for key, value in row.payload.items() if key != "requirements"}
        session.commit()

    with pytest.raises(ConflictError):
        tools.service.get("alice", identity)
    assert tools.read_current(ctx)["question"] == browser["question"]
    tools.service.relationships = SimpleNamespace(plans=lambda *args, **kwargs: [])
    for name in ("workspace.read", "research.context"):
        result = tools.call(ctx, name, {})
        assert result.status == "ok", result.error
        assert result.data["reading"]["question"] == browser["question"]


def test_assistant_projection_reads_current_evidence_and_checks_owner_and_cancellation(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    identity = study["id"]
    ctx = tools.begin("alice", identity)
    query = tools.read_current

    ctx.owner = "bob"
    with pytest.raises(NotFoundError):
        query(ctx)
    ctx.owner = "alice"

    with tools.service.database.session() as session:
        row = tools.service.owned(session, "alice", identity)
        row.payload = {**row.payload, "evidence": "new-selection"}
        session.commit()
    assert query(ctx)["evidence"] == "new-selection"

    ctx.cancel()
    with pytest.raises(ToolFailure) as cancelled:
        query(ctx)
    assert cancelled.value.code == "cancelled"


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
