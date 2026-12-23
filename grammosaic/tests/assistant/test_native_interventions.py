"""Change requests meet precise execution boundaries, without timers."""

import json
from uuid import uuid4

import pytest

from grammosaic.platform.codex_cli import ContinuousCodexClient
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import clients as clients
from tests.fixtures.assistant.actions import start, task


@pytest.mark.parametrize("at", ["first_read", "feedback", "second_dispatch", "delivery"])
def test_committed_question_owns_next_action_and_late_reply_is_never_saved(
    action_lab,
    monkeypatch,
    at,
):
    lab = action_lab
    runtime = lab.runtime
    runtime.config = lab.config.model_copy(update={"cli_tool_exchange": "native"})
    original = start(lab, "Compare the two samples")
    queued = []
    thread = str(uuid4())
    logged, calls = [], []
    write = runtime.store.write

    def ask():
        if not queued:
            queued.append(start(lab, "Only give the restricted count"))

    def commit(task_id, generation, kind, data, **kwargs):
        source = task_id == original["id"]
        if source and (
            (
                kind == "tool_completed"
                and data.get("tool") == "research.history"
                and at == "first_read"
            )
            or (kind == "native_feedback" and at == "feedback")
            or (kind == "tool_started" and at == "second_dispatch" and len(calls) == 1)
            or (kind == "result" and at == "delivery")
        ):
            ask()
        saved = write(task_id, generation, kind, data, **kwargs)
        if saved:
            logged.append((source, kind, data))
            if source and kind == "tool_started" and data.get("tool") != "research.context":
                calls.append(data["tool"])
        return saved

    monkeypatch.setattr(runtime.store, "write", commit)

    async def run(client, prompt, schema, timeout, *, native):
        owner = client.binding.task_id
        receipt = {"codex_thread_id": thread, "codex_turn_id": owner}
        if owner != original["id"]:
            assert owner == queued[0]["id"] and client.thread_id == thread
            assert "Only give the restricted count" in prompt
            return {
                "text": "",
                "calls": [
                    {
                        "name": "finish",
                        "arguments": json.dumps(
                            {
                                "disposition": "answer",
                                "text": "Restricted answer",
                                "interrupted_work_disposition": "superseded",
                            }
                        ),
                    }
                ],
            }, receipt
        for index in range(2):
            feedback = await native.invoke(
                {
                    "callId": f"r{index}",
                    "threadId": thread,
                    "turnId": owner,
                    "arguments": {
                        "calls": [
                            {
                                "name": "research__history",
                                "arguments": {"limit": index + 1},
                            }
                        ]
                    },
                },
                receipt,
                [],
            )
            if feedback is None:
                return {}, {**receipt, "codex_interrupted": True}
            assert feedback["results"][0]["status"] == "ok"
        return {"text": "Obsolete answer", "calls": []}, receipt

    monkeypatch.setattr(ContinuousCodexClient, "_run", run)

    def make_client():
        client = ContinuousCodexClient()
        client.executable = "isolated"
        return client

    runtime.client_factory = make_client
    runtime._execute(lab.owner, lab.research["id"], original)
    saved = task(lab, original["id"])
    assert len(queued) == 1, (saved.get("error"), [(k, d.get("code")) for _, k, d in logged])
    assert saved["status"] == "stopped" and saved["work_resolution"]["disposition"] == "superseded"
    assert task(lab, queued[0]["id"])["result"]["text"] == "Restricted answer"
    assert not any(old and k == "result" for old, k, _ in logged)
    assert calls == ["research.history"] * (2 if at == "delivery" else 1)
    assert (
        sum(old and k == "native_feedback" for old, k, _ in logged)
        == {
            "first_read": 0,
            "feedback": 0,
            "second_dispatch": 1,
            "delivery": 2,
        }[at]
    )
    assert sum(old and k == "model_completed" for old, k, _ in logged) == 1
