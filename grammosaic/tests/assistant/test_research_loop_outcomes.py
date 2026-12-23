"""The native research loop repairs concrete calls and ends with explicit intent."""
# ruff: noqa: F401,F811

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.research.contracts import CreateResearch
from grammosaic.app.storage import MemoryRow
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.workflows.runner import Decision, Report, ResearchAgent, TaskRequirements
from grammosaic.research.memory_contracts import MemoryEntry
from tests.fixtures.assistant.advice import driver
from tests.fixtures.assistant.native import native_parameters, response
from tests.fixtures.assistant.tools import tools


def call(name, **arguments):
    return response({"step": {"kind": "tool", "name": name, "arguments": arguments}})


def finish(disposition, text):
    return response(
        {"step": {"kind": "finish", "disposition": disposition, "text": text, "report": None}}
    )


def test_sparse_trial_receipts_never_become_current_materials():
    agent = driver()
    current = {
        "id": "material",
        "measurement": {"id": "grambank:Y", "sha256": "current"},
        "name": "Current",
        "scope": {"kind": "language"},
    }
    agent.ctx.research.update(
        materials=[current],
    )
    agent.ctx.results["sparse"] = {
        "tool": "workspace.trial.save",
        "status": "ok",
        "data": {"value": {"trial_id": "trial", "version": 2}},
    }
    agent.ctx.results["old"] = {
        "tool": "workspace.trial.read",
        "status": "ok",
        "data": {
            "value": {
                "variables": [
                    {**current, "measurement": {"id": "grambank:Y", "sha256": "retired"}}
                ],
                "definition": {"y_codes": {"retired-source": 0}},
            }
        },
    }
    assert agent.measurement_references()["grambank:Y"]["sha256"] == "current"


def test_ongoing_stage_text_and_explicit_continue_keep_same_loop_working(tools):
    research = tools.service.command("alice", "create", CreateResearch(operation_id=uuid4().hex))
    store = TaskStore(tools.service, tools.config)
    request = "Pursue the synthetic question independently until you can deliver a final report."
    source = store.command(
        "alice",
        research["id"],
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=research["version"],
            question=request,
        ),
    )
    store.write(source["id"], source["generation"], "started", {}, status="running")
    ctx = tools.begin("alice", research["id"])
    ctx.task_id, ctx.task_generation = source["id"], source["generation"]
    started = tools.call(
        ctx,
        "workspace.delegation.start",
        {
            "operation_id": uuid4().hex,
            "authorization_excerpt": request,
            "requested_outputs": ["report"],
        },
    )
    assert started.status == "ok", started
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["research.history"]))
    with pytest.raises(ValueError, match="saved final report"):
        agent.finish_turn(Report(text="The research is complete."), "deliver")
    progress = []
    agent.emit = lambda kind, data: progress.append((kind, data))
    result = asyncio.run(
        agent.run(
            None,
            {},
            saved=[
                response({"step": {"kind": "answer", "text": "The first stage is recorded."}}),
                finish("continue", "I will inspect the already saved work."),
                call("research.history"),
                finish("answer", "This local question is answered."),
            ],
        )
    )
    assert result["disposition"] == "answer"
    assert len([item for item in progress if item[0] == "progress"]) == 2
    assert any(
        item["feedback"]["status"] == "invalid_parameters"
        for kind, item in progress
        if kind == "decision" and "feedback" in item
    )
    assert any(item.get("tool") == "research.history" for item in ctx.results.values())
    assert agent.current_delegation()["task_id"] == source["id"]


@pytest.mark.parametrize("changed", ["arguments", "evidence"])
def test_same_error_is_repairable_after_changed_arguments_or_actual_new_information(changed):
    agent = driver()
    agent.ctx.results.clear()
    original_apply = agent.apply
    invoked = []

    def apply(decision):
        step = decision.step
        if step.kind == "tool":
            invoked.append(step.arguments)
            if step.arguments.get("note") == "new-information":
                agent.ctx.results["new-source"] = {
                    "result_ref": "new-source",
                    "status": "ok",
                    "tool": "research.context",
                    "input": {},
                    "data": {"value": {"observed": "new"}},
                }
                return {"status": "ok"}
            return {
                "status": "error",
                "error": {"code": "source_unavailable", "message": "Same concrete source failure"},
            }
        return original_apply(decision)

    agent.apply = apply
    attempts = [call("research.context", note="first")]
    if changed == "evidence":
        attempts += [
            call("research.context", note="new-information"),
            call("research.context", note="first"),
        ]
    else:
        attempts += [call("research.context", note="corrected")]
    result = asyncio.run(
        agent.run(
            None,
            {},
            saved=[
                *attempts,
                response({"step": {"kind": "answer", "text": "The source remains unavailable."}}),
            ],
        )
    )
    assert result["text"] == "The source remains unavailable."
    assert len(invoked) == (3 if changed == "evidence" else 2)


@pytest.mark.parametrize("failure", ["returned", "raised"])
def test_unchanged_failed_invocation_stops_without_inventing_a_step_budget(failure):
    agent = driver()
    agent.ctx.results.clear()

    def apply(_decision):
        if failure == "raised":
            raise ValueError("Invalid target semantics")
        return {
            "status": "error",
            "error": {"code": "source_unavailable", "message": "Unavailable"},
        }

    agent.apply = apply
    with pytest.raises(RuntimeError, match="no_progress"):
        asyncio.run(agent.run(None, {}, saved=[call("research.context"), call("research.context")]))


