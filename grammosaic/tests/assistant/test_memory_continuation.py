"""Real runtime/native loop refreshes shared judgments between synthetic responses."""

import json
from uuid import uuid4

from grammosaic.app.research.action_contracts import ActionContext, PublishQuestion
from grammosaic.app.research.actions import ResearchActionService
from grammosaic.app.storage import CodeRunRow, RelationshipJobRow, RelationshipPlanRow
from grammosaic.assistant.tasks.followup import continuation_memory_frame
from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.store import StartTask, TaskCommand
from grammosaic.research.choices import SaveRequirement
from grammosaic.research.records import SaveResearchRecord, save
from tests.fixtures.assistant.native import current_frame, response, tool_receipts
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_continuation_memory_groups_only_same_object_addresses():
    run_targets = [
        {"kind": "code", "id": "run", "artifact_name": None},
        {"kind": "code", "id": "run", "artifact_name": "strata.csv"},
        {"kind": "code", "id": "other-run", "artifact_name": "strata.csv"},
        {"kind": "code", "id": "run", "artifact_name": "observations.csv"},
    ]
    entry = {
        "id": "corrected",
        "summary": "Use the frozen population and original comparison.",
        "origin": {"actor": "user"},
        "supersedes": "original",
        "targets": run_targets,
        "evidence_objects": run_targets[:2],
        "evidence_scope": {"population": "frozen"},
        "key_comparisons": [{"caption": "Family × area"}],
        "judgment_review": {"reviewed_record_id": "original"},
        "read_by_id": True,
    }
    frame = {
        "current_request": {"source": "actual_user_message"},
        "research_memory": {"entries": [entry], "study_record_count": 2},
        "recent_conversation": [{"source": "user_request", "text": "Use the same languages."}],
        "saved_evidence": [{"result_ref": "result", "tool": "code.read"}],
    }

    projected = continuation_memory_frame(frame)
    grouped = {"kind": "code", "id": "run", "artifact_names": [None, "strata.csv"]}
    assert projected["research_memory"]["entries"] == [
        {**entry, "targets": [grouped, *run_targets[2:]], "evidence_objects": [grouped]}
    ]
    assert frame["research_memory"]["entries"][0]["targets"] == run_targets
    assert projected["recent_conversation"] == frame["recent_conversation"]
    assert projected["saved_evidence"] == frame["saved_evidence"]
    delegated = {**frame, "delegated_request": {"text": "A delegated task"}}
    assert continuation_memory_frame(delegated) == delegated


def start(runtime, ctx, text, parent=None):
    research = runtime.store.service.get(ctx.owner, ctx.research_id)
    return runtime.store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=research["version"],
            question=text,
            parent_id=parent,
        ),
    )


