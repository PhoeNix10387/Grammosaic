"""Explicit stage delivery refreshes state within the same native research turn."""

import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tasks.session import SessionPrompt
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from tests.fixtures.assistant.native import current_frame, response
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def native_call(identity, name, **arguments):
    return {
        "type": "function_call",
        "call_id": identity,
        "name": name.replace(".", "__"),
        "arguments": json.dumps(arguments, ensure_ascii=False),
    }


def tool_outputs(messages):
    return {
        item["call_id"]: json.loads(item["output"])
        for item in messages
        if item.get("type") == "function_call_output"
    }


def test_handoff_keeps_native_tail_and_rebases_on_current_authoritative_state():
    text = "Assess the strength of this source."
    original = {"id": "r1", "status": "active", "summary": "Original judgment"}
    state = {
        "current_request": {"source": "user_request", "text": text},
        "research_memory": {"entries": [original]},
        "expert_guidance": [{"id": "guidance", "text": "Consider the full source"}],
    }
    exact = "E1#/data/value/observations/0"
    evidence = [{"result_ref": "E1", "tool": "evidence.result", "status": "ok"}]
    prompt = SessionPrompt(state, [], SkillRegistry())
    opening = prompt.messages("guide", [], evidence)
    old_reasoning = {"type": "reasoning", "encrypted_content": "old reasoning"}
    statement = {"type": "output_text", "text": "The initial reading was ambiguous."}
    stage_message = {
        "type": "message",
        "role": "assistant",
        "content": [statement, {"type": "refusal", "refusal": "Excluded native content"}],
    }
    read = native_call("old-read", "evidence.result", result_ref=exact)
    prompt.extend([old_reasoning, stage_message, read])
    prompt.append_output("old-read", {"status": "ok", "data": "Expanded old observation"})
    finish = native_call("stage", "finish", disposition="continue")
    stage_report = {"status": "in_progress", "text": "The source was located."}
    prompt.extend([finish])
    prompt.append_output("stage", stage_report)
    failed = native_call("failed", "evidence.result", result_ref=exact + "/unknown")
    skipped = native_call("skipped", "evidence.result", result_ref=exact)
    failure = {"status": "error", "error": {"code": "invalid_reference", "message": "Bad path"}}
    skipped_feedback = {"status": "not_executed", "reason": "Earlier call failed"}
    prompt.extend([failed, skipped])
    prompt.append_output("failed", failure)
    prompt.append_output("skipped", skipped_feedback)

    current = {"id": "r2", "status": "active", "summary": "Corrected judgment"}
    state["research_memory"]["entries"] = [{**original, "status": "superseded"}, current]
    state["expert_guidance"][0]["text"] = "Distinguish reported norms from observed behavior"
    state["current_work"] = {"background_status": [{"id": "job", "status": "stopped"}]}
    before = prompt.messages("guide", [], evidence)
    batch_start = len(prompt.exchanges)
    batch = [
        {"type": "reasoning", "id": "r-opaque", "encrypted_content": "  keep exactly  "},
        native_call("save", "research.record.save", evidence_refs=[exact]),
        native_call("read", "evidence.result", result_ref=exact),
    ]
    prompt.extend(batch)
    prompt.append_output("save", {"status": "ok", "result_ref": "E2"})
    prompt.append_output("read", {"status": "ok", "data": {"value": "Original observation"}})
    tail = deepcopy(prompt.exchanges[batch_start:])
    saved = {"result_ref": "E2", "saved": {**current, "evidence_refs": [exact]}}
    prompt.handoff(batch_start, [saved], "task", 4)
    rebased = prompt.messages("guide", [], evidence)

    assert rebased[2] == {"role": "user", "content": text}
    assert rebased[3:] == tail
    serialized = json.dumps(rebased)
    assert old_reasoning["encrypted_content"] not in serialized
    assert "Expanded old observation" not in serialized
    assert "Excluded native content" not in serialized
    assert "Consider the full source" not in serialized
    projected = current_frame(rebased)
    completed = projected["completed_work"]
    assert completed["task_id"] == "task" and completed["generation"] == 4
    assert completed["history_read"] == {
        "tool": "research.history",
        "arguments": {"task_id": "task", "include_later": True},
    }
    assert completed["saved_work"] == [saved]
    assert completed["stage_messages"] == [{**stage_message, "content": [statement]}]
    assert completed["stage_reports"] == [stage_report]
    assert completed["historical_diagnostics"] == [
        {"attempt": failed, "feedback": failure},
        {"attempt": skipped, "feedback": skipped_feedback},
    ]
    assert projected["research_memory"] == state["research_memory"]
    assert projected["expert_guidance"] == state["expert_guidance"]
    assert projected["current_work"] == state["current_work"]
    assert projected["saved_evidence"] == evidence
    assert current_frame(before)["research_memory"] == projected["research_memory"]
    assert current_frame(opening)["research_memory"]["entries"] == [original]


