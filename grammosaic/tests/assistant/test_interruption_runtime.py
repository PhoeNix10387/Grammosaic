"""Foreground questions can arrive after a provider has chosen the original turn's finish."""

# ruff: noqa: F401,F811
import json
from contextlib import asynccontextmanager

import pytest

from grammosaic.platform.codex_cli import ContinuousCodexClient
from tests.fixtures.assistant.actions import action_lab, clients, start, task
from tests.fixtures.assistant.native import response


@pytest.mark.parametrize("arrival", ["queued", "slot"])
@pytest.mark.parametrize("disposition", ["superseded", "continue"])
def test_before_first_dispatch_serves_the_latest_question_first(action_lab, arrival, disposition):
    lab = action_lab
    original = start(lab, "Count all observations in the table.")
    rid = lab.research["id"]
    new_text = "Only explain the categories." if disposition == "superseded" else "What is a group?"
    followups = []
    sent = []

    if arrival == "queued":
        followups.append(start(lab, new_text))
    else:
        slot = lab.runtime.model_slots.slot

        @asynccontextmanager
        async def delayed_slot(*args, **kwargs):
            async with slot(*args, **kwargs):
                if not followups:
                    followups.append(start(lab, new_text))
                yield

        lab.runtime.model_slots.slot = delayed_slot

    class Recorder(ContinuousCodexClient):
        metered = True

        async def respond(self, **kwargs):
            identity = self.binding.task_id
            sent.append((identity, kwargs["input"]))
            if not self.thread_id:
                self.thread_id = "isolated-" + identity
                self.binding.save(self.thread_id)
            step = {"kind": "finish", "disposition": "answer", "text": "The count is 11."}
            if identity != original["id"]:
                step.update(
                    text="Groups are language families.", interrupted_work_disposition=disposition,
                )
            return response({"step": step}), {}

        async def close(self):
            pass

    lab.runtime.client_factory = Recorder
    lab.runtime._execute(lab.owner, rid, original)
    question, = followups
    assert task(lab, question["id"])["status"] == "succeeded"
    resumed = disposition == "continue"
    assert [key for key, _ in sent] == [question["id"]] + ([original["id"]] if resumed else [])
    assert new_text in json.dumps(sent[0][1])
    assert original["question"] in json.dumps(sent[0][1])
    saved = task(lab, original["id"])
    assert saved["status"] == ("succeeded" if resumed else "stopped")
    events = lab.runtime.store.events(lab.owner, rid, original["id"])
    assert sum(e["kind"] == "model_started" for e in events) == int(resumed)
    if resumed:
        messages = sent[1][1]
        assert "resume_original_work" in json.dumps(messages)
        assert [m["content"] for m in messages if m.get("role") == "user"] == [original["question"]]


@pytest.mark.parametrize(
    ("disposition", "hosted"),
    [
        ("continue", False),
        ("superseded", False),
        ("fulfilled", True),
        ("stopped", False),
        ("continue", True),
    ],
)
def test_question_during_final_call_precedes_delivery(action_lab, disposition, hosted):
    lab = action_lab
    original = start(lab, "Describe the remaining analysis")
    followups = []
    prompts = []

    class Client:
        client = None

        async def respond(self, **kwargs):
            prompt = json.dumps(kwargs["input"], ensure_ascii=False)
            prompts.append(prompt)
            args = {"kind": "finish", "disposition": "answer"}
            if len(prompts) == 1:
                followups.extend(
                    [start(lab, "Explain the first chart"), start(lab, "Explain the second chart")]
                )
                args["text"] = "Outdated final answer"
            elif len(prompts) in (2, 3):
                index = len(prompts) - 2
                if not hosted or index == 0:
                    assert original["question"] in prompt
                assert followups[index]["question"] in prompt
                if not hosted or index == 0:
                    assert "interrupted_work" in prompt
                args.update(
                    text=f"Explanation {index + 1}",
                    interrupted_work_disposition=disposition if index else "continue",
                )
            else:
                assert len(prompts) == 4
                assert original["question"] in prompt and "resume_original_work" in prompt
                if hosted:
                    assert "Explanation 1" not in prompt and "Explanation 2" not in prompt
                    assert "evidence__sources" in {tool["name"] for tool in kwargs["tools"]}
                    assert prompt.count("reply_read") == prompt.count("question_read") == 2
                    assert "original_task_operation_receipts" in prompt
                    assert not any(
                        item.get("type") == "function_call_output" for item in kwargs["input"]
                    )
                else:
                    assert "Explanation 1" in prompt and "Explanation 2" in prompt
                args["text"] = "Resumed final answer"
            return response({"step": args}), {}

        async def close(self):
            pass

    if hosted:

        class HostedClient(Client):
            bind_research_thread = ContinuousCodexClient.bind_research_thread
            _get_thread = ContinuousCodexClient._get_thread
            open_prompt_state = ContinuousCodexClient.open_prompt_state
            save_prompt_state = ContinuousCodexClient.save_prompt_state
            release_for_interjection = ContinuousCodexClient.release_for_interjection
            refresh_after_interjection = ContinuousCodexClient.refresh_after_interjection
            restart_missing_thread = ContinuousCodexClient.restart_missing_thread

            async def respond(self, **kwargs):
                if prompts:
                    assert self.thread_id == "shared-thread"
                else:
                    self.thread_id = "shared-thread"
                    self.binding.save(self.thread_id)
                reply, metrics = await super().respond(**kwargs)
                if len(prompts) == 3:
                    # The second side question first used native search on this thread.
                    reply["web_calls"] = [{
                        "id": "lookup", "action": "search", "query": "case marking",
                        "sources": [{"url": "https://example.org/grammar", "title": "Grammar"}],
                    }]
                return reply, metrics

        lab.runtime.client_factory = HostedClient
    else:
        lab.runtime.client_factory = Client
    lab.runtime._execute(lab.owner, lab.research["id"], original)
    for row in followups:
        lab.runtime._execute(lab.owner, lab.research["id"], row)
    assert [task(lab, row["id"])["result"]["text"] for row in followups] == [
        "Explanation 1",
        "Explanation 2",
    ]
    final = task(lab, original["id"])
    if disposition == "continue":
        assert final["result"]["text"] == "Resumed final answer", final.get("error")
        assert len(prompts) == 4
    else:
        assert final["status"] == ("succeeded" if disposition == "fulfilled" else "stopped")
        assert final["work_resolution"]["by"]["task_id"] == followups[-1]["id"]
        assert len(prompts) == 3