def test_runtime_refreshes_expert_correction_guidance_and_completed_work_between_calls(
    tools, monkeypatch
):
    from grammosaic.assistant.tasks import reviewers

    # This script drives the main task only. Review Workers have their own tests.
    monkeypatch.setattr(reviewers, "refresh", lambda *args, **kwargs: [])
    ctx = begin(tools)
    frames = []
    changed = {}

    class Script:
        client = None

        async def respond(self, **kwargs):
            frame = current_frame(kwargs["input"])
            frames.append(frame)
            if len(frames) == 1:
                entries = frame["research_memory"]["entries"]
                assert any(e["summary"] == "Original qualified interpretation" for e in entries)
                assert any(e["summary"] == "Use observed behavior, not norms" for e in entries)
                by_id = {e["id"]: e for e in entries}
                assert by_id[concern_record.id]["concern"]["status"] == "addressed"
                assert by_id[closure_record.id]["closure_review"]["outcome"] == "evidence_limited"
                assert set(frame["current_work"]) == {"pending_questions", "background_status"}
                code, check = frame["current_work"]["background_status"]
                assert code["status"] == "queued"
                assert code["read"] == {"tool": "code.read", "arguments": {"run_id": run_id}}
                assert check["predictive"]["posterior"]["status"] == "running"
                assert check["predictive"]["prior"]["error"] == "Prior simulations exceeded memory"
                changed["record"] = save(
                    tools.service,
                    ctx.owner,
                    ctx.research_id,
                    SaveResearchRecord(
                        operation_id=str(uuid4()),
                        record_type="reason",
                        title="Expert correction",
                        summary="Corrected scope: observed behavior only",
                        content="Expert correction of scope; no new numerical evidence.",
                        basis="researcher_decision",
                        action="correct",
                        supersedes=original.id,
                    ),
                )
                tools.service.save_requirement(
                    ctx.owner,
                    ctx.research_id,
                    SaveRequirement(
                        operation_id=str(uuid4()),
                        requirement_id=guidance["id"],
                        expected_version=guidance["version"],
                        text="Exclude normative statements",
                    ),
                )
                with tools.service.database.session() as session:
                    run = session.get(CodeRunRow, run_id)
                    run.payload = {**run.payload, "status": "succeeded"}
                    check = session.get(RelationshipJobRow, "original-run")
                    check.status = "succeeded"
                    check.payload = {
                        **check.payload,
                        "postprocessing_stage": None,
                        "predictive": {"prior": "available", "posterior": "available"},
                    }
                    session.commit()
                return response(
                    {"step": {"kind": "tool", "name": "research.actions", "arguments": {}}}
                ), {}
            assert len(frames) == 2
            entries = frame["research_memory"]["entries"]
            by_summary = {e["summary"]: e for e in entries if "summary" in e}
            corrected = by_summary["Corrected scope: observed behavior only"]
            old = next(e for e in entries if e["id"] == original.id)
            assert "summary" not in old and "qualification" not in old
            guidance_now = by_summary["Exclude normative statements"]
            assert old["status"] == "superseded" and old["superseded_by"] == corrected["id"]
            assert corrected["origin"]["actor"] == "user"
            assert guidance_now["status"] == "active"
            by_id = {e["id"]: e for e in entries}
            for assessed in (concern_record, closure_record):
                assert by_id[assessed.id]["status"] == "needs_review"
            # Correction changes the assessment's applicability, not the saved
            # scientific outcome. The next call must reassess it explicitly.
            assert by_id[concern_record.id]["concern"]["status"] == "addressed"
            assert by_id[closure_record.id]["closure_review"]["outcome"] == "evidence_limited"
            prior_reply = next(
                e
                for e in frame["recent_conversation"]
                if e.get("text") == "Original explanation with an old gap"
            )
            assert any(
                link["id"] == old["id"] and link["superseded_by"] == corrected["id"]
                for link in prior_reply["research_record_links"]
            )
            assert frame["current_work"]["pending_questions"] == []
            code, check = frame["current_work"]["background_status"]
            assert code["status"] == "succeeded"
            assert check["predictive"]["posterior"] == {
                "status": "available",
                "read": {
                    "tool": "analysis.predictive",
                    "arguments": {
                        "input_job_id": "original-input-job",
                        "kind": "posterior",
                        "result_id": "original-result",
                    },
                },
            }
            assert check["input_id"] == "original-input-id"
            assert check["fit"] == "available"
            assert check["probability_production"] == "finished"
            assert "Old gap is not current work" not in json.dumps(frame["current_work"])
            assert any(item.get("tool") == "research.actions" and item.get("status") == "ok"
                       for item in tool_receipts(kwargs["input"]))
            return response(
                {"step": {"kind": "finish", "disposition": "answer", "text": "已按专家修正说明。"}}
            ), {}

        async def close(self):
            pass

    runtime = AssistantRuntime(tools.service, tools.config, lambda: Script())
    tools.service.actions = ResearchActionService(tools.service, None, runtime)
    try:
        source = start(runtime, ctx, "Explain the qualified scope")
        assert runtime.store.write(source["id"], 1, "started", {}, status="running")
        original = save(
            tools.service,
            ctx.owner,
            ctx.research_id,
            SaveResearchRecord(
                operation_id=str(uuid4()),
                record_type="reason",
                title="Original interpretation",
                summary="Original qualified interpretation",
                content="Original full reasoning.",
                basis="inference",
            ),
            task_context={"task_id": source["id"], "generation": 1},
        )
        concern_record = save(
            tools.service,
            ctx.owner,
            ctx.research_id,
            SaveResearchRecord(
                operation_id=str(uuid4()),
                record_type="reason",
                title="Scope of the measurement",
                summary="The measurement supports a limited interpretation.",
                content="Only the original measurement scope was assessed.",
                basis="inference",
                related_record_ids=[original.id],
                concern={
                    "question": "Does the measurement capture observed behavior?",
                    "why_it_matters": "The answer depends on what was measured.",
                    "status": "addressed",
                    "conclusion_impact": "Interpretation is limited to the saved definition.",
                    "next_step_or_reason": "No broader behavioral claim is made.",
                },
            ),
            task_context={"task_id": source["id"], "generation": 1},
        )
        closure_record = save(
            tools.service,
            ctx.owner,
            ctx.research_id,
            SaveResearchRecord(
                operation_id=str(uuid4()),
                record_type="finding",
                title="Limited answer",
                summary="The original interpretation is bounded by its measurement.",
                content="This synthetic review does not certify an empirical finding.",
                basis="inference",
                related_record_ids=[concern_record.id],
                closure_review={
                    "outcome": "evidence_limited",
                    "answer": "Only the recorded construct can be interpreted.",
                    "stop_reason": "No further evidence is available within this local scope.",
                    "remaining_uncertainties": ["Behavioral interpretation remains unknown."],
                },
            ),
            task_context={"task_id": source["id"], "generation": 1},
        )
        tools.service.save_requirement(
            ctx.owner,
            ctx.research_id,
            SaveRequirement(operation_id=str(uuid4()), text="Use observed behavior, not norms"),
        )
        guidance = tools.service.get(ctx.owner, ctx.research_id)["requirements"][0]
        assert runtime.store.write(
            source["id"],
            1,
            "result",
            {
                "text": "Original explanation with an old gap",
                "gaps": ["Old gap is not current work"],
            },
            status="succeeded",
        )
        current = start(runtime, ctx, "Continue interpreting the original scope", source["id"])
        run_id = str(uuid4())
        with tools.service.database.session() as session:
            session.add(
                RelationshipPlanRow(
                    id="original-plan", research_id=ctx.research_id, revision=1, payload={}
                )
            )
            session.flush()
            session.add(
                RelationshipJobRow(
                    id="original-run",
                    research_id=ctx.research_id,
                    plan_id="original-plan",
                    kind="run",
                    status="running",
                    generation=1,
                    binding={
                        "predictive_retry_contexts": {
                            "posterior": {
                                "task_context": {"task_id": current["id"], "generation": 1},
                            }
                        }
                    },
                    payload={
                        "input_job_id": "original-input-job",
                        "input_id": "original-input-id",
                        "result_handle": "original-result",
                        "content_result_id": "original-content",
                        "postprocessing_stage": "predictive",
                        "predictive": {
                            "prior": "failed",
                            "posterior": "running",
                            "errors": {"prior": "Prior simulations exceeded memory"},
                        },
                    },
                )
            )
            session.add(
                CodeRunRow(
                    id=run_id,
                    research_id=ctx.research_id,
                    operation_id=str(uuid4()),
                    payload={
                        "background": True,
                        "status": "queued",
                        "task_context": {"task_id": current["id"], "generation": 1},
                    },
                )
            )
            session.commit()
        runtime._execute(ctx.owner, ctx.research_id, current)
        result = runtime.store.get(ctx.owner, ctx.research_id, current["id"])
        assert result["status"] == "succeeded", runtime.store.events(
            ctx.owner, ctx.research_id, current["id"]
        )
        assert len(frames) == 2
        events = runtime.store.events(ctx.owner, ctx.research_id, current["id"])
        assert [
            event["data"]["arguments"]
            for event in events
            if event["kind"] == "tool_started" and event["data"]["tool"] == "research.actions"
        ] == [{"operation_id": None}]
        artifacts = runtime.store.artifacts(ctx.owner, ctx.research_id, current["id"])
        assert not any(a["tool"] == "research.memory" for a in artifacts.values())
    finally:
        runtime.close()


