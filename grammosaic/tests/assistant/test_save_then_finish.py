"""Ordered native saves and delivery use real isolated research persistence."""

import asyncio
import json
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from tests.fixtures.assistant.native import current_frame
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401

CONTENT = "The interpretation remains tentative.\n\nThe original scope and caveat are retained."


def native(identity, name, **arguments):
    return {
        "type": "function_call",
        "call_id": identity,
        "name": name.replace(".", "__"),
        "arguments": json.dumps(arguments),
    }


def save(identity, **changes):
    arguments = dict(
        record_type="reason",
        title=identity,
        summary="A limited interpretation with an explicit caveat.",
        content=CONTENT,
        basis="inference",
        qualification="Applies only within the observed scope.",
        limitations=["The source alone cannot establish causality."],
        reconsider_when="New contrary evidence becomes available.",
    )
    arguments.update(changes)
    return native(identity, "research.record.save", **arguments)


def finish(identity="finish", disposition="answer", **changes):
    return native(identity, "finish", disposition=disposition, **{"text": CONTENT, **changes})


def outputs(messages):
    return {
        item["call_id"]: json.loads(item["output"])
        for item in messages
        if item.get("type") == "function_call_output"
    }


class Client:
    def __init__(self, *steps):
        self.steps = steps
        self.requests = []

    async def respond(self, **kwargs):
        self.requests.append(kwargs["input"])
        index = len(self.requests) - 1
        assert index < len(self.steps), "Unexpected extra model round trip"
        step = self.steps[index]
        return {"output": step(kwargs["input"]) if callable(step) else step}, {}


@pytest.fixture
def agent(tools):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=ctx.research["version"],
            question="Save the scoped interpretation and answer.",
        ),
    )
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    assert store.write(ctx.task_id, ctx.task_generation, "started", {}, status="running")
    return ResearchAgent(
        tools,
        ctx,
        TaskRequirements(allowed_tools=["research.record.save", "research.record.read"]),
    )


def run(agent, client):
    return asyncio.run(
        agent.run(
            client,
            {"memory_reader": "research.memory", "current_request": {"text": "Save and answer"}},
        )
    )


def persisted(tools, agent):
    ctx = tools.begin(agent.ctx.owner, agent.ctx.research_id)
    memory = call(tools, ctx, "research.memory").data["value"]
    return [
        call(tools, ctx, "research.record.read", record_id=entry["id"]).data["value"]
        for entry in memory["entries"]
    ]


@pytest.mark.parametrize("disposition", ["answer", "deliver"])
def test_save_and_final_delivery_need_one_model_response(tools, agent, disposition):
    client = Client([save("judgment"), finish(disposition=disposition)])
    result = run(agent, client)
    assert len(client.requests) == 1
    assert result["text"] == CONTENT
    assert result["disposition"] == disposition
    assert result["delivery"]["status"] == "complete"
    (record,) = persisted(tools, agent)
    assert record["content"] == CONTENT
    assert record["qualification"] == "Applies only within the observed scope."
    assert record["limitations"] == ["The source alone cannot establish causality."]
    assert record["reconsider_when"] == "New contrary evidence becomes available."


def test_completed_bounded_continue_delivers_prepared_researcher_language_and_next_step(agent):
    reply = "已保存两张图。共 199 种语言，少数档位的样本仍不足以判断。"
    next_step = {
        "title": "核查语系构成",
        "reason": "先看哪些语系贡献了这些差异。",
        "message": "请在同一批语言上比较各档的语系构成。",
        "references": [],
    }
    client = Client([
        save("同批语言的描述结果"),
        finish(disposition="continue", text=reply, next_steps=[next_step]),
    ])
    result = run(agent, client)
    assert len(client.requests) == 1
    assert result["disposition"] == "answer"
    assert result["text"] == reply
    assert result["next_steps"] == [next_step]


def test_open_background_work_keeps_continue_in_the_same_turn(agent):
    agent.pending_background = lambda: [{"id": "original-work"}]
    next_step = {
        "title": "核查语系构成",
        "reason": "先看哪些语系贡献了这些差异。",
        "message": "请在同一批语言上比较各档的语系构成。",
        "references": [],
    }
    client = Client([
        finish("stage", disposition="continue", next_steps=[next_step]),
    ], [finish("wait", disposition="wait_background")])
    result = run(agent, client)
    assert len(client.requests) == 2
    assert result["disposition"] == "wait_background"
    assert not result.get("next_steps")


