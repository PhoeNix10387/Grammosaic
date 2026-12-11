"""Scoped native research tools use the host lifecycle without model calls or fitting."""

# ruff: noqa: F401,F811

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from grammosaic.app.report_narrative import ReportDraft
from grammosaic.assistant.tasks.autoresearch import frame, permitted
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.tools.handlers.workspace import PlanStart, ReportGenerate, WorkspaceTools
from grammosaic.assistant.tools.types import Invocation
from grammosaic.research.claims import Claim
from tests.fixtures.assistant.actions import action_lab, clients, owned, saved  # noqa: F401
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_autoresearch_native_tools_distinguish_execution_from_report_writing(tools):
    ordinary = permitted(tools.tools, None)
    assert "workspace.plan.start" not in ordinary
    assert "workspace.report.generate" in ordinary
    assert "workspace.bag.add" in ordinary
    auto = permitted(tools.tools, {"deliverable": "research"})
    assert {"workspace.plan.start", "workspace.report.generate", "workspace.plan.save"} <= auto
    assert {"workspace.bag.add", "materials.transform"} <= auto
    assert not any(name.startswith("workspace.trial.") for name in auto)
    assert "workspace.reduction.select" not in auto
    assert "analysis.start" not in auto
    assert {"analysis.result", "analysis.model_comparison", "analysis.family_comparison"} <= auto
    assert set(PlanStart.model_json_schema()["properties"]) == {
        "plan_id",
        "operation_id",
        "expected_version",
        "operation_basis",
    }
    report_schema = ReportGenerate.model_json_schema()
    assert set(report_schema["properties"]) == {
        "report",
        "complete",
        "closure_record_id",
        "report_id",
        "text_edits",
        "citation_edits",
    }
    assert set(report_schema["$defs"]["ReportTextEdit"]["required"]) == {"before", "after"}


def test_start_uses_persistent_authorization_and_exact_task_context(monkeypatch):
    delegation = dict(id="delegation", deliverable="research")
    monkeypatch.setattr(
        "grammosaic.assistant.tasks.autoresearch.current", lambda *a, **kw: delegation
    )
    host = WorkspaceTools()
    host.service = SimpleNamespace(
        start_plan=Mock(return_value={"pending": True}),
        assistant_state=Mock(return_value={"id": "research", "evidence": None}),
    )
    ctx = SimpleNamespace(owner="owner", research_id="research", task_id="task", task_generation=3)
    args = PlanStart(plan_id="p", operation_id="operation", expected_version=2)
    assert host.workspace_start_plan(ctx, args) == {"value": {"pending": True}}
    call = host.service.start_plan.call_args
    assert call.args[:3] == ("owner", "research", "p")
    assert call.args[3].expected_version == 2
    assert call.kwargs == {"task_context": {"task_id": "task", "generation": 3}}


def test_report_receipt_excludes_html_and_preserves_delegation(monkeypatch):
    monkeypatch.setattr("grammosaic.assistant.tasks.autoresearch.current", lambda *a: {"id": "d"})
    report = SimpleNamespace(
        materials=SimpleNamespace(evidence=[]),
        model_dump=lambda **kw: (
            {"id": "report"}
            if kw.get("exclude") == {"html", "materials"}
            else pytest.fail("Full report exposed")
        )
    )
    generate = Mock(return_value=report)
    monkeypatch.setattr("grammosaic.app.reports.generate_report", generate)

    class Host(WorkspaceTools, EvidenceTools):
        pass

    host = Host()
    host.service = SimpleNamespace(relationships=object())
    ctx = Invocation("owner", "research", {}, task_id="task", task_generation=4)
    claim = Claim(
        text="Partial answer",
        basis="inference",
        evidence_refs=["read#/data/value"],
        qualification="Partial delivery",
    )
    narrative = ReportDraft(title="Research answer", answer=claim)
    ctx.results = {"read": {"status": "ok", "tool": "workspace.read", "data": {"value": "partial"}}}
    receipt = host.workspace_generate_report(ctx, ReportGenerate(complete=False, report=narrative))
    assert receipt == {
        "value": {
            "id": "report",
            "report_id": "report",
            "complete": False,
            "fulfilled_result_ids": [],
        }
    }
    kwargs = generate.call_args.kwargs
    assert kwargs["delegation_id"] == "d"
    assert kwargs["complete"] is False
    assert kwargs["task_context"] == {"task_id": "task", "generation": 4}
    assert kwargs["narrative"] == narrative
    assert kwargs["evidence"][0].reference == "read#/data/value"
    assert kwargs["evidence"][0].value == "partial"
    assert kwargs["cited_bindings"] == []
    assert kwargs["cited_record_ids"] == set()


