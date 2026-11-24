"""Real native loop with synthetic responses; no provider or computation."""

import asyncio
import json

import pytest


from grammosaic.app.storage import EventRow, MemoryRow, TaskRow
from grammosaic.assistant.tasks.context import bounded_worker_context
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from tests.fixtures.assistant.native import current_frame
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


@pytest.mark.parametrize("reviewer", [False, True])
def test_worker_reads_original_evidence_receives_live_guidance_and_returns_candidate(
    tools, monkeypatch, reviewer
):
    ctx = begin(tools)
    with tools.service.database.session() as session:
        session.add(
            MemoryRow(
                id="source-definition",
                research_id=ctx.research_id,
                revision=1,
                payload={
                    "id": "source-definition",
                    "kind": "researcher_note",
                    "text": "Norms do not measure observed behavior.",
                    "basis": "source",
                },
            )
        )
        session.commit()
    ctx.worker_scope = {
        "title": "Check measurement",
        "question": "What does the source actually measure?",
        "rationale": "Check applicability",
        "expected_output": "Definition and limits",
        "allow_computation": False,
        "allowed_tools": ["research.record.read"],
    }
    if reviewer:
        ctx.worker_scope["review"] = {"nodes": {}, "facts": {"nodes": {}}}
        ctx.worker_scope["review_stage"] = "informed"
    other = begin(tools)
    with tools.service.database.session() as session:
        for identity, research_id in (
            ("live-input", ctx.research_id),
            ("other-input", other.research_id),
        ):
            session.add(
                TaskRow(
                    id=identity,
                    research_id=research_id,
                    kind="assistant",
                    status="running",
                    version=1,
                    generation=1,
                    payload={},
                )
            )
        session.flush()
        old = EventRow(
            task_id="live-input",
            generation=1,
            payload={
                "kind": "message",
                "data": {"source": "user_request", "role": "user", "text": "old input"},
            },
        )
        session.add(old)
        session.flush()
        from grammosaic.app.research.user_messages import latest_research_user_event

        ctx.worker_scope["user_input_cursor"] = latest_research_user_event(session, ctx.research_id)
        assert ctx.worker_scope["user_input_cursor"] == old.id
        session.commit()
    original = tools.service.get
    guidance = []
    monkeypatch.setattr(
        tools.service,
        "get",
        lambda *a, **kw: {**original(*a, **kw), "requirements": list(guidance)},
    )
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["research.record.read"]))
    agent.activate("research", "worker")

    class Client:
        calls = 0

        async def respond(self, **kwargs):
            self.calls += 1
            assert "report.worker_output" in kwargs["input"][0]["content"]
            finish = next(tool for tool in kwargs["tools"] if tool["name"] == "finish")
            assert "report.worker_output" in finish["description"]
            fields = finish["parameters"]["properties"]
            assert "next_steps" not in fields
            assert fields["report"]["required"] == ["worker_output"]
            assert "report=null" not in finish["parameters"]["properties"]["disposition"]["description"]
            names = {tool["name"] for tool in kwargs["tools"]}
            assert "research__worker__start" not in names
            assert "workspace__requirement__save" not in names
            if self.calls == 1:
                with tools.service.database.session() as session:
                    for task_id, source, text in (
                        (
                            "live-input",
                            "user_request",
                            "  Expert correction: inspect this point.  ",
                        ),
                        ("live-input", "host_continuation", "host text must not appear"),
                        ("other-input", "user_request", "other research must not appear"),
                    ):
                        session.add(
                            EventRow(
                                task_id=task_id,
                                generation=1,
                                payload={
                                    "kind": "message",
                                    "data": {
                                        "source": source,
                                        "role": "user",
                                        "text": text,
                                        "references": [
                                            {
                                                "request": {
                                                    "kind": "plan",
                                                    "plan_id": "selected-plan",
                                                },
                                                "value": {
                                                    "secret_frozen_value": "do not serialize"
                                                },
                                            }
                                        ],
                                    },
                                },
                            )
                        )
                    session.commit()
                guidance.append(
                    {
                        "id": "expert",
                        "version": 1,
                        "status": "active",
                        "text": "Keep norms distinct from observations.",
                    }
                )
                name, arguments = "research__record__read", {"record_id": "source-definition"}
            else:
                assert self.calls == 2, kwargs["input"][-1]
                frame = current_frame(kwargs["input"])
                assert "Keep norms distinct from observations." in str(frame["expert_guidance"])
                assert "research_memory" not in frame and "delegation" not in frame
                pending = frame["pending_expert_inputs"]
                assert "not adopted or executed" in pending["meaning"]
                assert len(pending["messages"]) == 1
                message = pending["messages"][0]
                assert message["text"] == "  Expert correction: inspect this point.  "
                assert message["references"] == [{"kind": "plan", "plan_id": "selected-plan"}]
                assert "secret_frozen_value" not in str(pending)
                feedback = next(
                    item for item in kwargs["input"] if item.get("type") == "function_call_output"
                )
                assert "Norms do not measure observed behavior." in feedback["output"]
                read = json.loads(feedback["output"])
                name, arguments = (
                    "finish",
                    {
                        "disposition": "answer",
                        "report": {
                            "worker_output": {
                                "summary": "The measure concerns norms, not observed practice.",
                                "actual_read_scope": ["Original definition"],
                                "findings": ["Normative measure"],
                                "contrary_evidence": ["Cannot infer observed behavior"],
                                "limitations": ["No behavioral observations read"],
                                "evidence_refs": [read["result_ref"]],
                                "requests": [
                                    "Consider another measure if observed practice is essential"
                                ],
                            }
                        },
                    },
                )
            return {
                "output": [
                    {
                        "type": "function_call",
                        "name": name,
                        "arguments": json.dumps(arguments),
                        "call_id": str(self.calls),
                    }
                ]
            }, {}

    result = asyncio.run(
        agent.run(Client(), bounded_worker_context(ctx, {"worker": ctx.worker_scope}))
    )
    assert result["worker_output"]["findings"] == ["Normative measure"]
    assert result["claims"] == []
    assert result["disposition"] == "answer"


