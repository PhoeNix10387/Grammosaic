"""A reason accompanies an operation. A correction points at one earlier stage answer."""

from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskStore
from grammosaic.research.workbench.state import CreateResearch
from tests.fixtures.assistant.native import response
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def new_task(store, service):
    study = service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    row = store.command("alice", study["id"], "start", StartTask(
        operation_id=str(uuid4()), expected_version=study["version"], question="这是几种语言？",
    ))
    return study["id"], row


def test_draft_rides_the_first_operation_and_does_not_recur_on_follow_up(tools):
    requests = []

    class Client:
        async def respond(self, **kwargs):
            requests.append((kwargs["name"], kwargs.get("draft_title", False)))
            if len(requests) == 1:
                read = {"kind": "tool", "name": "research.context", "arguments": {}}
                return {**response({"step": read}), "research_title": "比较样本中的语言数量"}, {}
            return response({"step": {"kind": "finish", "disposition": "answer",
                                      "text": "当前还没有指定一组语言。"}}), {}

        async def close(self):
            pass

    runtime = AssistantRuntime(tools.service, tools.config, Client)
    try:
        rid, task = new_task(runtime.store, tools.service)
        runtime._execute("alice", rid, task)
        named = tools.service.get("alice", rid)
        assert named["title"] == "比较样本中的语言数量"
        follow = runtime.store.command("alice", rid, "start", StartTask(
            operation_id=str(uuid4()), expected_version=named["version"], question="为什么？",
        ))
        runtime._execute("alice", rid, follow)
        assert requests == [
            ("research_opening", True), ("research_step", False), ("research_opening", False),
        ]
        assert tools.service.get("alice", rid)["title"] == named["title"]
    finally:
        runtime.close()


def test_revised_answer_is_linked_without_a_progress_call_or_rewriting_the_stage(tools):
    initial = "我会核对语言清单。"
    because = "同一语言多次出现，需要合并重复项。"
    stage = "初步数到五个条目。"
    corrected = "只有四种语言，原来按条目计数重复了一次。"
    read = {"kind": "tool", "name": "research.context", "arguments": {}}
    steps = [
        (initial, read), (initial, read),
        ("忽略无操作的意图", {"kind": "finish", "disposition": "continue", "text": stage}),
        (because, read),
        (None, {"kind": "finish", "disposition": "answer", "text": corrected,
                "stage_revision": {"quote": "五个条目", "reason": because}}),
    ]
    calls = []

    class Client:
        async def respond(self, **kwargs):
            intent, step = steps[len(calls)]
            finish = next(t for t in kwargs["tools"] if t["name"] == "finish")
            calls.append("stage_revision" in finish["parameters"]["properties"])
            return {**response({"step": step}), "work_intent": intent}, {}

        async def close(self):
            pass

    runtime = AssistantRuntime(tools.service, tools.config, Client)
    try:
        rid, task = new_task(runtime.store, tools.service)
        runtime._execute("alice", rid, task)
        events = runtime.store.events("alice", rid, task["id"])
        assert calls == [False, False, False, True, True]
        assert [e["data"] for e in events if e["kind"] == "work_intent"] == [
            {"text": initial}, {"text": because, "scope": "step"},
        ]
        [original] = [e for e in events if e["kind"] == "progress"
                      and e["data"].get("disposition") == "continue"]
        assert original["data"] == {"disposition": "continue", "text": stage}
        [delivery] = [e["data"] for e in events if e["kind"] == "result"]
        assert delivery["text"] == corrected
        assert delivery["stage_revision"] == {"event_id": original["id"], "reason": because}
    finally:
        runtime.close()


@pytest.mark.parametrize("quote", ["两个", "其他研究", "载入中", "  "])
def test_uncertain_stage_reference_leaves_the_correction_in_prose(tools, quote):
    store = TaskStore(tools.service, tools.config)
    rid, task = new_task(store, tools.service)
    _, other = new_task(store, tools.service)
    assert store.write(other["id"], 1, "progress", {"disposition": "continue", "text": "其他研究"})
    assert store.write(task["id"], 1, "progress", {"text": "载入中"})
    for text in ("两个社会", "两个语系"):
        assert store.write(task["id"], 1, "progress", {"disposition": "continue", "text": text})
    assert store.write(task["id"], 1, "progress", {
        "disposition": "continue", "text": "目前只见一个社会。",
        "stage_revision": {"quote": quote, "reason": "合并重复条目。"},
    })
    current = store.events("alice", rid, task["id"])[-1]
    assert current["data"] == {"disposition": "continue", "text": "目前只见一个社会。"}


def test_revision_tracks_a_distinct_stage_but_never_crosses_a_new_message(tools):
    store = TaskStore(tools.service, tools.config)
    rid, task = new_task(store, tools.service)
    tid = task["id"]
    stage = {"disposition": "continue", "text": "目前看到两个社会。"}
    assert store.write(tid, 1, "progress", stage)
    original = store.events("alice", rid, tid)[-1]
    revision = {"quote": "两个社会", "reason": "两处写法指同一个社会。"}
    assert store.write(tid, 1, "progress", {
        **stage, "text": "确认是同一个社会。", "stage_revision": revision,
    })
    second = store.events("alice", rid, tid)[-1]
    assert second["data"]["stage_revision"] == {
        "event_id": original["id"], "reason": revision["reason"],
    }
    assert store.write(tid, 1, "result", {"text": "是否要扩大范围？"}, status="waiting_for_input")
    resumed = store.command(
        "alice", rid, "reply",
        TaskCommand(
            operation_id=str(uuid4()), expected_version=store.get("alice", rid, tid)["version"],
            reply="限于西部。",
        ),
        tid,
    )
    assert store.write(tid, resumed["generation"], "result", {
        "disposition": "answer", "text": "西部没有这样的配对。",
    }, status="succeeded", stage_revision=revision)
    final = store.events("alice", rid, tid)[-1]
    assert "stage_revision" not in final["data"]
