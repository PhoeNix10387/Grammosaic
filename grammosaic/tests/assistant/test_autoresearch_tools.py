"""Scoped native research tools use the host lifecycle without model calls or fitting."""

# ruff: noqa: F401,F811

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from grammosaic.assistant.tasks.autoresearch import frame, permitted
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.tools.handlers.workspace import ReportGenerate, WorkspaceTools
from grammosaic.assistant.tools.types import Invocation
from grammosaic.research.claims import Claim
from grammosaic.research.report_content import ReportDraft
from tests.fixtures.assistant.actions import action_lab, clients  # noqa: F401
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_autoresearch_native_tools_distinguish_execution_from_report_writing(tools):
    ordinary = permitted(tools.tools, None)
    delegated = permitted(tools.tools, {"id": "scope"})
    assert delegated - ordinary == {"workspace.delegation.materials"}
    assert {
        "code.execute",
        "code.artifact",
        "workspace.report.generate",
        "workspace.bag.add",
        "materials.transform",
    } <= ordinary
    assert all(not name.startswith(("workspace.plan.", "analysis.")) for name in delegated)
    report_schema = ReportGenerate.model_json_schema()
    assert set(report_schema["properties"]) == {
        "report",
        "complete",
        "closure_record_id",
        "report_id",
        "revision_of",
        "suggestion",
        "text_edits",
        "citation_edits",
    }
    assert set(report_schema["$defs"]["ReportTextEdit"]["required"]) == {"before", "after"}


def test_report_receipt_excludes_html_and_preserves_delegation(monkeypatch):
    monkeypatch.setattr("grammosaic.assistant.tasks.autoresearch.current", lambda *a: {"id": "d"})
    report = SimpleNamespace(
        edition=None,
        materials=SimpleNamespace(evidence=[], closure_record_id=None),
        model_dump=lambda **kw: (
            {"id": "report"}
            if kw.get("exclude") == {"html", "materials"}
            else pytest.fail("Full report exposed")
        ),
    )
    generate = Mock(return_value=report)
    monkeypatch.setattr("grammosaic.app.reports.generate_report", generate)

    class Host(WorkspaceTools, EvidenceTools):
        pass

    host = Host()
    host.service = SimpleNamespace()
    ctx = Invocation("owner", "research", {}, task_id="task", task_generation=4)
    claim = Claim(
        text="Partial answer",
        basis="inference",
        evidence_refs=["read#/data/value"],
        qualification="Partial delivery",
    )
    narrative = ReportDraft(
        title="Research answer", blocks=[{"kind": "paragraph", "claims": [claim]}]
    )
    ctx.results = {"read": {"status": "ok", "tool": "workspace.read", "data": {"value": "partial"}}}
    receipt = host.workspace_generate_report(ctx, ReportGenerate(complete=False, report=narrative))
    assert receipt == {
        "value": {
            "id": "report",
            "report_id": "report",
            "complete": False,
        }
    }
    kwargs = generate.call_args.kwargs
    assert kwargs["delegation_id"] == "d"
    assert kwargs["complete"] is False
    assert kwargs["task_context"] == {"task_id": "task", "generation": 4}
    assert kwargs["narrative"] == narrative
    assert kwargs["evidence"][0].reference == "read#/data/value"
    assert kwargs["evidence"][0].value == "partial"
    assert kwargs["cited_record_ids"] == set()

    report.materials.closure_record_id = "review"
    report.materials.records = [
        SimpleNamespace(id="finding"),
        SimpleNamespace(id="review", closure_review=SimpleNamespace(outcome="evidence_limited")),
    ]
    reviewed = host.workspace_generate_report(
        ctx, ReportGenerate(complete=False, report=narrative, closure_record_id="review"),
    )
    assert reviewed["value"] == {
        **receipt["value"], "closure_record_id": "review", "closure_outcome": "evidence_limited",
    }


def test_delegation_keeps_one_execution_channel_and_a_reader_for_every_run():
    assert frame({"id": "scope"}) == {
        "delegation_id": "scope",
        "runs": {"tool": "code.list", "arguments": {}},
    }


def test_ordinary_native_surface_retains_discovery_and_authorized_actions():
    from grammosaic.assistant.workflows.runner import TaskRequirements
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.tools.research_delegation = True
    allowed = sorted(permitted(agent.tools.tools, {"id": "scope"}))
    agent.requirements = TaskRequirements(allowed_tools=allowed, discoverable_tools=allowed)
    _, _, dispatch = agent.native_surface()
    assert {
        "search_variables",
        "workspace__bag__add",
        "code__execute",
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
        lambda record, task: {"id": "scope", "request": "Research this relation"},
    )
    try:
        assert current(host, ctx)["id"] == "scope"
        assert read_user_request(host, ctx).text == text
    finally:
        host.close()
