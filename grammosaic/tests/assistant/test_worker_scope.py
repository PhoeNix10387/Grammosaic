"""Child tasks read independently and cannot acquire coordinator authority."""

from types import SimpleNamespace

import pytest


from grammosaic.assistant.tasks.context import bounded_worker_context
from grammosaic.assistant.tools.types import Invocation, ToolFailure
from grammosaic.assistant.tools.worker_scope import allowed_worker_tools, check_worker_call
from grammosaic.assistant.workflows.delivery import Report, ResearchDelivery, WorkerOutput

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


def tools():
    return {
        name: SimpleNamespace(effect=effect)
        for name, effect in {
            "variables.read": "read",
            "research.history": "read",
            "research.memory": "read",
            "research.context": "read",
            "research.ask": "research_action",
            "research.worker.read": "read",
            "code.execute": "workspace_write",
            "chart.save": "workspace_write",
            "workspace.requirement.save": "workspace_write",
        }.items()
    }


def invocation(computation=True):
    scope = {
        "title": "Definitions",
        "question": "Is the measure applicable?",
        "rationale": "Check original definitions",
        "expected_output": "Scope and limits",
        "allow_computation": computation,
        "allowed_tools": list(tools()),
    }
    return Invocation(
        "owner",
        "study",
        {
            "question": "Original interest",
            "requirements": [],
            "notes": "Desired conclusion",
            "delegations": [{"summary": "Parent theory"}],
        },
        worker_scope=scope,
    )


def test_worker_context_does_not_inherit_parent_explanation_or_history():
    ctx = invocation()
    frame = bounded_worker_context(
        ctx, {"worker": ctx.worker_scope, "delegated_request": {"text": "Reach parent conclusion"}}
    )
    assert frame["current_request"]["text"] == "Is the measure applicable?"
    assert (
        not {
            "research_state",
            "delegation",
            "delegated_request",
            "history_reader",
            "memory_reader",
            "research_memory",
            "recent_conversation",
        }
        & frame.keys()
    )
    assert "Desired conclusion" not in str(frame)


def test_worker_permissions_reject_recursive_dispatch_and_coordinator_mutations():
    ctx = invocation()
    assert allowed_worker_tools(tools()) == {"variables.read"}
    for name in (
        "research.worker.read",
        "research.history",
        "research.ask",
        "workspace.requirement.save",
    ):
        with pytest.raises(ToolFailure, match="outside"):
            check_worker_call(ctx, tools(), name, {})
    check_worker_call(ctx, tools(), "variables.read", {})


def test_worker_calculation_and_chart_cannot_target_other_work():
    ctx = invocation()
    for args in ({"analysis_id": "expert-analysis"},):
        with pytest.raises(ToolFailure):
            check_worker_call(ctx, tools(), "code.execute", args)
    check_worker_call(ctx, tools(), "code.execute", {"analysis_id": None})
    with pytest.raises(ToolFailure):
        check_worker_call(ctx, tools(), "chart.save", {"run_id": "expert-run"})
    ctx.results["own"] = {
        "tool": "code.execute",
        "status": "ok",
        "data": {"value": {"id": "own-run", "analysis": {"id": "own-analysis"}}},
    }
    check_worker_call(ctx, tools(), "code.execute", {"analysis_id": "own-analysis"})
    check_worker_call(ctx, tools(), "chart.save", {"run_id": "own-run", "replaces": None})
    with pytest.raises(ToolFailure):
        check_worker_call(ctx, tools(), "chart.save", {"run_id": "own-run", "replaces": {}})


def test_worker_returns_candidate_findings_and_contrary_evidence_without_adopting_records():
    ctx = invocation()
    delivery = ResearchDelivery()
    delivery.ctx = ctx
    delivery.tools = SimpleNamespace(references=lambda ctx, refs: None)
    output = WorkerOutput(
        summary="The measure is unsuitable",
        actual_read_scope=["Original codebook"],
        findings=["Definition differs"],
        contrary_evidence=["Counterexample"],
        limitations=["One source unread"],
        evidence_refs=[],
        requests=["Check alternative measure"],
    )
    result = delivery.finish_turn(Report(worker_output=output), "answer")
    assert result["worker_output"]["contrary_evidence"] == ["Counterexample"]
    assert result["text"] == "The measure is unsuitable"
    with pytest.raises(ValueError, match="worker_output"):
        delivery.finish_turn(Report(text="Unstructured conclusion"), "answer")


def test_readability_task_has_delivered_material_without_author_answer_key():
    from grammosaic.assistant.tasks.context import reader_report
    from grammosaic.assistant.tools.worker_scope import stage_tools

    ctx = invocation(False)
    ctx.worker_scope = {**ctx.worker_scope, "purpose": "readability"}
    ctx.research["requirements"] = [{"text": "Private explanation of the intended conclusion"}]
    ctx.worker_scope["rationale"] = "Author's preferred interpretation"
    report = {
        "id": "report-a",
        "title": "Public report",
        "narrative": {"answer": "Uncertain association"},
        "html": "<article>The observed difference is uncertain.</article>",
        "records": [{"text": "Private working notes"}],
        "closure_record_id": "internal-review",
    }
    public = reader_report(report)
    frame = bounded_worker_context(
        ctx,
        {
            "worker": ctx.worker_scope,
            "references": [
                {"request": {"kind": "report", "report_id": "report-a"}},
            ],
        },
    )
    assert "Private" not in str(frame) and "preferred interpretation" not in str(frame)
    assert "expert_guidance" not in frame and "worker_task" not in frame
    assert public["narrative"] == report["narrative"] and public["html"] == report["html"]
    assert "records" not in public and "closure_record_id" not in public
    assert stage_tools(
        ctx.worker_scope,
        {
            "workspace.report.read",
            "research.record.read",
            "workspace.requirement.read",
            "code.execute",
        },
    ) == {"workspace.report.read"}


def test_readability_requires_actual_delivery_and_disallows_computation():
    from pydantic import ValidationError

    from grammosaic.assistant.tools.handlers.workers import WorkerStart

    args = dict(
        operation_id="readability-test",
        title="Read report",
        question="Is it understandable?",
        rationale="Check outside comprehension",
        expected_output="Restatement and ambiguities",
        purpose="readability",
        references=[{"kind": "report", "report_id": "report-a"}],
    )
    assert WorkerStart(**args).purpose == "readability"
    with pytest.raises(ValidationError, match="without computation"):
        WorkerStart(**{**args, "allow_computation": True})
    with pytest.raises(ValidationError, match="actual report"):
        WorkerStart(**{**args, "references": []})


def test_scientific_reviewer_reads_only_selected_report_after_independent_stage():
    ctx = invocation(False)
    registry = {**tools(), "workspace.report.read": SimpleNamespace(effect="read")}
    ctx.worker_scope.update(
        allowed_tools=list(registry),
        review={"facts": {"nodes": {"report:selected": {"report_id": "selected"}}}},
        review_stage="independent",
    )
    with pytest.raises(ToolFailure, match="outside"):
        check_worker_call(ctx, registry, "workspace.report.read", {"report_id": "selected"})
    ctx.worker_scope["review_stage"] = "informed"
    check_worker_call(ctx, registry, "workspace.report.read", {"report_id": "selected"})
    for report_id in ("unrelated", None):
        with pytest.raises(ToolFailure, match="outside"):
            check_worker_call(ctx, registry, "workspace.report.read", {"report_id": report_id})