@pytest.mark.parametrize("reply_ids", [[], ["first"], ["first", "first"], ["first", "other"]])
def test_handoff_rejects_missing_duplicate_or_unmatched_replies(reply_ids):
    prompt = SessionPrompt({}, [], SkillRegistry())
    prompt.messages("guide", [], [])
    prompt.extend([native_call(name, "research.context") for name in ("first", "second")])
    for identity in reply_ids:
        prompt.append_output(identity, {"status": "ok"})
    before = deepcopy(prompt.messages("guide", [], []))
    with pytest.raises(ValueError, match="complete native response batch"):
        prompt.handoff(0, [{"result_ref": "E1"}], "task", 4)
    assert prompt.messages("guide", [], []) == before


@pytest.fixture
def active_task(tools):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=ctx.research["version"],
            question="Assess the available source.",
        ),
    )
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    assert store.write(ctx.task_id, ctx.task_generation, "started", {}, status="running")
    return ctx


def save_record(identity, **extra):
    return native_call(
        identity,
        "research.record.save",
        record_type="reason",
        title="Scope of the available source",
        summary="The source supports a limited interpretation.",
        content="The full explanation retains the observed scope.",
        basis="inference",
        **extra,
    )


def test_read_receipt_is_linked_within_a_stage_and_reopens_after_progress(tools, active_task):
    ctx = active_task
    source = call(tools, ctx, "research.context")
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["evidence.result"]))
    reference = agent.handles.encode(source.result_ref)
    title = reference + "#/data/value/research/title"
    question = reference + "#/data/value/research/question"

    class Client:
        count = 0

        async def respond(self, **kwargs):
            self.count += 1
            messages = kwargs["input"]
            outputs = tool_outputs(messages)
            if self.count == 1:
                return {
                    "output": [
                        native_call("first", "evidence.result", result_ref=title),
                        native_call("other", "evidence.result", result_ref=question),
                    ]
                }, {}
            if self.count == 2:
                assert "data" in outputs["first"]
                return {"output": [native_call("again", "evidence.result", result_ref=title)]}, {}
            if self.count == 3:
                assert outputs["again"]["earlier_call_id"] == "first"
                assert outputs["again"]["result_ref"] == outputs["first"]["result_ref"]
                assert "data" not in outputs["again"]
                return {
                    "output": [
                        native_call(
                            "stage", "finish", disposition="continue", text="The source is located."
                        )
                    ]
                }, {}
            if self.count == 4:
                assert list(outputs) == ["stage"]
                assert (
                    current_frame(messages)["completed_work"]["history_read"]["arguments"][
                        "task_id"
                    ]
                    == ctx.task_id
                )
                return {"output": [native_call("later", "evidence.result", result_ref=title)]}, {}
            assert list(outputs) == ["stage", "later"]
            assert outputs["later"]["data"]["value"] == ctx.research["title"]
            return response({"step": {"kind": "answer", "text": "Source checked."}}), {}

    result = asyncio.run(
        agent.run(
            Client(),
            {"memory_reader": "research.memory", "current_request": {"text": "Assess the source"}},
        )
    )
    assert result["text"] == "Source checked."