def test_actual_pending_question_and_selected_disposition_control_waiting():
    agent = driver()
    pending = []
    agent.tools.service.actions = SimpleNamespace(
        pending_questions=lambda *args, **kwargs: [
            SimpleNamespace(model_dump=lambda item=item, **kwargs: item) for item in pending
        ]
    )
    # A historic successful question receipt does not establish current pending state.
    agent.ctx.results["old-ask"] = {
        "status": "ok",
        "tool": "research.ask",
        "data": {"value": {"question": "Old answered question"}},
    }
    assert agent.with_questions({"disposition": "answer"}) == {"disposition": "answer"}
    pending.append({"blocking": False, "question": "Optional correction"})
    assert agent.with_questions({"disposition": "answer"}) == {"disposition": "answer"}
    pending.append({"blocking": True, "question": "Actual blocking question"})
    assert agent.with_questions({"disposition": "wait_background"}) == {
        "disposition": "wait_background"
    }
    result = agent.with_questions({"disposition": "wait_researcher"})
    assert (
        result["status"] == "needs_clarification"
        and result["question"] == "Actual blocking question"
    )
    with pytest.raises(ValueError, match="blocking expert question"):
        agent.finish_turn(Report(text="Done"), "deliver")
    pending.clear()
    with pytest.raises(ValueError, match="No actual pending"):
        agent.finish_turn(Report(text="Waiting"), "wait_researcher")


def test_optional_unperformed_diagnostic_is_not_a_new_calculation_but_pending_work_is_partial(
    tools,
):
    from grammosaic.app.storage import CodeRunRow
    from grammosaic.research.code import CodeRun
    from grammosaic.research.workspace import now

    research = tools.service.command("alice", "create", CreateResearch(operation_id=uuid4().hex))
    store = TaskStore(tools.service, tools.config)
    source = store.command(
        "alice",
        research["id"],
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=research["version"],
            question="Explain only the existing synthetic work and its actual limits.",
        ),
    )
    store.write(source["id"], source["generation"], "started", {}, status="running")
    ctx = tools.begin("alice", research["id"])
    ctx.task_id, ctx.task_generation = source["id"], source["generation"]
    ctx.results["optional-diagnostic"] = {
        "result_ref": "optional-diagnostic",
        "tool": "code.artifact",
        "status": "ok",
        "data": {
            "value": {
                "run_id": "original",
                "name": "diagnostics.csv",
                "rows": [{"check": "PPC", "status": "not_performed"}],
            }
        },
    }
    agent = ResearchAgent(tools, ctx)
    explanation = Report(
        text="The optional posterior predictive check was not performed; no check is claimed."
    )
    delivered = agent.finish_turn(explanation, "deliver")
    assert delivered["delivery"]["status"] == "complete"
    assert not delivered["delivery"]["items"]
    assert "not performed" in delivered["text"]
    queued = CodeRun(
        id=uuid4().hex,
        research_id=research["id"],
        operation_id=uuid4().hex,
        title="Already authorized synthetic queued work",
        language="python",
        code="pass",
        background=True,
        status="queued",
        created_at=now(),
    )
    with tools.service.database.session() as session:
        session.add(
            CodeRunRow(
                id=queued.id,
                research_id=research["id"],
                operation_id=queued.operation_id,
                payload={
                    **queued.model_dump(mode="json"),
                    "task_context": {"task_id": ctx.task_id, "generation": ctx.task_generation},
                },
            )
        )
        session.commit()
    partial = agent.finish_turn(explanation, "deliver")
    assert partial["delivery"]["status"] == "partial"
    assert any(item["id"] == "pending:" + queued.id for item in partial["delivery"]["items"])
    assert agent.finish_turn(explanation, "wait_background")["disposition"] == "wait_background"


@pytest.mark.parametrize("step", [
    {"kind": "answer", "text": "The available evidence is inconclusive."},
    {"kind": "finish", "disposition": "deliver", "text": "The available evidence is inconclusive."},
])
def test_review_followup_needs_treatment_of_its_own_review(step):
    agent = driver()
    agent.review_delivery_id = "assigned"
    decision = Decision.model_validate({"step": step})
    receipt = {"tool": "research.review.resolve", "status": "ok", "input": {"worker_id": "other"}}
    agent.ctx.results["receipt"] = receipt
    with pytest.raises(ValueError, match="Resolve this review"):
        agent.apply(decision)
    receipt["input"]["worker_id"] = "assigned"
    assert agent.apply(decision)["disposition"] == step.get("disposition", "answer")


@pytest.mark.parametrize("text", ["请拟合模型", "请在共同样本上重算比例，仍然只做描述性计算。"])
def test_natural_language_request_cannot_invent_a_start_command(text):
    agent = driver()
    initial = agent.ctx.results.copy()
    agent.ctx.research["question"] = text
    assert "start" not in agent.requirements.allowed_tools
    assert not any(name.startswith(("analysis.", "workspace.plan.")) for name in agent.tools.tools)
    result = asyncio.run(agent.run(None, {}, saved=[finish("answer", "请说明希望比较的对象。")]))
    assert result["disposition"] == "answer"
    assert agent.ctx.results == initial