def test_readability_loop_does_not_reinsert_hidden_guidance(tools, monkeypatch):
    from grammosaic.assistant.tasks.actions import read_discussion

    ctx = begin(tools)
    ctx.worker_scope = {
        "purpose": "readability",
        "title": "Independent reading",
        "question": "Read report",
        "rationale": "Author answer key must be withheld",
        "expected_output": "What is unclear",
        "allow_computation": False,
        "allowed_tools": [],
    }
    original = tools.service.get
    monkeypatch.setattr(
        tools.service,
        "get",
        lambda *a, **kw: {
            **original(*a, **kw),
            "requirements": [{"text": "Hidden expert explanation"}],
        },
    )
    ctx.references = [
        {
            "kind": "report",
            "request": {"kind": "report", "report_id": "r"},
            "value": {
                "id": "r",
                "title": "What do the measurements show?",
                "narrative": {"answer": "The difference is uncertain."},
                "html": "<p>The difference is uncertain.</p>",
                "records": [{"text": "Hidden author explanation"}],
            },
        }
    ]
    reads = read_discussion(tools, ctx)
    assert "Hidden author explanation" not in str(reads)
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=[]))
    agent.activate("research", "worker")

    class Client:
        async def respond(self, **kwargs):
            frame = current_frame(kwargs["input"])
            assert "expert_guidance" not in frame and "pending_expert_inputs" not in frame
            assert "Hidden" not in str(frame)
            assert "The difference is uncertain." in str(frame)
            return {
                "output": [
                    {
                        "type": "function_call",
                        "name": "finish",
                        "call_id": "reader",
                        "arguments": json.dumps(
                            {
                                "disposition": "answer",
                                "report": {
                                    "worker_output": {
                                        "summary": "The measures are not explained.",
                                        "actual_read_scope": ["Report"],
                                        "findings": ["The reported difference is uncertain."],
                                        "contrary_evidence": [],
                                        "limitations": ["Cannot tell what was measured."],
                                        "evidence_refs": [],
                                        "requests": [
                                            "Explain the measures before presenting the finding."
                                        ],
                                    }
                                },
                            }
                        ),
                    }
                ]
            }, {"mode": "synthetic"}

    output = asyncio.run(
        agent.run(
            Client(),
            bounded_worker_context(
                ctx, {"worker": ctx.worker_scope, "references": ctx.references}, reads
            ),
            history=[],
        )
    )
    assert output["worker_output"]["limitations"] == ["Cannot tell what was measured."]
    assert ctx.references[0]["value"]["records"][0]["text"] == "Hidden author explanation"