def test_failed_save_skips_finish_and_repairs_without_repeating_success(tools, agent):
    def repair(messages):
        feedback = outputs(messages)
        assert feedback["good"]["status"] == "ok"
        assert feedback["bad"]["status"] == "error"
        assert feedback["bad"]["error"]["code"] == "invalid_input"
        assert feedback["premature"]["status"] == "not_executed"
        assert feedback["bad"]["batch"] == {
            "failed_call": {"call_id": "bad", "name": "research__record__save"},
            "completed_before": [{"call_id": "good", "name": "research__record__save"}],
            "not_executed_after": [{"call_id": "premature", "name": "finish"}],
        }
        assert feedback["premature"]["blocked_by_call_id"] == "bad"
        assert len(persisted(tools, agent)) == 1
        return [save("fixed"), finish()]

    client = Client(
        [save("good"), save("bad", related_record_ids=["missing-record"]), finish("premature")],
        repair,
    )
    result = run(agent, client)
    assert result["text"] == CONTENT
    assert len(client.requests) == 2
    assert {record["title"] for record in persisted(tools, agent)} == {"good", "fixed"}


def test_invalid_finish_repairs_only_finish_after_successful_save(tools, agent):
    def repair(messages):
        feedback = outputs(messages)
        assert feedback["save"]["status"] == "ok"
        assert feedback["invalid"]["status"] == "invalid_parameters"
        assert "No background work is currently pending" in json.dumps(feedback["invalid"])
        assert len(persisted(tools, agent)) == 1
        return [finish()]

    client = Client([save("save"), finish("invalid", disposition="wait_background")], repair)
    assert run(agent, client)["delivery"]["status"] == "complete"
    assert len(client.requests) == 2
    assert len(persisted(tools, agent)) == 1


def test_save_and_continue_handoff_reopens_full_scientific_record(tools, agent):
    def reopen(messages):
        feedback = outputs(messages)
        assert list(feedback) == ["save", "stage"]
        completed = current_frame(messages)["completed_work"]
        assert completed["task_id"] == agent.ctx.task_id
        (saved,) = completed["saved_work"]
        assert saved["saved"]["id"] in {
            entry["id"] for entry in current_frame(messages)["research_memory"]["entries"]
        }
        assert "content" not in saved["saved"]
        assert saved["activity_source"] == {"kind": "record", "id": saved["saved"]["id"]}
        assert saved["activity_relation_basis"] == {"record_id": saved["saved"]["id"]}
        reader = saved["read"]
        return [native("reopen", reader["tool"], **reader["arguments"])]

    def deliver(messages):
        record = outputs(messages)["reopen"]["data"]["value"]
        assert record["content"] == CONTENT
        assert record["limitations"] == ["The source alone cannot establish causality."]
        return [finish()]

    client = Client([save("save"), finish("stage", disposition="continue")], reopen, deliver)
    assert run(agent, client)["text"] == CONTENT
    assert len(client.requests) == 3
    assert len(persisted(tools, agent)) == 1


def test_multiple_saves_execute_in_native_order_before_finish(tools, agent):
    client = Client([save("first"), save("second"), save("third"), finish()])
    result = run(agent, client)
    assert result["delivery"]["status"] == "complete"
    assert len(client.requests) == 1
    saved = [
        entry for entry in agent.ctx.trace if entry["result"]["tool"] == "research.record.save"
    ]
    assert [entry["arguments"]["title"] for entry in saved] == ["first", "second", "third"]
    assert {record["title"] for record in persisted(tools, agent)} == {"first", "second", "third"}