def test_native_context_retains_goal_scope_and_feedback():
    import json

    from grammosaic.assistant.tasks.session import SessionPrompt

    delegation = dict(
        id="d",
        request="original scientific goal",
        origin="user_message",
        message_event_id=42,
        source_task_id="original-task",
        deliverable="research",
        plan={"id": "p"},
        initial_materials=[{"id": "m"}],
        targets=[{"kind": "plan", "id": "p"}],
        feedback="actual failed preparation",
        status="waiting",
        waiting="preparation",
        preparation_job_id="original-preparation",
        result={"input_id": "original-input"},
        comparison_plan={"id": "comparison"},
        comparison_results=[{"input_id": "comparison-input"}],
    )
    original = deepcopy(delegation)
    source = {
        "delegation": delegation,
        "research_state": {"delegations": [delegation]},
        "autoresearch": frame(delegation),
        "delegated_request": {"text": "Original instruction snapshot", "event_id": 7},
    }
    prompt = SessionPrompt(source, [], SimpleNamespace(catalogue=lambda: []))
    value = json.loads(prompt.messages("", [], [])[1]["content"])
    assert value["delegation"] == original
    assert value["research_state"]["delegations"] == []
    assert value["autoresearch"] == {"delegation_id": "d", "existing_analyses": []}
    assert value["delegated_request"] == source["delegated_request"]
    assert delegation == original


def test_auto_native_surface_uses_persistent_start_and_keeps_clarification():
    from grammosaic.assistant.workflows.runner import TaskRequirements
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.tools.research_delegation = True
    agent.tools.allowed_proposal_kinds = None
    allowed = sorted(permitted(agent.tools.tools, {"deliverable": "research"}))
    agent.requirements = TaskRequirements(allowed_tools=allowed, discoverable_tools=allowed)
    agent.open_tools(allowed)
    functions, _, dispatch = agent.native_surface()
    assert {
        "workspace__plan__start",
        "workspace__report__generate",
        "research__ask",
    } <= dispatch.keys()
    assert "start" not in dispatch
    assert dispatch["search_variables"]["kind"] == "search"
    assert "workspace__bag__add" in dispatch
    save = next(f for f in functions if f["name"] == "workspace__plan__save")
    properties = save["parameters"]["properties"]
    assert (
        "preserves the original method and result ownership" in properties["plan_id"]["description"]
    )
    assert "Exact analysis ID" in properties["analysis_id"]["description"]
    assert "plan_id=null" in properties["expected_version"]["description"]


def test_ordinary_research_keeps_discovery_materials_and_persistent_actions(tools):
    allowed = permitted(tools.tools, {"deliverable": "research", "plan": None})
    assert {
        "workspace.plan.start",
        "workspace.report.generate",
        "workspace.bag.add",
        "workspace.plan.save",
        "workspace.plan.prepare",
        "exploration.read",
    } <= allowed
    assert "analysis.start" not in allowed
    value = frame(
        {
            "id": "d",
            "deliverable": "research",
            "request": "Study this interest",
            "plan": None,
            "targets": [],
        }
    )
    assert value == {"delegation_id": "d", "existing_analyses": []}


def test_ordinary_native_surface_retains_discovery_and_authorized_actions():
    from grammosaic.assistant.workflows.runner import TaskRequirements
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.tools.research_delegation = True
    agent.tools.allowed_proposal_kinds = None
    agent.tools.allowed_proposal_kinds = None
    allowed = sorted(permitted(agent.tools.tools, {"deliverable": "research"}))
    agent.requirements = TaskRequirements(allowed_tools=allowed, discoverable_tools=allowed)
    _, _, dispatch = agent.native_surface()
    assert {
        "search_variables",
        "workspace__bag__add",
        "workspace__plan__start",
        "workspace__report__generate",
    } <= dispatch.keys()


def test_delegation_keeps_actual_scoped_request_available(action_lab, monkeypatch):
    from grammosaic.assistant.tasks.actions import read_user_request
    from grammosaic.assistant.tasks.autoresearch import current
    from tests.fixtures.assistant.actions import start
    from tests.fixtures.assistant.actions import tools as task_tools

    text = "Do not fit the old model. Calculate the requested PCA instead."
    row = start(action_lab, text)
    assert action_lab.runtime.store.write(
        row["id"], row["generation"], "started", {}, status="running"
    )
    host, ctx = task_tools(action_lab, row)
    monkeypatch.setattr(
        "grammosaic.research.autoresearch.active_for_task",
        lambda record, task: {"deliverable": "research", "request": "Research this relation"},
    )
    try:
        assert current(host, ctx)["deliverable"] == "research"
        assert read_user_request(host, ctx).text == text
    finally:
        host.close()