def test_runner_delivers_saved_record_and_report_only_at_explicit_stage_boundary(
    tools, active_task, monkeypatch
):
    ctx = active_task
    monkeypatch.setattr(
        tools.service, "relationships", SimpleNamespace(plans=lambda *_: []), raising=False
    )
    initial = call(tools, ctx, "research.context")
    store = TaskStore(tools.service, tools.config)
    assert store.write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {},
        artifact=initial.model_dump(mode="json"),
    )
    source_pointer = "#/data/value/research/title"
    names = [
        "evidence.result",
        "research.record.read",
        "research.record.save",
        "workspace.report.progress",
        "workspace.report.read",
    ]
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=names))
    handles = agent.handles
    reference = handles.encode(initial.result_ref) + source_pointer
    earlier = native_call("earlier-read", "evidence.result", result_ref=reference)
    saved_batch = [
        {"type": "reasoning", "id": "saving", "encrypted_content": "provider state"},
        save_record("save-record", evidence_refs=[reference]),
        native_call("save-report", "workspace.report.progress"),
    ]
    frame = {"memory_reader": "research.memory", "current_request": {"text": "Assess the source"}}

    class Client:
        requests = []

        async def respond(self, **kwargs):
            messages = kwargs["input"]
            self.requests.append(messages)
            outputs = tool_outputs(messages)
            projected = current_frame(messages)
            if len(self.requests) == 1:
                return {"output": [earlier]}, {}
            if len(self.requests) == 2:
                assert "completed_work" not in projected
                assert outputs["earlier-read"]["status"] == "ok", outputs["earlier-read"]
                return {"output": saved_batch}, {}
            if len(self.requests) == 3:
                assert agent.ctx is ctx and agent.handles is handles
                assert all(value["status"] == "ok" for value in outputs.values()), {
                    key: value.get("error", value.get("diagnostic"))
                    for key, value in outputs.items()
                }
                assert earlier in messages and "earlier-read" in outputs
                assert "completed_work" not in projected
                return {
                    "output": [
                        native_call("reuse", "evidence.result", result_ref=reference),
                        native_call("same-report-before-delivery", "workspace.report.progress"),
                    ]
                }, {}
            if len(self.requests) == 4:
                assert "completed_work" not in projected
                assert outputs["reuse"]["earlier_call_id"] == "earlier-read"
                assert earlier in messages
                return {
                    "output": [
                        {"type": "reasoning", "encrypted_content": "delivery reasoning"},
                        native_call(
                            "stage", "finish", disposition="continue", text="Source assessed."
                        ),
                    ]
                }, {}
            if len(self.requests) == 5:
                assert earlier not in messages and "earlier-read" not in outputs
                assert messages[3]["encrypted_content"] == "delivery reasoning"
                assert list(outputs) == ["stage"]
                assert outputs["stage"]["status"] != "error"
                saved_outputs = tool_outputs(self.requests[2])
                completed = projected["completed_work"]
                assert (completed["task_id"], completed["generation"]) == (
                    ctx.task_id,
                    ctx.task_generation,
                )
                record, report = completed["saved_work"]
                assert record["result_ref"] == saved_outputs["save-record"]["result_ref"]
                assert (
                    report["result_ref"]
                    == tool_outputs(self.requests[3])["same-report-before-delivery"]["result_ref"]
                )
                assert record["saved"]["id"] in {
                    entry["id"] for entry in projected["research_memory"]["entries"]
                }
                assert "content" not in record["saved"]
                assert "evidence_refs" not in record["saved"]
                assert "text" not in record["saved"]
                assert "fulfilled_result_ids" not in report["saved"]
                assert handles.decode(reference) == initial.result_ref + source_pointer
                record_read, report_read = record["read"], report["read"]
                return {
                    "output": [
                        native_call("read-again", "evidence.result", result_ref=reference),
                        native_call("read-record", record_read["tool"], **record_read["arguments"]),
                        native_call("read-report", report_read["tool"], **report_read["arguments"]),
                        native_call("same-report", "workspace.report.progress"),
                    ]
                }, {}
            assert len(self.requests) == 6
            assert (
                outputs["read-again"]["data"]
                == tool_outputs(self.requests[1])["earlier-read"]["data"]
            )
            assert outputs["read-record"]["data"]["value"]["content"] == (
                "The full explanation retains the observed scope."
            )
            assert outputs["read-report"]["data"]["value"]["body"]
            assert "html" not in outputs["read-report"]["data"]["value"]
            report_id = tool_outputs(self.requests[2])["save-report"]["data"]["value"]["id"]
            assert outputs["same-report"]["data"]["value"]["id"] == report_id
            assert messages[: len(self.requests[4])] == self.requests[4]
            return response({"step": {"kind": "answer", "text": "Saved and verified."}}), {}

    client = Client()
    result = asyncio.run(agent.run(client, frame))
    assert result["text"] == "Saved and verified."