@pytest.mark.parametrize("retired", ["continued", "fulfilled", "delivered"])
def test_old_followup_cannot_offer_to_settle_finished_or_restarted_work(action_lab, retired):
    from grammosaic.assistant.tasks.store import TaskCommand
    from tests.fixtures.workspace import op

    lab = action_lab
    store = lab.runtime.store
    original = start(lab, "Compare these two samples")
    first = start(lab, "Are the cases attested?")
    later = start(lab, "Explain the source")
    if retired == "continued":
        store.recover()
        for row in (original, later):
            resumed = store.command(
                lab.owner, lab.research["id"], "continue",
                TaskCommand(**op(expected_version=task(lab, row["id"])["version"])), row["id"],
            )
        later = resumed
    elif retired == "fulfilled":
        assert store.write(first["id"], 1, "result", {
            "disposition": "answer", "interrupted_work_disposition": "fulfilled",
            "text": "The comparison is complete.",
        }, status="succeeded")
    else:
        assert store.write(original["id"], 1, "result", {
            "disposition": "answer", "text": "The comparison is complete.",
        }, status="succeeded")
    prompts = []

    class Client:
        client = None

        async def respond(self, **kwargs):
            prompts.append(json.dumps(kwargs["tools"], ensure_ascii=False))
            return response({"step": {
                "kind": "finish", "disposition": "answer", "text": "Source explained.",
            }}), {}

        async def close(self):
            pass

    lab.runtime.client_factory = Client
    lab.runtime._execute(lab.owner, lab.research["id"], later)
    saved = task(lab, later["id"])
    assert saved["status"] == "succeeded", saved.get("error")
    assert saved["interrupted_work"] == {"task_id": original["id"], "generation": 1}
    assert prompts and all("interrupted_work_disposition" not in prompt for prompt in prompts)
    assert not saved["result"].get("interrupted_work_disposition")


@pytest.mark.parametrize("batched", [False, True])
def test_question_after_saved_tool_runs_before_next_parent_decision(
    action_lab, monkeypatch, batched
):
    from grammosaic.assistant.tasks.execution import DurableTools

    lab = action_lab
    original = start(lab, "Read the study context")
    questions = []
    replies = []
    original_call = DurableTools.call

    def call(self, ctx, name, arguments):
        result = original_call(self, ctx, name, arguments)
        if replies == ["parent"] and name == "research.context" and not questions:
            assert result.status == "ok"
            questions.append(start(lab, "Please stop after this reading"))
        return result

    monkeypatch.setattr(DurableTools, "call", call)

    class Client:
        client = None

        async def respond(self, **kwargs):
            if not replies:
                replies.append("parent")
                first = response(
                    {"step": {"kind": "tool", "name": "research.context", "arguments": {}}}
                )
                if batched:
                    first["output"] += response(
                        {
                            "step": {
                                "kind": "finish",
                                "disposition": "answer",
                                "text": "Obsolete",
                            }
                        }
                    )["output"]
                return first, {}
            replies.append("question")
            assert questions[0]["question"] in json.dumps(kwargs["input"])
            return response(
                {
                    "step": {
                        "kind": "finish",
                        "disposition": "answer",
                        "interrupted_work_disposition": "stopped",
                        "text": "Stopped after the reading.",
                    }
                }
            ), {}

        async def close(self):
            pass

    lab.runtime.client_factory = Client
    lab.runtime._execute(lab.owner, lab.research["id"], original)
    assert replies == ["parent", "question"]
    assert task(lab, questions[0]["id"])["result"]["text"] == "Stopped after the reading."
    assert task(lab, original["id"])["status"] == "stopped"


