"""Missing workbench tool entries share readers and authorization boundaries."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from grammosaic.assistant.tasks.autoresearch import permitted
from grammosaic.assistant.tools.handlers.analysis import AnalysisTools, PredictiveRetry, StartESS
from grammosaic.assistant.tools.handlers.workspace import (
    ReportProgress,
    ReportRead,
    ScopeOptionsRead,
    WorkspaceTools,
)
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.research.material_scope import MaterialScopeOptions
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def context():
    return NS(
        owner="owner", research_id="research", task_id="task", task_generation=3, worker_scope=None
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
    reader.service = NS(preparations=NS(assets=assets))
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
        model_dump=Mock(return_value={"html": "original prose", "materials": {"narrative": None}})
    )
    generate, read = Mock(return_value=report), Mock(return_value=report)
    monkeypatch.setattr("grammosaic.app.reports.generate_report", generate)
    monkeypatch.setattr("grammosaic.app.reports.read_report_preview", read)
    reader = WorkspaceTools()
    reader.service = NS(relationships=object())
    reader.workspace_report_progress(
        context(), ReportProgress(operation_id="operation", plan_id="plan")
    )
    assert generate.call_args.kwargs == {
        "task_context": {"task_id": "task", "generation": 3},
        "operation_id": "operation",
    }
    assert "delegation_id" not in generate.call_args.kwargs
    assert (
        reader.workspace_report_read(context(), ReportRead(report_id="saved"))["value"]["body"]
        == "original prose"
    )
    read.assert_called_once_with(
        reader.service, "owner", "research", "saved", discussion=True, include_drafts=True
    )
    report.model_dump.assert_called_with(mode="json")


def test_predictive_retry_passes_original_and_user_excerpt_to_owned_service():
    reader = AnalysisTools()
    retry = Mock(return_value={"id": "original-run", "generation": 4})
    reader.service = NS(relationships=NS(retry_predictive=retry))
    reader.check = Mock()
    args = PredictiveRetry(
        operation_id="retry-operation",
        expected_generation=4,
        job_id="original-run",
        kind="prior",
        excerpt="retry prior check",
    )
    reader.analysis_predictive_retry(context(), args)
    assert retry.call_args.args[:4] == ("owner", "research", "original-run", "prior")
    assert retry.call_args.kwargs == {
        "task_context": {"task_id": "task", "generation": 3},
        "authorization_excerpt": "retry prior check",
    }


def test_ess_calculation_passes_actual_generation_and_request_to_owned_service():
    reader = AnalysisTools()
    calculate = Mock(return_value={"id": "original-run", "generation": 4})
    reader.service = NS(relationships=NS(start_ess=calculate))
    reader.check = Mock()
    reader.analysis_ess_calculate(
        context(),
        StartESS(
            operation_id="ess-operation",
            expected_generation=4,
            job_id="original-run",
            excerpt="compute local ESS",
        ),
    )
    assert calculate.call_args.args[:3] == ("owner", "research", "original-run")
    assert calculate.call_args.args[3].expected_generation == 4
    assert calculate.call_args.kwargs == {
        "task_context": {"task_id": "task", "generation": 3},
        "authorization_excerpt": "compute local ESS",
    }


def test_report_writing_and_reading_are_available_in_ordinary_tasks(tools):
    allowed = permitted(tools.tools, None)
    assert {
        "workspace.scope_options",
        "workspace.report.progress",
        "workspace.report.generate",
        "workspace.report.read",
        "analysis.predictive.retry",
    } <= allowed
    assert "workspace.plan.start" not in allowed


def test_explicit_tool_discovery_exposes_readers_and_bound_retry_without_skill_permissions(tools):
    from uuid import uuid4

    from grammosaic.app.research.contracts import CreateResearch
    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements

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
            "analysis.predictive.retry",
            "analysis.ess.calculate",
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
    assert "analysis__predictive__retry" in names
    ctx.results["job"] = {
        "status": "ok",
        "tool": "analysis.job",
        "data": {
            "value": {
                "id": "original-run",
                "generation": 4,
                "status": "succeeded",
                "kind": "run",
                "result_handle": "original-fit",
                "predictive": {"prior": "failed", "posterior": "available"},
            }
        },
    }
    functions, _, _ = agent.native_surface()
    retry = next(value for value in functions if value["name"] == "analysis__predictive__retry")
    assert "enum" not in retry["parameters"]["properties"]["job_id"]
    assert retry["parameters"]["properties"]["kind"]["enum"] == ["prior", "posterior"]
    assert "expected_generation" not in retry["parameters"]["properties"]
    ess = next(value for value in functions if value["name"] == "analysis__ess__calculate")
    assert "expected_generation" not in ess["parameters"]["properties"]
    assert "operation_id" not in ess["parameters"]["properties"]
    bound_ess = agent.trusted_arguments("analysis.ess.calculate", {"job_id": "original-run"})
    assert bound_ess["expected_generation"] == 4
    assert "operation_id" in bound_ess
    arguments = agent.trusted_arguments(
        "analysis.predictive.retry",
        {"job_id": "original-run", "kind": "prior", "excerpt": "retry prior check"},
    )
    assert arguments["expected_generation"] == 4
    assert "operation_id" in arguments
    with pytest.raises(ValueError, match="failed or stopped"):
        agent.trusted_arguments(
            "analysis.predictive.retry",
            {"job_id": "original-run", "kind": "posterior", "excerpt": "retry prior check"},
        )
