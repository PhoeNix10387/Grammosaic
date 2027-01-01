"""Exercise a paid review inside an outstanding native CLI callback, with inert transports."""

import asyncio
import json
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.usage import ResearchUsage
from grammosaic.platform.codex_cli import CodexClient, ContinuousCodexClient
from grammosaic.storage.workspace import TaskThreadRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import start, task
from tests.fixtures.knowledge import upload
from tests.fixtures.workspace import clients as clients


def _receipt(thread, tokens):
    return {
        "codex_thread_id": thread, "codex_turn_id": str(uuid4()), "codex_resumed": False,
        "codex_thread_usage": {
            "input_tokens": tokens, "cached_input_tokens": 8, "output_tokens": 2,
        },
    }


@pytest.mark.parametrize("interrupt", [False, True])
def test_native_callback_waits_for_separately_metered_review(action_lab, monkeypatch, interrupt):
    lab = action_lab
    runtime = lab.runtime
    runtime.config = lab.config.model_copy(update={"cli_tool_exchange": "native"})
    study = lab.research["id"]
    table = upload(lab, "code,n\nA,4\nB,private-sibling\n", "parent-only.csv")
    row = start(lab, "Check the coding of A independently. My private guess is 9.")
    address = lab.owner, study, row["id"]
    parent_thread, reviewer_thread = str(uuid4()), str(uuid4())
    callbacks, feedback, reviews, closed, questions = [], [], [], [], []
    assessment = {
        "kind": "assessment", "support": [{"sources": ["S1"], "text": "A is coded 4."}],
        "counterexamples": [], "undetermined": [], "limitations": [],
    }

    class Reviewer:
        metered = True
        activity_source = "surrogate"

        async def respond(self, **kwargs):
            reviews.append(kwargs)
            [native] = callbacks
            assert native.pending is not None and not native.pending.done()
            assert native.logged.slots is runtime.model_slots
            assert native.logged.client.thread_id == parent_thread
            if interrupt:
                questions.append(start(lab, "Stop the review and only acknowledge."))
            text = json.dumps({"review": assessment})
            response = {
                "status": "completed", "model": "controlled",
                "output": [{
                    "type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": text}],
                }],
            }
            return response, _receipt(reviewer_thread, 23)

        async def close(self):
            closed.append(self)

    async def parent(client, prompt, schema, timeout, *, native):
        if questions:
            assert client.binding.task_id == questions[0]["id"]
            assert client.thread_id == parent_thread
            assert "A is coded 4." not in prompt
            answer = {
                "disposition": "answer", "text": "Stopped.",
                "interrupted_work_disposition": "superseded",
            }
            return {
                "text": "", "calls": [{"name": "finish", "arguments": json.dumps(answer)}],
            }, {**_receipt(parent_thread, 47), "codex_resumed": True}
        callbacks.append(native)
        assert "private guess" in prompt
        assert "research__review" not in {item.get("name") for item in native.tools}
        receipt = _receipt(parent_thread, 37)
        receipt["codex_feedback_ids"] = []

        async def call(name, arguments, **extra):
            callback = str(uuid4())
            result = await asyncio.wait_for(native.invoke({
                "callId": callback, "threadId": parent_thread, "turnId": receipt["codex_turn_id"],
                "arguments": {"calls": [{"name": name, "arguments": arguments}], **extra},
            }, receipt, []), timeout=10)
            if result is None:
                return None
            receipt["codex_feedback_ids"].append(callback)
            [value] = result["results"]
            feedback.append(value)
            return value

        await call(
            "tools", {"names": ["research.files", "research.review"]},
            request_scope={"mode": "read", "target": "Read code", "products": [], "forbid": []},
        )
        assert "research__review" in {item.get("name") for item in native.tools}
        source = await call("research__files", {"file_id": table["id"]})
        review = await call("research__review", {
            "mode": "independent", "question": "How is A coded?", "conditions": "Read column n.",
            "sources": [{"result_ref": source["result_ref"] + "#/data/value/rows/0"}],
        })
        if review is None:
            return {}, {**receipt, "codex_interrupted": True}
        return {"text": "The selected row says 4.", "calls": []}, receipt

    async def unexpected(*args, **kwargs):
        pytest.fail("Unexpected live CLI dispatch")

    def make_client():
        client = ContinuousCodexClient()
        client.executable = "unused"
        return client

    monkeypatch.setattr(CodexClient, "_run", unexpected)
    monkeypatch.setattr(ContinuousCodexClient, "_run", parent)
    runtime.client_factory = make_client
    runtime.review_client_factory = Reviewer
    runtime._execute(lab.owner, study, row)

    result = task(lab, row["id"])
    events = runtime.store.events(*address)
    assert result["status"] == ("stopped" if interrupt else "succeeded"), (
        result["error"], feedback, events[-1],
    )
    assert len(callbacks) == len(reviews) == len(closed) == 1, feedback
    [request] = reviews
    assert request["name"] == "research_review" and request["tools"] is None
    assert not {"native", "image_inputs", "draft_title"}.intersection(request)
    [reading] = json.loads(request["input"][1]["content"])["readings"]
    assert reading["text"].splitlines() == ["code,n", "A,4"]
    for marker in ("private guess", "parent-only", "private-sibling", parent_thread, table["id"]):
        assert marker not in str(request["input"])
    parent_start, review_start = [e for e in events if e["kind"] == "model_started"]
    review_end, parent_end = [e for e in events if e["kind"] == "model_completed"]
    assert parent_start["data"]["call_id"] == parent_end["data"]["call_id"]
    assert review_start["data"]["call_id"] == review_end["data"]["call_id"]
    assert review_start["data"]["call_id"] != parent_start["data"]["call_id"]
    assert review_start["data"]["review_id"] == review_end["data"]["review_id"]
    assert review_start["id"] < review_end["id"] < parent_end["id"]
    if interrupt:
        assert task(lab, questions[0]["id"])["result"]["text"] == "Stopped."
        assert not result["result"] and len(feedback) == 2
        assert not any(
            e["kind"] == "tool_completed" and e["data"]["tool"] == "research.review"
            for e in events
        )
        assert ResearchUsage(runtime.store.database).total(study) == (70, False)
        return
    assert result["result"]["text"] == "The selected row says 4."
    value = feedback[-1]["data"]["value"]
    assert value["assessment"] == assessment
    assert "review_id" not in value and "model_calls" not in value
    saved = next(
        item["data"]["value"] for item in runtime.store.artifacts(*address).values()
        if item["tool"] == "research.review"
    )
    assert saved["assessment"] == value["assessment"]
    assert review_start["data"]["review_id"] == saved["review_id"]
    assert saved["model_calls"] == [review_start["data"]["call_id"]]
    assert ResearchUsage(runtime.store.database).total(study) == (60, False)
    with runtime.store.database.session() as session:
        assert session.get(TaskThreadRow, row["id"]).thread_id == parent_thread
