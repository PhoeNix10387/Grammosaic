"""Current shared direction and guidance survive frozen tasks and local follow-ups."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from grammosaic.app.research.action_contracts import ActionContext, UserChoice
from grammosaic.app.research.actions import ResearchActionService
from grammosaic.app.research.contracts import CreateResearch
from grammosaic.app.storage import EventRow, ResearchRecord, TaskRow
from grammosaic.assistant.tasks.context import research_content
from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.store import StartTask, TaskCommand
from grammosaic.assistant.tools.types import Invocation
from grammosaic.assistant.workflows.delivery import Report
from grammosaic.errors import ConflictError
from grammosaic.research.choices import SaveRequirement
from grammosaic.research.objects import SaveResearchGoal
from tests.fixtures.assistant.native import current_frame
from tests.fixtures.assistant.native import response as native_response
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def operation(**kwargs):
    return {"operation_id": str(uuid4()), **kwargs}


def setup_task(tools, *, origin="user", question="先寻找材料并继续研究"):
    research = tools.service.command(
        "alice", "create", CreateResearch(**operation(question="亲属与领属表达"))
    )
    runtime = AssistantRuntime(tools.service, tools.config)
    task = runtime.store.command(
        "alice",
        research["id"],
        "start",
        StartTask(
            **operation(expected_version=research["version"], question=question, origin=origin)
        ),
    )
    ctx = Invocation("alice", research["id"], task["input"], task_id=task["id"], task_generation=1)
    return research, runtime, task, ctx


@pytest.mark.parametrize("retry", [False, True])
def test_explicit_initial_request_binds_its_real_source_only_after_the_start_tool(tools, retry):
    authorization = "请自行推进研究，直到能交付报告。"
    request = f"我想研究亲属组织与领属表达的关系。{authorization}"
    research, runtime, task, ctx = setup_task(tools, origin="initial_question", question=request)
    try:
        assert tools.service.get("alice", research["id"])["delegations"] == []
        assert not task.get("delegation_id")
        if retry:
            assert runtime.store.write(
                task["id"], 1, "error", {"message": "Synthetic connection failure"}, status="failed"
            )
            failed = runtime.store.get("alice", research["id"], task["id"])
            task = runtime.store.command(
                "alice",
                research["id"],
                "continue",
                TaskCommand(**operation(expected_version=failed["version"])),
                task["id"],
            )
            ctx.task_generation = task["generation"]
            assert not task.get("delegation_id")
        assert runtime.store.write(task["id"], task["generation"], "started", {}, status="running")
        rejected = tools.call(
            ctx,
            "workspace.delegation.start",
            operation(authorization_excerpt="助手编写的授权"),
        )
        assert rejected.status == "error" and rejected.error.code == "invalid_authorization"
        assert tools.service.get("alice", research["id"])["delegations"] == []
        started = tools.call(
            ctx,
            "workspace.delegation.start",
            operation(request="助手归纳出的目标", authorization_excerpt=authorization),
        )
        assert started.status == "ok", started
        current = started.data["value"]
        delegation = current["delegations"][0]
        assert delegation["request"] == request
        assert delegation["plan"] is None
        assert delegation["origin"] == "user_action"
        assert delegation["deliverable"] == "research"
        assert delegation["source_task_id"] == task["id"]
        assert delegation["task_id"] == task["id"]
        with runtime.store.database.session() as session:
            saved = session.get(TaskRow, task["id"])
            assert saved.payload["delegation_id"] == delegation["id"]
            event = session.get(EventRow, delegation["message_event_id"])
            assert event.task_id == task["id"]
            assert event.generation == 1
            assert event.payload["data"]["source"] == "initial_question"
            assert event.payload["data"]["text"] == delegation["request"]
        runtime.store.command(
            "alice",
            research["id"],
            "start",
            StartTask(**operation(expected_version=current["version"], question="目前进度如何？")),
        )
        assert tools.service.get("alice", research["id"])["delegations"] == [delegation]
    finally:
        runtime.close()


@pytest.mark.parametrize("action", ["reply", "continue"])
@pytest.mark.parametrize("change", ["stopped", "completed", "successor"])
def test_ordinary_research_rejects_late_resume_of_finished_or_replaced_task(tools, action, change):
    research, runtime, task, ctx = setup_task(tools, question="请自行推进研究，直到能交付报告。")
    try:
        assert runtime.store.write(task["id"], 1, "started", {}, status="running")
        started = tools.call(
            ctx,
            "workspace.delegation.start",
            operation(authorization_excerpt=task["question"]),
        )
        assert started.status == "ok", started
        runtime.store.write(
            task["id"],
            1,
            "result",
            {"status": "needs_clarification", "question": "范围是否限于独立结构？"},
            status="waiting_for_input",
        )
        waiting = runtime.store.get("alice", research["id"], task["id"])
        with runtime.store.database.session() as session:
            record = session.get(ResearchRecord, research["id"])
            delegation = record.payload["delegations"][0]
            changed = (
                {**delegation, "task_id": "successor-task"}
                if change == "successor"
                else {**delegation, "status": change}
            )
            record.payload = {**record.payload, "delegations": [changed]}
            session.commit()
        with pytest.raises(ConflictError, match="不能重开旧任务"):
            runtime.store.command(
                "alice",
                research["id"],
                action,
                TaskCommand(**operation(expected_version=waiting["version"], reply="继续原研究")),
                task["id"],
            )
        unchanged = runtime.store.get("alice", research["id"], task["id"])
        assert unchanged["generation"] == waiting["generation"]
        assert unchanged["status"] == "waiting_for_input"
        with runtime.store.database.session() as session:
            replies = session.scalars(select(EventRow).where(EventRow.task_id == task["id"]))
            assert not any(event.payload["data"].get("text") == "继续原研究" for event in replies)
        assert tools.service.get("alice", research["id"])["delegations"] == [changed]
    finally:
        runtime.close()


def test_assistant_writes_and_history_read_use_shared_state(tools):
    research, runtime, task, ctx = setup_task(tools)
    runtime.store.write(task["id"], 1, "progress", {"text": "读取共同方向"}, status="running")
    try:
        saved = tools.call(
            ctx,
            "workspace.goal.save",
            operation(expected_version=research["version"], text="居住组织与领属表达的关联"),
        )
        assert saved.status == "ok", saved
        current = tools.service.get("alice", research["id"])
        assert current["question"] == saved.data["value"]["question"]
        assert current["goal_origin"]["actor"] == "assistant"
        assert task["input"]["question"] == "亲属与领属表达"
        created = tools.call(ctx, "workspace.requirement.save", operation(text="先检查定义"))
        assert created.status == "ok", created
        requirement = created.data["value"]["requirements"][0]
        revised = tools.call(
            ctx,
            "workspace.requirement.save",
            operation(
                requirement_id=requirement["id"],
                expected_version=requirement["version"],
                text="先比较两个来源的定义",
                targets=[],
            ),
        )
        assert revised.status == "ok", revised
        now = tools.call(ctx, "research.context", {})
        assert now.data["value"]["research"]["question"] == current["question"]
        active = now.data["value"]["research"]["requirements"]
        assert active[0]["text"] == "先比较两个来源的定义"
        assert "history" not in active[0]
        withdrawn = tools.call(
            ctx,
            "workspace.requirement.remove",
            operation(requirement_id=requirement["id"], expected_version=active[0]["version"]),
        )
        assert withdrawn.status == "ok", withdrawn
        refreshed = tools.call(ctx, "research.context", {})
        assert refreshed.data["value"]["research"]["requirements"] == []
        history = tools.call(
            ctx, "workspace.requirement.read", {"requirement_id": requirement["id"]}
        )
        assert history.status == "ok", history
        assert history.data["value"]["status"] == "withdrawn"
        assert history.data["value"]["history"][0]["text"] == "先检查定义"
        tools.service.relationships = SimpleNamespace(plans=lambda *args, **kwargs: [])
        assert tools.call(ctx, "workspace.read", {}).data["value"]["requirements"] == []
    finally:
        runtime.close()


def test_projection_keeps_exact_target_and_source_without_historical_guidance():
    target = {"kind": "material", "id": "material-one"}
    origin = {"actor": "assistant", "task_id": "task", "message_event_id": None}
    state = {
        "requirements": [
            {
                "id": "scoped",
                "text": "仅这份材料",
                "status": "active",
                "targets": [target],
                "origin": origin,
                "history": [{"text": "旧意见"}],
            },
            {
                "id": "global",
                "text": "全局指导",
                "status": "active",
                "targets": [],
                "origin": origin,
            },
            {"id": "withdrawn", "text": "不再采用", "status": "withdrawn", "targets": []},
        ]
    }
    for requirement in state["requirements"]:
        requirement["version"] = 1
    current = research_content(state)["requirements"]
    assert [item["id"] for item in current] == ["scoped", "global"]
    assert current[0]["targets"] == [target]
    assert current[0]["origin"] == origin
    assert current[1]["targets"] == []
    assert "history" not in current[0]


class Client:
    client = None

    def __init__(self, outputs, on_first=None):
        self.outputs, self.on_first, self.calls = iter(outputs), on_first, []

    async def respond(self, **kwargs):
        self.calls.append(kwargs)
        if len(self.calls) == 1 and self.on_first:
            self.on_first()
        return {"output": next(self.outputs)}, {"source": "synthetic_native_response"}

    async def close(self):
        pass


def answer(text):
    return [
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}
    ]


def test_initial_interest_reads_current_research_and_ends_with_an_answer(tools, monkeypatch):
    research, runtime, task, _ = setup_task(
        tools, origin="initial_question", question="亲属组织与领属表达有什么关系？"
    )
    research_id = research["id"]
    text = "目前还没有确定研究材料。可以先核对亲属组织和领属表达的定义与编码。"
    client = Client(
        [
            native_response(
                {"step": {"kind": "tool", "name": "research.context", "arguments": {}}}
            )["output"],
            answer(text),
        ]
    )
    runtime.client_factory = lambda: client
    submitted = []
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args))
    try:
        runtime._execute("alice", research_id, task)
        result = runtime.store.get("alice", research_id, task["id"])
        assert result["status"] == "succeeded", result
        assert result["result"]["disposition"] == "answer"
        assert result["result"]["text"] == text
        receipts = runtime.store.artifacts("alice", research_id, task["id"])
        reading = next(value for value in receipts.values() if value["tool"] == "research.context")
        assert reading["status"] == "ok"
        assert reading["data"]["value"]["research"]["materials"] == []
        assert tools.service.get("alice", research_id)["delegations"] == []
        assert not submitted
        assert len(runtime.store.list("alice", research_id)) == 1
    finally:
        runtime.close()


def test_worker_and_next_native_round_read_current_direction(tools):
    research, runtime, task, _ = setup_task(tools)
    owner, rid = "alice", research["id"]
    tools.service.save_goal(
        owner,
        rid,
        SaveResearchGoal(
            **operation(expected_version=research["version"], text="入队后修正的目标")
        ),
    )
    tools.service.save_requirement(owner, rid, SaveRequirement(**operation(text="最新有效指导")))

    def update():
        current = tools.service.get(owner, rid)
        tools.service.save_goal(
            owner,
            rid,
            SaveResearchGoal(**operation(expected_version=current["version"], text="下一轮目标")),
        )
        req = current["requirements"][0]
        tools.service.save_requirement(
            owner,
            rid,
            SaveRequirement(
                **operation(
                    requirement_id=req["id"], expected_version=req["version"], text="下一轮专业指导"
                )
            ),
        )

    client = Client(
        [
            [
                {
                    "type": "function_call",
                    "name": "research__context",
                    "arguments": "{}",
                    "call_id": "read",
                }
            ],
            answer("已读到最新共同方向。"),
        ],
        update,
    )
    runtime.client_factory = lambda: client
    try:
        runtime._execute(owner, rid, task)
        result = runtime.store.get(owner, rid, task["id"])
        assert result["status"] == "succeeded", result
        frames = [current_frame(call["input"]) for call in client.calls]
        assert frames[0]["research_state"]["question"] == "入队后修正的目标"
        assert frames[1]["research_state"]["question"] == "下一轮目标"
        for frame, expected in zip(frames, ["最新有效指导", "下一轮专业指导"], strict=True):
            requirement = frame["research_state"]["requirements"][0]
            record = next(
                entry
                for entry in frame["research_memory"]["entries"]
                if entry["id"] == requirement["record_id"]
            )
            assert record["summary"] == expected
        assert frames[1]["research_state"]["goal_origin"]["actor"] == "user"
        assert runtime.store.get(owner, rid, task["id"])["input"]["question"] == "亲属与领属表达"
    finally:
        runtime.close()


def test_local_followup_and_normal_answer_keep_original_unplanned_delegation(tools, monkeypatch):
    request = "请自行寻找材料并推进研究，完成后交付研究报告。"
    research, runtime, task, ctx = setup_task(tools, question=request)
    tools.service.actions = ResearchActionService(tools.service, None, runtime)
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    runtime.store.write(task["id"], 1, "progress", {"text": "开始研究"}, status="running")
    try:
        started = tools.call(
            ctx,
            "workspace.delegation.start",
            operation(request="助手生成的归纳", authorization_excerpt=request),
        )
        assert started.status == "ok", started
        delegation = started.data["value"]["delegations"][0]
        assert delegation["request"] == request
        assert delegation["plan"] is None
        task = runtime.store.get("alice", research["id"], task["id"])
        client = Client(
            [
                native_response({"step": {"kind": "tools", "names": ["research.ask"]}})["output"],
                [
                    {
                        "type": "function_call",
                        "name": "research__ask",
                        "arguments": json.dumps(
                            {
                                "question": "是否仅看独立领属结构？",
                                "gaps": ["确认研究概念"],
                                "options": [],
                                "evidence_refs": [],
                            }
                        ),
                        "call_id": "clarify",
                    }
                ],
                native_response(
                    {
                        "step": {
                            "kind": "finish",
                            "disposition": "wait_researcher",
                            "report": Report(
                                text="独立领属结构范围待确认。", gaps=["确认研究概念"]
                            ).model_dump(),
                        }
                    }
                )["output"],
                native_response(
                    {
                        "step": {
                            "kind": "finish",
                            "disposition": "answer",
                            "text": "已按独立领属结构接续。",
                        }
                    }
                )["output"],
            ]
        )
        runtime.client_factory = lambda: client
        runtime._execute("alice", research["id"], task)
        waiting = runtime.store.get("alice", research["id"], task["id"])
        assert waiting["status"] == "waiting_for_input", waiting.get("error")
        questions = tools.service.actions.state(
            "alice", research["id"], ActionContext(task_id=task["id"], generation=1)
        )["questions"]
        assert len(questions) == 1
        replied = tools.service.actions.reply_user(
            "alice",
            research["id"],
            UserChoice(
                **operation(
                    question_id=questions[0]["id"],
                    outcome="free_text",
                    text="是，只看独立领属结构。",
                )
            ),
        )
        reply = runtime.store.get("alice", research["id"], replied["continuation_task_id"])
        runtime._execute("alice", research["id"], reply)
        assert runtime.store.get("alice", research["id"], reply["id"])["status"] == "succeeded"
        final = tools.service.get("alice", research["id"])["delegations"][0]
        assert final["id"] == delegation["id"]
        assert final["request"] == delegation["request"]
        assert final["status"] == "active"
        assert final["plan"] is None
        frame = current_frame(client.calls[-1]["input"])
        assert frame["delegation"]["id"] == delegation["id"]
    finally:
        runtime.close()