@pytest.mark.parametrize(
    "blocked_by", ["failed_sibling", "unknown_operation", "unpublished_search"]
)
def test_runner_keeps_chain_when_a_successful_save_cannot_close_the_batch(
    tools, active_task, blocked_by
):
    ctx = active_task
    agent = ResearchAgent(
        tools,
        ctx,
        TaskRequirements(allowed_tools=["research.record.save", "research.record.read"]),
    )
    opening_batch = [
        {"type": "reasoning", "id": "previous", "encrypted_content": "older native response"},
        native_call("discover", "tools", names=["research.record.read"]),
    ]
    batch = [save_record("save")]
    if blocked_by == "failed_sibling":
        batch.extend(
            [
                native_call("failed", "research.record.read", record_id="missing"),
                native_call("skipped", "research.record.read", record_id="unreached"),
                native_call(
                    "undelivered", "finish", disposition="continue", text="Premature delivery."
                ),
            ]
        )
    elif blocked_by == "unknown_operation":
        ctx.unknown_operations.add("unresolved-operation")
    else:
        ctx._discovery_batches = {"original-search": {"question": "Original pending search"}}
    clean_save = save_record("clean-save", qualification="A second reason for narrowing scope.")
    answer = response({"step": {"kind": "answer", "text": "Saved."}})

    class Client:
        requests = []

        async def respond(self, **kwargs):
            messages = kwargs["input"]
            self.requests.append(messages)
            if len(self.requests) == 1:
                return {"output": opening_batch}, {}
            if len(self.requests) == 2:
                return {"output": batch}, {}
            projected = current_frame(messages)
            outputs = tool_outputs(messages)
            if len(self.requests) == 4:
                if blocked_by != "failed_sibling":
                    assert "completed_work" not in projected
                    assert "save" in outputs
                    assert outputs["blocked-stage"]["status"] != "error"
                    return answer, {}
                earlier = tool_outputs(self.requests[2])
                assert "completed_work" not in projected
                assert "save" in outputs and "clean-save" in outputs
                return {
                    "output": [
                        native_call(
                            "stage",
                            "finish",
                            disposition="continue",
                            text="The repaired judgment is ready.",
                        )
                    ]
                }, {}
            if len(self.requests) == 5:
                earlier = tool_outputs(self.requests[3])
                completed = projected["completed_work"]
                assert list(outputs) == ["stage"]
                assert [receipt["result_ref"] for receipt in completed["saved_work"]] == [
                    earlier["save"]["result_ref"],
                    earlier["clean-save"]["result_ref"],
                ]
                assert completed["historical_diagnostics"] == [
                    {"attempt": attempt, "feedback": earlier[attempt["call_id"]]}
                    for attempt in batch[1:]
                ]
                return answer, {}
            assert len(self.requests) == 3
            assert messages[: len(self.requests[1])] == self.requests[1]
            assert "completed_work" not in projected
            assert outputs["save"]["status"] == "ok"
            record = outputs["save"]["data"]["value"]
            assert record["id"] in {
                entry["id"] for entry in projected["research_memory"]["entries"]
            }
            if blocked_by == "failed_sibling":
                assert outputs["failed"]["error"]["code"] == "not_found"
                assert outputs["skipped"]["status"] == "not_executed"
                assert [
                    entry["arguments"]
                    for entry in ctx.trace
                    if entry["result"]["tool"] == "research.record.read"
                ] == [{"record_id": "missing"}]
                return {"output": [clean_save]}, {}
            return {
                "output": [
                    native_call(
                        "blocked-stage",
                        "finish",
                        disposition="continue",
                        text="The judgment is ready.",
                    )
                ]
            }, {}

    assert (
        asyncio.run(agent.run(Client(), {"memory_reader": "research.memory"}))["text"] == "Saved."
    )


def test_stage_delivery_defers_handoff_when_batch_links_to_an_earlier_read(tools, active_task):
    ctx = active_task
    source = call(tools, ctx, "research.context")
    store = TaskStore(tools.service, tools.config)
    assert store.write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {},
        artifact=source.model_dump(mode="json"),
    )
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["evidence.result"]))
    reference = agent.handles.encode(source.result_ref) + "#/data/value/research/title"
    original_read = native_call("original", "evidence.result", result_ref=reference)
    final_batch = [
        {"type": "reasoning", "encrypted_content": "complete delivery reasoning"},
        native_call("deliver-alone", "finish", disposition="continue", text="Reading complete."),
    ]

    class Client:
        calls = 0

        async def respond(self, **kwargs):
            self.calls += 1
            messages = kwargs["input"]
            outputs = tool_outputs(messages)
            if self.calls == 1:
                return {
                    "output": [
                        original_read,
                        native_call(
                            "other",
                            "evidence.result",
                            result_ref=agent.handles.encode(source.result_ref)
                            + "#/data/value/research/question",
                        ),
                    ]
                }, {}
            if self.calls == 2:
                assert outputs["original"]["data"]["value"] == ctx.research["title"]
                return {
                    "output": [
                        native_call("reuse", "evidence.result", result_ref=reference),
                        native_call(
                            "linked-delivery", "finish", disposition="continue", text="Source read."
                        ),
                    ]
                }, {}
            if self.calls == 3:
                assert "completed_work" not in current_frame(messages)
                assert original_read in messages
                assert outputs["reuse"].get("earlier_call_id") == "original", json.dumps(
                    outputs["reuse"]
                )
                assert outputs["linked-delivery"]["status"] != "error"
                assert outputs["original"]["data"]["value"] == ctx.research["title"]
                return {"output": final_batch}, {}
            if self.calls == 4:
                assert "completed_work" in current_frame(messages)
                assert original_read not in messages
                assert messages[2:4] == final_batch
                assert list(outputs) == ["deliver-alone"]
                assert outputs["deliver-alone"]["status"] != "error"
                return {
                    "output": [native_call("reopen", "evidence.result", result_ref=reference)]
                }, {}
            assert self.calls == 5
            assert outputs["reopen"]["data"]["value"] == ctx.research["title"]
            assert "earlier_call_id" not in outputs["reopen"]
            return response({"step": {"kind": "answer", "text": "Checked."}}), {}

    result = asyncio.run(agent.run(Client(), {"memory_reader": "research.memory"}))
    assert result["text"] == "Checked."