def test_real_question_reply_starts_with_actual_pending_state_not_original_gap(tools):
    ctx = begin(tools)
    frames = []

    class Script:
        client = None

        async def respond(self, **kwargs):
            frame = json.loads(kwargs["input"][1]["content"])
            frames.append(frame)
            assert frame["current_work"] == {
                "pending_questions": [],
                "background_status": [],
            }
            assert "Only independent pronouns" in kwargs["input"][-1]["content"]
            assert "Original unresolved scope" not in json.dumps(frame["current_work"])
            return response(
                {"step": {"kind": "finish", "disposition": "answer", "text": "已读取真实回答。"}}
            ), {}

        async def close(self):
            pass

    runtime = AssistantRuntime(tools.service, tools.config, lambda: Script())
    actions = ResearchActionService(tools.service, None, runtime)
    tools.service.actions = actions
    try:
        source = start(runtime, ctx, "Which pronouns are in scope?")
        question = actions.publish(
            ctx.owner,
            ctx.research_id,
            PublishQuestion(
                operation_id=str(uuid4()),
                context=ActionContext(task_id=source["id"], generation=1),
                question="Independent or all pronouns?",
                gaps=["Original unresolved scope"],
            ),
        )
        assert runtime.store.write(
            source["id"],
            1,
            "result",
            {"text": question["question"], "gaps": ["Original unresolved scope"]},
            status="waiting_for_input",
        )
        waiting = runtime.store.get(ctx.owner, ctx.research_id, source["id"])
        replied = runtime.store.command(
            ctx.owner,
            ctx.research_id,
            "reply",
            TaskCommand(
                operation_id=str(uuid4()),
                expected_version=waiting["version"],
                reply="Only independent pronouns",
            ),
            source["id"],
        )
        runtime._execute(ctx.owner, ctx.research_id, replied)
        assert runtime.store.get(ctx.owner, ctx.research_id, source["id"])["status"] == "succeeded"
        assert len(frames) == 1
        assert actions.pending_questions(ctx.owner, ctx.research_id, task_id=source["id"]) == []
    finally:
        runtime.close()