@pytest.mark.parametrize("outcome", ["failed", "stopped"])
def test_unfinished_question_returns_to_original_request_on_a_new_thread(action_lab, outcome):
    from grammosaic.assistant.tasks.store import TaskCommand
    from tests.fixtures.workspace import op

    lab = action_lab
    original = start(lab, "Count the languages in the original table.")
    sent, followups = [], []

    class HostedClient(ContinuousCodexClient):
        async def respond(self, **kwargs):
            sent.append((self.binding.task_id, self.thread_id, kwargs["input"]))
            if len(sent) == 1:
                self.thread_id = "shared"
                self.binding.save(self.thread_id)
                followups.append(start(lab, "How many are from the same source?"))
                text = "Initial answer."
            elif len(sent) == 2:
                assert self.thread_id == "shared"
                if outcome == "failed":
                    raise RuntimeError("reply lost")
                question = task(lab, followups[0]["id"])
                lab.runtime.store.command(
                    lab.owner, lab.research["id"], "stop",
                    TaskCommand(**op(expected_version=question["version"])), question["id"],
                )
                text = "Late reply to a stopped question."
            else:
                assert not self.thread_id
                self.thread_id = "fresh"
                self.binding.save(self.thread_id)
                text = "Complete answer from the original table."
            return response({"step": {
                "kind": "finish", "disposition": "answer", "text": text,
            }}), {}

        async def close(self):
            pass

    lab.runtime.client_factory = HostedClient
    lab.runtime._execute(lab.owner, lab.research["id"], original)
    assert [s[:2] for s in sent] == [
        (original["id"], None), (followups[0]["id"], "shared"), (original["id"], None),
    ]
    messages = sent[-1][2]
    assert [m["content"] for m in messages if m.get("role") == "user"] == [original["question"]]
    assert "research_context" in json.dumps(messages)
    assert "original_task_operation_receipts" in json.dumps(messages)
    assert "Late reply" not in json.dumps(messages)
    assert task(lab, followups[0]["id"])["status"] == outcome
    assert task(lab, original["id"])["result"]["text"] == "Complete answer from the original table."


def test_question_in_flight_discards_operation_but_keeps_original_scope(action_lab):
    """A local question can pre-empt tool dispatch without converting work into a lookup."""
    lab = action_lab
    parent = start(lab, "列出不同条目的语言名称和语序，存成表。")
    prompts = []
    original = dict(mode="research", target="语序差异", products=["table"], forbid=["external"])

    class Client:
        client = None

        async def respond(self, **kwargs):
            prompts.append(json.dumps(kwargs["input"], ensure_ascii=False))
            if len(prompts) == 1:
                start(lab, "插一句，OV 是什么意思？表格照常做。")
                decision = response({"step": {
                    "kind": "tool", "name": "code.execute", "arguments": {},
                }})
                return {**decision, "request_scope": original}, {}
            if len(prompts) == 2:
                return response({"step": {
                    "kind": "finish", "disposition": "answer",
                    "text": "宾语在动词之前。", "interrupted_work_disposition": "continue",
                }}), {}
            assert len(prompts) == 3
            return response({"step": {
                "kind": "finish", "disposition": "answer", "text": "我会接着核对原表。",
            }}), {}

        async def close(self):
            pass

    lab.runtime.client_factory = Client
    rid = lab.research["id"]
    lab.runtime._execute(lab.owner, rid, parent)
    assert task(lab, parent["id"])["status"] == "succeeded"
    assert len(prompts) == 3
    assert "语序差异" in prompts[1]
    assert "operation_scope" in prompts[2] and "语序差异" in prompts[2]
    events = lab.runtime.store.events(lab.owner, rid, parent["id"])
    started = [e["data"]["tool"] for e in events if e["kind"] == "tool_started"]
    assert "code.execute" not in started
    assert [e["data"] for e in events if e["kind"] == "request_scope"] == [original]