@pytest.mark.parametrize(
    "scientific_feedback",
    [
        {"review_reasons": ["The interpretation needs reassessment."]},
        {"unresolved_challenges": [{"record_id": "synthetic-objection"}]},
        {"effective": False},
        {"dependencies": [{"status": "needs_review"}]},
        {"affected_records": [{"status": "needs_review", "review_reasons": ["Changed basis"]}]},
    ],
)
def test_synthetic_scientific_feedback_requires_reading_without_repeating_save(
    tools, agent, monkeypatch, scientific_feedback
):
    """Only feedback is synthetic; runner execution and record persistence are real."""
    original_apply = agent.apply

    def apply(decision):
        result = original_apply(decision)
        if decision.step.kind == "tool" and decision.step.name == "research.record.save":
            result["data"]["feedback"].update(scientific_feedback)
        return result

    monkeypatch.setattr(agent, "apply", apply)

    def assess(messages):
        feedback = outputs(messages)
        assert feedback["save"]["status"] == "ok"
        assert all(
            feedback[identity]["status"] == "not_executed"
            for identity in ("later-save", "prepared-finish")
        )
        assert "do not repeat the successful save" in feedback["prepared-finish"]["reason"]
        assert len(persisted(tools, agent)) == 1
        return [
            finish(text="The record is saved; its scientific qualification remains unresolved.")
        ]

    client = Client(
        [save("save"), save("later-save"), finish("prepared-finish")],
        assess,
    )
    result = run(agent, client)
    assert "qualification remains unresolved" in result["text"]
    assert len(client.requests) == 2
    assert len(persisted(tools, agent)) == 1


@pytest.mark.parametrize("action", ["correct", "retire"])
def test_real_correction_and_retirement_do_not_block_prepared_finish(tools, agent, action):
    original = call(
        tools,
        agent.ctx,
        "research.record.save",
        operation_id=str(uuid4()),
        **json.loads(save("original")["arguments"]),
    ).data["value"]
    client = Client([save("replacement", action=action, supersedes=original["id"]), finish()])
    result = run(agent, client)
    assert result["delivery"]["status"] == "complete"
    assert len(client.requests) == 1
    records = persisted(tools, agent)
    assert len(records) == 1
    history_ctx = tools.begin(agent.ctx.owner, agent.ctx.research_id)
    historical = call(tools, history_ctx, "research.record.read", record_id=original["id"]).data[
        "value"
    ]
    assert historical["status"] == "superseded"
    saved = next(record for record in records if record["title"] == "replacement")
    assert saved["action"] == action


def test_real_correction_with_affected_dependent_requires_receipt_assessment(tools, agent):
    original = call(
        tools,
        agent.ctx,
        "research.record.save",
        operation_id=str(uuid4()),
        **json.loads(save("original")["arguments"]),
    ).data["value"]
    dependent = call(
        tools,
        agent.ctx,
        "research.record.save",
        operation_id=str(uuid4()),
        **json.loads(save("dependent", related_record_ids=[original["id"]])["arguments"]),
    ).data["value"]

    def assess(messages):
        feedback = outputs(messages)
        assert feedback["correction"]["status"] == "ok"
        affected = feedback["correction"]["data"]["feedback"]["affected_records"]
        assert any(
            item["record_id"] == dependent["id"] and item["review_reasons"] for item in affected
        )
        assert feedback["premature"]["status"] == "not_executed"
        return [finish(text="The correction is saved; the dependent interpretation needs review.")]

    client = Client(
        [save("correction", action="correct", supersedes=original["id"]), finish("premature")],
        assess,
    )
    assert "dependent interpretation needs review" in run(agent, client)["text"]
    assert len(client.requests) == 2
    assert len(persisted(tools, agent)) == 2
    saves = [item for item in agent.ctx.trace if item["result"]["tool"] == "research.record.save"]
    assert [item["arguments"]["title"] for item in saves] == ["original", "dependent", "correction"]


@pytest.mark.parametrize("code", ["action_outcome_unknown", "cancelled"])
def test_uncertain_or_stopped_save_never_reaches_prepared_finish(tools, agent, monkeypatch, code):
    """Inject the existing fatal tool boundary after a real save, before its receipt returns."""
    from grammosaic.assistant.tools.types import ToolFailure

    original_apply = agent.apply
    applied = []

    def apply(decision):
        applied.append(decision.step.kind)
        result = original_apply(decision)
        if decision.step.kind == "tool":
            raise ToolFailure(code, "Synthetic interruption before the save receipt is delivered")
        return result

    monkeypatch.setattr(agent, "apply", apply)
    client = Client([save("save"), finish("premature")])
    with pytest.raises(ToolFailure) as caught:
        run(agent, client)
    assert caught.value.code == code
    assert applied == ["tool"]
    assert len(client.requests) == 1
    assert len(persisted(tools, agent)) == 1
