"""Missing workbench tool entries share readers and authorization boundaries."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from grammosaic.assistant.tasks.autoresearch import permitted
from grammosaic.assistant.tools.handlers.workspace import (
    ReportRead,
    ScopeOptionsRead,
    WorkspaceTools,
)
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.research.material_scope import MaterialScopeOptions
from grammosaic.research.objects import Operation
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def context():
    return NS(
        owner="owner", research_id="research", task_id="task", task_generation=3
    )


def test_scope_options_pages_authoritative_children_and_search(monkeypatch):
    options = MaterialScopeOptions(
        nodes=[
            {"id": "root", "name": "Root", "parent_id": None},
            {"id": "child", "name": "Specific branch", "parent_id": "root"},
            {"id": "__unknown__", "name": "Unknown", "parent_id": None},
        ],
        areas=["Area A", "__unknown__"],
    )
    shared = Mock(return_value=options)
    monkeypatch.setattr("grammosaic.research.material_scope.research_scope_options", shared)
    reader = WorkspaceTools()
    assets = NS(ready=Mock(return_value=object()))
    reader.service = NS(evidence=NS(foundation=object()), assets=assets)
    roots = reader.workspace_scope_options(context(), ScopeOptionsRead(kind="language", limit=1))[
        "value"
    ]
    assert roots["total"] == 2 and len(roots["items"]) == 1
    children = reader.workspace_scope_options(
        context(), ScopeOptionsRead(kind="language", parent_id="root")
    )["value"]
    assert [n["id"] for n in children["items"]] == ["child"]
    search = reader.workspace_scope_options(
        context(), ScopeOptionsRead(kind="language", query="specific")
    )["value"]
    assert search["items"] == children["items"]
    assert shared.call_args.args == (reader.service,)
    assert shared.call_count == 3
    assets.ready.assert_not_called()
    with pytest.raises(ToolFailure):
        reader.workspace_scope_options(
            context(), ScopeOptionsRead(kind="language", parent_id="invented")
        )


def test_report_tools_keep_original_and_use_shared_generation(monkeypatch):
    report = NS(
        publication="published",
        model_dump=Mock(return_value={
            "publication": "published",
            "html": "original prose",
            "materials": {"narrative": None},
        }),
    )
    generate, read = Mock(return_value=report), Mock(return_value=report)
    monkeypatch.setattr("grammosaic.app.reports.generate_report", generate)
    monkeypatch.setattr("grammosaic.app.reports.read_report_preview", read)
    reader = WorkspaceTools()
    reader.service = NS()
    reader.workspace_report_progress(context(), Operation(operation_id="operation"))
    assert generate.call_args.kwargs == {
        "task_context": {"task_id": "task", "generation": 3},
        "operation_id": "operation",
    }
    assert "delegation_id" not in generate.call_args.kwargs
    saved = reader.workspace_report_read(context(), ReportRead(report_id="saved"))["value"]
    assert saved["body"] == "original prose"
    assert saved["publication"] == "published"
    assert "materials" not in saved
    read.assert_called_once_with(
        reader.service, "owner", "research", "saved", discussion=True, include_drafts=True,
        include_html=True, narrative="draft_only",
    )
    report.model_dump.assert_called_with(mode="json")


def test_report_writing_and_reading_are_available_in_ordinary_tasks(tools):
    allowed = permitted(tools.tools, None)
    assert {
        "workspace.scope_options",
        "workspace.report.progress",
        "workspace.report.generate",
        "workspace.report.read",
        "code.artifact",
    } <= allowed
    assert "workspace.plan.start" not in allowed


def test_explicit_tool_discovery_exposes_readers_and_artifact_without_skill_permissions(tools):
    from uuid import uuid4

    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
    from grammosaic.research.workbench.state import CreateResearch

    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    agent = ResearchAgent(
        tools,
        ctx,
        TaskRequirements(discoverable_tools=sorted(permitted(tools.tools, None)), allowed_tools=[]),
    )
    agent.activate("research")
    agent.activate("analysis")
    assert agent.requirements.allowed_tools == []
    agent.open_tools(
        [
            "workspace.scope_options",
            "workspace.report.progress",
            "workspace.report.read",
            "code.artifact",
        ]
    )
    functions, _, _ = agent.native_surface()
    names = {value["name"] for value in functions}
    assert {
        "workspace__scope_options",
        "workspace__report__progress",
        "workspace__report__read",
    } <= names
    assert "workspace__report__generate" not in names
    assert "code__artifact" in names
