"""Actual SQLite turns and owned evidence, with deterministic native responses."""

import json
from copy import deepcopy
from uuid import uuid4

import pytest
from sqlalchemy import select

from grammosaic.app.storage import EventRow, ResearchRecord, TaskRow
from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.session import (
    HistoryRead,
    SessionPrompt,
    read_history,
    recent_history,
    saved_evidence,
)
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.types import Invocation
from grammosaic.errors import NotFoundError
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.native import response as native_response
from tests.fixtures.assistant.tools import create, start
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401
from tests.fixtures.autoresearch import outstanding as outstanding  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401


class Responses:
    client = None

    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    async def respond(self, **kwargs):
        self.calls.append(kwargs)
        value = self.responses.pop(0)
        return native_response(value), {"source": "synthetic_native_response"}

    async def close(self):
        pass


@pytest.mark.parametrize("delegated", [False, True], ids=["bounded", "delegated"])
def test_published_question_allows_reads_then_preserves_delivery_and_original_continuation(
    tools, monkeypatch, delegated
):
    from grammosaic.app.research.action_contracts import ActionContext, UserChoice
    from grammosaic.app.research.actions import ResearchActionService
    from grammosaic.assistant.workflows.runner import Report

    research = create(tools)
    model = Responses(
        [
            {"step": {"kind": "tools", "names": ["research.ask", "research.history"]}},
            {
                "step": {
                    "kind": "tool",
                    "name": "research.ask",
                    "arguments": {
                        "question": "是否只指独立人称代词？",
                        "evidence_refs": [],
                        "visual": None,
                        "gaps": ["需限定研究概念"],
                        "options": [
                            {
                                "id": "independent",
                                "label": "独立人称代词",
                                "reason": "限定本次研究概念",
                                "evidence_refs": [],
                                "recommended_reason": None,
                                "gaps": ["专家尚未限定"],
                                "consequence": "后续仅阅读独立人称代词的定义",
                                "action": "read",
                            }
                        ],
                    },
                }
            },
            {
                "step": {
                    "kind": "tool",
                    "name": "research.history",
                    "arguments": {},
                }
            },
            {
                "step": {
                    "kind": "finish",
                    "disposition": "wait_researcher",
                    "text": "已读取研究历史；概念范围仍待研究者回答。",
                    "report": Report(
                        gaps=["独立代词的范围待专家回答"],
                    ).model_dump(),
                }
            },
            {"step": {"kind": "finish", "disposition": "answer", "text": "范围已明确为独立代词。"}},
            {"step": {"kind": "answer", "text": "上次限定为独立代词。"}},
        ]
    )
    runtime = AssistantRuntime(tools.service, tools.config, lambda: model)
    actions = ResearchActionService(tools.service, None, runtime)
    tools.service.actions = actions
    queued = []
    monkeypatch.setattr(runtime, "submit", lambda *args: queued.append(args[-1]))
    try:
        request = (
            f"{research['question']} 请自行推进这项研究，直到能交付报告。"
            if delegated
            else "请帮我判断代词包含式这个概念是否应限于独立人称代词。"
        )
        first = runtime.store.command(
            "alice",
            research["id"],
            "start",
            StartTask(
                operation_id=str(uuid4()),
                expected_version=research["version"],
                question=request,
            ),
        )
        if delegated:
            assert runtime.store.write(
                first["id"], first["generation"], "started", {}, status="running"
            )
            ctx = Invocation(
                "alice",
                research["id"],
                first["input"],
                task_id=first["id"],
                task_generation=first["generation"],
            )
            started = tools.call(
                ctx,
                "workspace.delegation.start",
                {"operation_id": str(uuid4()), "authorization_excerpt": request},
            )
            assert started.status == "ok", started
            first = runtime.store.get("alice", research["id"], first["id"])
        assert bool(first.get("delegation_id")) is delegated
        runtime._execute("alice", research["id"], first)
        waiting = runtime.store.get("alice", research["id"], first["id"])
        assert waiting["status"] == "waiting_for_input", runtime.store.artifacts(
            "alice", research["id"], first["id"]
        )
        assert waiting["result"]["text"].startswith("已读取研究历史")
        assert waiting["result"]["gaps"] == ["独立代词的范围待专家回答"]
        assert waiting["result"]["delivery"] is not None
        state = actions.state(
            "alice",
            research["id"],
            ActionContext(task_id=first["id"], generation=first["generation"]),
        )
        assert len(state["questions"]) == 1  # finish does not republish the saved question.
        question = state["questions"][0]
        assert question["free_response"] and question["allow_refusal"] and question["allow_defer"]
        artifacts = runtime.store.artifacts("alice", research["id"], first["id"])
        tools_after_ask = [a.get("tool") for a in artifacts.values()]
        assert "research.ask" in tools_after_ask and "research.history" in tools_after_ask
        reply = actions.reply_user(
            "alice",
            research["id"],
            UserChoice(
                operation_id="answer-pronouns",
                question_id=question["id"],
                outcome="free_text",
                text="是，只看独立代词。",
            ),
        )
        continued = runtime.store.get("alice", research["id"], reply["continuation_task_id"])
        assert continued["parent_id"] == first["id"]
        assert continued.get("delegation_id") == first.get("delegation_id")
        assert queued[-1]["id"] == continued["id"]
        runtime._execute("alice", research["id"], continued)
        follow = runtime.store.get("alice", research["id"], continued["id"])
        assert follow["result"]["text"] == "范围已明确为独立代词。"
        frame = json.loads(model.calls[4]["input"][1]["content"])
        history = frame["recent_conversation"]
        assert any("已读取研究历史" in e.get("text", "") for e in history)
        assert model.calls[4]["input"][-1] == {"role": "user", "content": "是，只看独立代词。"}
        # A question saved by the parent generation does not make its answered child wait again.
        assert follow["status"] == "succeeded", follow
        later = start(runtime, tools.service.get("alice", research["id"]), "上次限定了什么？")
        runtime._execute("alice", research["id"], later)
        later_history = json.loads(model.calls[5]["input"][1]["content"])["recent_conversation"]
        assert any(
            e.get("source") == "user_request" and "只看独立代词" in e.get("text", "")
            for e in later_history
        )
        assert bool(tools.service.get("alice", research["id"])["delegations"]) is delegated
    finally:
        runtime.close()


def test_preparation_delivery_can_publish_question_without_scientific_write_access(
    outstanding, monkeypatch
):
    from grammosaic.app.research.action_contracts import ActionContext
    from grammosaic.assistant.tasks.execution import DurableTools
    from grammosaic.assistant.tools.types import ToolFailure
    from grammosaic.assistant.workflows.runner import Report
    from grammosaic.research.delegations import feedback

    f, actions, plan, work, submitted = outstanding
    runtime = actions.runtime
    from tests.fixtures.assistant.relationships import install_synthetic_measurements

    install_synthetic_measurements(actions.research.evidence, f.reader, monkeypatch)

    def unavailable_definition(*args, **kwargs):
        raise ToolFailure("service_unavailable", "Synthetic original definition unavailable")

    monkeypatch.setattr(
        "grammosaic.assistant.tools.handlers.wide_inclusion.WideInclusionTools.wide_schema",
        unavailable_definition,
    )
    feedback(actions.research, "preparation", f.payload["id"], 1)
    assert len(submitted) == 1
    delivery = submitted[0]
    assert delivery["background_delivery"]
    with runtime.store.database.session() as session:
        target = session.get(TaskRow, delivery["id"]).payload["preparation_overview"]
        assert target["preparation_job_id"] == f.payload["id"]
    assert delivery["delegation_id"] == work["id"]

    # Preparation and a saved draft do not constitute an adopted method.
    assert plan["analysis_plan_id"] is None
    review_tasks = []
    monkeypatch.setattr(
        runtime, "submit", lambda owner, research_id, task: review_tasks.append(task)
    )
    forbidden = {"workspace.plan.save", "workspace.plan.prepare", "workspace.plan.start"}

    class BackgroundQuestions(Responses):
        async def respond(self, **kwargs):
            frame = json.loads(kwargs["input"][1]["content"])
            assert frame["preparation_overview"]["preparation"]["id"] == f.payload["id"]
            assert "planning" in {item["name"] for item in frame["capabilities"]["domains"]}
            native = {tool["name"] for tool in kwargs["tools"]}
            assert not {name.replace(".", "__") for name in forbidden} & native
            # The execution boundary also rejects an attempted write bypassing discovery.
            durable = DurableTools(runtime, delivery, delivery["generation"], lambda *a, **k: True)
            try:
                ctx = Invocation(
                    f.owner,
                    f.research["id"],
                    delivery["input"],
                    task_id=delivery["id"],
                    task_generation=delivery["generation"],
                )
                for name in forbidden:
                    with pytest.raises(ToolFailure, match="invalid_authorization"):
                        durable.call(ctx, name, {})
            finally:
                durable.close()
            return await super().respond(**kwargs)

    client = BackgroundQuestions(
        [
            {"step": {"kind": "tools", "names": ["research.ask"]}},
            {
                "step": {
                    "kind": "tool",
                    "name": "research.ask",
                    "arguments": {
                        "question": "准备资料仍有定义缺口，是否先检查原测量？",
                        "options": [],
                        "evidence_refs": [],
                        "visual": None,
                        "gaps": ["原测量定义仍需研究者解释"],
                    },
                }
            },
            {
                "step": {
                    "kind": "finish",
                    "disposition": "wait_researcher",
                    "text": "原准备资料仍保留；解释缺口尚待回答。",
                    "report": Report(
                        gaps=["原测量定义仍需研究者解释"],
                    ).model_dump(),
                }
            },
        ]
    )
    monkeypatch.setattr(runtime, "client_factory", lambda: client)
    runtime._execute(f.owner, f.research["id"], delivery)
    waiting = runtime.store.get(f.owner, f.research["id"], delivery["id"])
    assert waiting["status"] == "waiting_for_input", runtime.store.events(
        f.owner, f.research["id"], delivery["id"]
    )[-1]["data"]
    assert not review_tasks
    assert waiting["delegation_id"] == work["id"]
    assert waiting["result"]["text"] == "原准备资料仍保留；解释缺口尚待回答。"
    assert waiting["result"]["gaps"] == ["原测量定义仍需研究者解释"]
    overview = waiting["result"]["data_overview"]
    assert overview["preparation"]["id"] == f.payload["id"]
    assert overview["preparation"]["source_preparation_id"] == f.payload["source_preparation_id"]
    assert waiting["result"]["delivery"]["status"] == "partial"
    assert overview["wide_schema"]["status"] == "error"
    assert overview["wide_schema"]["error"]["code"] == "service_unavailable"
    assert overview["data_gaps"]
    full = next(
        item for item in runtime.store.list(f.owner, f.research["id"])
        if item["id"] == delivery["id"]
    )
    summary = next(
        item for item in runtime.store.summaries(f.owner, f.research["id"], workbench=True)
        if item.id == delivery["id"]
    ).model_dump(mode="json")
    assert full["result"]["data_overview"] == overview
    assert full["partial_data_overview"] == waiting["partial_data_overview"]
    assert summary == {
        **full,
        "partial_data_overview": None,
        "result": {
            **full["result"],
            "data_overview": {**overview, "wide_schema": None, "wide_summary": None, "availability": None},
        },
    }
    state = actions.state(
        f.owner,
        f.research["id"],
        ActionContext(
            task_id=delivery["id"],
            generation=delivery["generation"],
        ),
    )
    assert len(state["questions"]) == 1
    current = actions.research.get(f.owner, f.research["id"])
    original = next(d for d in current["delegations"] if d["id"] == work["id"])
    assert original["status"] == "needs_input"
    assert original["plan"] == plan
    assert not client.responses


def test_history_and_original_evidence_are_owned_and_expandable(tools):
    research, other = create(tools), create(tools, "bob")
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        row = start(runtime, research, "先读原定义")
        ctx = Invocation(
            "alice", research["id"], row["input"], task_id=row["id"], task_generation=1
        )
        result = tools.call(ctx, "variables.read", {"ids": ["grambank:GB028"]}).model_dump()
        assert runtime.store.write(
            row["id"],
            1,
            "tool_completed",
            {"tool": result["tool"], "result_ref": result["result_ref"], "status": "ok"},
            artifact=result,
        )
        assert runtime.store.write(
            row["id"],
            1,
            "evidence_reused",
            {"tool": result["tool"], "result_ref": result["result_ref"], "status": "ok"},
        )
        historical_plan = {
            "tool": "workspace.plan.read",
            "status": "ok",
            "result_ref": "old-plan",
            "data": {"value": {"id": "plan", "definition": {"event": "old"}}},
        }
        assert runtime.store.write(
            row["id"],
            1,
            "tool_completed",
            {"tool": historical_plan["tool"], "result_ref": "old-plan", "status": "ok"},
            artifact=historical_plan,
        )
        assert runtime.store.write(
            row["id"], 1, "result", {"text": "卡片已提供"}, status="succeeded"
        )
        follow = start(runtime, research, "上次变量的具体编码？")
        history = recent_history(tools.service, "alice", research["id"], follow["id"])
        assert not any("observation" in e for e in history)
        index = next(e for e in history if e["kind"] == "task_history_index")
        assert index["tools"] == {"variables.read": 2, "workspace.plan.read": 1}
        assert "candidates" not in index and "input" not in index
        assert saved_evidence(tools.service, "alice", research["id"], "old-plan") == historical_plan
        assert (
            saved_evidence(tools.service, "alice", research["id"], result["result_ref"]) == result
        )
        with pytest.raises(NotFoundError):
            recent_history(tools.service, "bob", research["id"], follow["id"])
        fresh = Invocation(
            "alice", research["id"], follow["input"], task_id=follow["id"], task_generation=1
        )
        exact = result["result_ref"] + "#/data/items/0/definition/value_domain/categories"
        expanded = tools.call(fresh, "evidence.result", {"result_ref": exact})
        assert expanded.status == "ok", expanded.error
        assert (
            expanded.data["value"]
            == result["data"]["items"][0]["definition"]["value_domain"]["categories"]
        )
        delivery = next(item for item in history if item.get("source") == "assistant")
        original_reply = tools.call(
            fresh,
            "research.history",
            {"task_id": row["id"], "after": delivery["event_id"] - 1, "limit": 1},
        )
        assert original_reply.status == "ok", original_reply.error
        assert original_reply.data["value"]["items"][0]["text"] == "卡片已提供"
        page = read_history(tools.service, "alice", research["id"], HistoryRead(limit=1))
        assert page["next_after"] is not None
        with pytest.raises(NotFoundError):
            read_history(tools.service, "bob", research["id"], HistoryRead())
        foreign = tools.begin("bob", other["id"])
        assert tools.call(foreign, "evidence.result", {"result_ref": exact}).status == "error"
        assert read_history(tools.service, "bob", other["id"], HistoryRead())["items"] == []
    finally:
        runtime.close()


def test_saved_report_input_is_read_on_demand_without_replaying_old_writing(tools):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        row = start(runtime, research, "请保存报告，保留这条研究者原话。")
        original_input = {"report": {"title": "旧报告", "answer": {"text": "旧写作正文"}}}
        artifact = {
            "tool": "workspace.report.generate",
            "status": "ok",
            "result_ref": "saved-report-writing",
            "input": original_input,
            "data": {"value": {"id": "report"}},
        }
        original = deepcopy(artifact)
        assert runtime.store.write(
            row["id"],
            1,
            "tool_completed",
            {k: artifact[k] for k in ("tool", "status", "result_ref")},
            artifact=artifact,
        )
        assert runtime.store.write(
            row["id"], 1, "result", {"text": "报告已保存，这是可见回复原话。"}, status="succeeded"
        )
        follow = start(runtime, research, "请重新解释结果。")
        history = recent_history(tools.service, "alice", research["id"], follow["id"])
        entry = next(e for e in history if e["kind"] == "task_history_index")
        assert entry["tools"] == {"workspace.report.generate": 1}
        assert "input" not in entry
        assert "旧写作正文" not in json.dumps(history, ensure_ascii=False)
        texts = [e["text"] for e in history if "text" in e]
        assert "请保存报告，保留这条研究者原话。" in texts
        assert "报告已保存，这是可见回复原话。" in texts
        ctx = Invocation(
            "alice", research["id"], follow["input"], task_id=follow["id"], task_generation=1
        )
        expanded = tools.call(
            ctx, "evidence.result", {"result_ref": artifact["result_ref"] + "#/input"}
        )
        assert expanded.status == "ok", expanded.error
        assert expanded.data["value"] == original_input
        assert (
            saved_evidence(tools.service, "alice", research["id"], artifact["result_ref"])
            == original
        )
        assert artifact == original
    finally:
        runtime.close()


def test_recent_window_keeps_adjacent_dialogue_and_indexes_background_replies(tools):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        old = start(runtime, research, "Outside the recent window")
        # Completed turns are independent. An unfinished older task would become
        # the parent of a foreground interjection and stay in its branch history.
        assert runtime.store.write(old["id"], 1, "result", {"text": "Old answer"}, status="succeeded")
        first = start(runtime, research, "Are the differences calculated for every pair?")
        assert runtime.store.write(
            first["id"], 1, "result", {"text": "Every pair has both directions."}, status="succeeded"
        )
        second = start(runtime, research, "How are the intervals calculated?")
        assert runtime.store.write(
            second["id"], 1, "result", {"text": "From quantiles of the saved draws."}
        )
        # These are actual persisted host messages, not new researcher requests.
        for index in range(5):
            with runtime.store.database.session() as session:
                task = session.get(TaskRow, second["id"])
                runtime.store.event(
                    session,
                    task,
                    "message",
                    {"source": "host_continuation", "text": f"Saved output {index}"},
                )
                runtime.store.event(
                    session, task, "result", {"text": f"Background delivery {index}"}
                )
                session.commit()
        current = start(runtime, research, "Does what you just said apply to every direction?")
        # Later events must not leak past this request's frozen history boundary.
        assert runtime.store.write(second["id"], 1, "result", {"text": "After the current request"})
        history = recent_history(tools.service, "alice", research["id"], current["id"], turns=2)
        assert [e["text"] for e in history if e.get("source") == "user_request"] == [
            "Are the differences calculated for every pair?",
            "How are the intervals calculated?",
        ]
        assistant = [e for e in history if e.get("source") == "assistant"]
        assert assistant[0]["text"] == "Every pair has both directions."
        assert assistant[-1]["text"] == "Background delivery 4"
        index = next(e for e in history if e["kind"] == "task_history_index")
        assert index["event_count"] == 9
        assert "Background delivery 0" not in json.dumps(history)
        expanded = read_history(
            tools.service,
            "alice",
            research["id"],
            HistoryRead(task_id=index["task_id"], after=0, limit=50),
        )
        assert any(e.get("text") == "Background delivery 4" for e in expanded["items"])
        assert all(e["task_id"] in {first["id"], second["id"]} for e in history)
        assert [e["event_id"] for e in history] == sorted(e["event_id"] for e in history)
    finally:
        runtime.close()


def test_completed_research_indexes_internal_search_but_keeps_published_second_candidate(tools):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        source = start(runtime, research, "发现可用于研究的候选测量")
        shown = [
            {
                "measurement": {"id": "db:first", "sha256": "first"},
                "name": "First shown candidate",
                "evidence_refs": ["search-original#/data/items/0"],
            },
            {
                "measurement": {"id": "db:second", "sha256": "second"},
                "name": "Second shown candidate",
                "evidence_refs": ["search-original#/data/items/1"],
            },
        ]
        artifact = {
            "tool": "variables.keyword",
            "status": "ok",
            "result_ref": "search-original",
            "input": {"query": "INTERNAL_SEARCH_ARGUMENT"},
            "data": {
                "items": [{"name": "UNPUBLISHED_SEARCH_ROW", "position": n} for n in range(1000)]
            },
        }
        for _ in range(8):
            assert runtime.store.write(
                source["id"],
                1,
                "tool_completed",
                {key: artifact[key] for key in ("tool", "status", "result_ref")},
                artifact=artifact,
            )
        reply = {
            "text": "已完成发现，请从这里展示的两个候选中选择。",
            "candidate_groups": [
                {
                    "branch": {"concept": "Published concept"},
                    "candidates": shown,
                    "adjacent_candidates": [],
                }
            ],
        }
        assert runtime.store.write(source["id"], 1, "result", reply, status="succeeded")
        follow = start(runtime, research, "继续解释你展示的第二个候选，不再检索。")
        history = recent_history(tools.service, "alice", research["id"], follow["id"])
        index = next(e for e in history if e["kind"] == "task_history_index")
        assert index["event_count"] == 8 and index["tools"] == {"variables.keyword": 8}
        assert "UNPUBLISHED_SEARCH_ROW" not in json.dumps(history)
        assert "INTERNAL_SEARCH_ARGUMENT" not in json.dumps(history)
        delivered = next(e for e in history if e.get("source") == "assistant")
        assert [c["name"] for c in delivered["candidates"]] == [c["name"] for c in shown]
        assert delivered["candidates"][1]["position"] == 2
        assert delivered["candidates"][1]["measurement"] == shown[1]["measurement"]
        assert delivered["candidates"][1]["evidence_refs"] == shown[1]["evidence_refs"]
        assert (
            saved_evidence(tools.service, "alice", research["id"], artifact["result_ref"])
            == artifact
        )
        expanded = read_history(
            tools.service,
            "alice",
            research["id"],
            HistoryRead(task_id=index["task_id"], after=0, limit=50),
        )
        assert sum(e.get("tool") == "variables.keyword" for e in expanded["items"]) == 8
    finally:
        runtime.close()


def test_followup_receives_the_actual_previous_explanation_without_protocol_replay(tools):
    research = create(tools)
    previous = "两两比较是每两个类别之间的有方向差异。"
    model = Responses(
        [
            {"step": {"kind": "answer", "text": previous}},
            {"step": {"kind": "answer", "text": "刚才的两两指每两个类别。"}},
        ]
    )
    runtime = AssistantRuntime(tools.service, tools.config, lambda: model)
    try:
        first = start(runtime, research, "两两比较是什么意思？")
        runtime._execute("alice", research["id"], first)
        with runtime.store.database.session() as session:
            task = session.get(TaskRow, first["id"])
            runtime.store.event(
                session,
                task,
                "model_completed",
                {"output": [{"type": "reasoning", "content": "Private old reasoning"}]},
            )
            session.commit()
        current = start(runtime, research, "你刚才说的两个类别，是所有类别都要比较吗？")
        runtime._execute("alice", research["id"], current)
        messages = model.calls[-1]["input"]
        context = json.loads(messages[1]["content"])
        turns = [e for e in context["recent_conversation"] if e.get("source")]
        assert [(e["source"], e["text"]) for e in turns] == [
            ("user_request", "两两比较是什么意思？"),
            ("assistant", previous),
        ]
        assert all(e["task_id"] == first["id"] and e["generation"] == 1 for e in turns)
        assert [m for m in messages if m.get("role") == "user"] == [
            {"role": "user", "content": "你刚才说的两个类别，是所有类别都要比较吗？"}
        ]
        assert previous not in json.dumps(context["research_memory"], ensure_ascii=False)
        assert previous in messages[1]["content"]
        assert "Private old reasoning" not in json.dumps(messages)
        assert not any(m.get("role") == "assistant" for m in messages)
    finally:
        runtime.close()


def test_later_page_and_explicit_expansion_preserve_order_and_source_identity(tools):
    surface = SessionPrompt({}, [], SkillRegistry())
    summary = {
        "tool": "data.wide_summary",
        "status": "ok",
        "result_ref": "E1",
        "data": {"value": {"reference_languages": 5, "paired_languages": 4}},
    }
    pages = [
        {
            "tool": "data.wide_page",
            "status": "ok",
            "result_ref": f"E{index + 2}",
            "data": {
                "value": {
                    "total": 5,
                    "offset": offset,
                    "limit": 2,
                    "next_offset": offset + 2,
                    "rows": [{"id": str(i)} for i in range(offset, offset + 2)],
                }
            },
        }
        for index, offset in enumerate((0, 2))
    ]
    expansion = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "E4",
        "data": {"value": pages[0]},
    }
    observed = [summary, *pages, expansion]
    original = deepcopy(observed)
    for result in observed:
        surface.extend(
            [
                {
                    "type": "function_call",
                    "name": result["tool"].replace(".", "__"),
                    "arguments": "{}",
                    "call_id": result["result_ref"],
                }
            ]
        )
        surface.append_output(result["result_ref"], result)
    messages = surface.messages("", [], [])
    feedback = [
        json.loads(message["output"])
        for message in messages
        if message.get("type") == "function_call_output"
    ]
    assert feedback[1]["original_read"] == {
        "tool": "evidence.result", "arguments": {"result_ref": "E2#/data/value"}
    }
    assert feedback[2]["data"]["value"]["next_offset"] == 4
    assert feedback[3]["data"]["value"] == pages[0]  # Re-reading is not another page.
    assert [json.loads(m["output"]) for m in surface.exchanges if "output" in m] == original
    assert observed == original


def test_latest_request_follows_context_and_precedes_current_exchanges(tools):
    text = "请只把截距先验标准差从2改为1.5，其他所有设计内容保持原样，直接保存，不运行。"
    frame = {
        "current_request": {
            "text": text,
            "source": "actual_user_message",
            "original_message": {
                "id": "message-current",
                "task_id": "task-current",
                "generation": 1,
            },
        },
        "research_state": {
            "plans": [{"id": "plan", "definition": {"intercept_prior": {"center": 0, "sd": 2}}}]
        },
    }
    history = [
        {"source": "assistant", "status": "needs_clarification", "text": "请再次确认后我才会保存。"}
    ]
    original_frame, original_history = deepcopy(frame), deepcopy(history)
    surface = SessionPrompt(frame, history, SkillRegistry())
    surface.append_output("read-current", {"status": "ok", "result_ref": "read-current"})
    messages = surface.messages("Research guidance", [], [])
    context = json.loads(messages[1]["content"])
    assert context["current_request"] == {
        "source": "actual_user_message",
        "original_message": frame["current_request"]["original_message"],
    }
    assert context["recent_conversation"] == [history[0]]
    assert messages[2] == {"role": "user", "content": text}
    assert messages[3:] == surface.exchanges
    assert sum(message.get("content", "").count(text) for message in messages) == 1
    assert frame == original_frame and history == original_history


def test_service_restart_never_replays_a_turn(tools):
    study = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        row = start(runtime, study, "尚未调用模型")
        runtime.store.recover()
        assert runtime.store.get("alice", study["id"], row["id"])["status"] == "interrupted"
        assert not runtime.active
        assert not runtime.store.write(row["id"], row["generation"], "result", {"text": "迟到"})
        with runtime.store.database.session() as session:
            assert not session.scalar(
                select(EventRow).where(
                    EventRow.task_id == row["id"],
                    EventRow.payload["kind"].as_string() == "model_started",
                )
            )
    finally:
        runtime.close()


def test_service_shutdown_preserves_an_inflight_turn_for_startup_recovery(tools):
    import asyncio
    from threading import Event

    entered = Event()

    class InflightModel(Responses):
        async def respond(self, **kwargs):
            entered.set()
            await asyncio.Event().wait()

    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config, lambda: InflightModel([]))
    task = start(runtime, research, "检验组内差异。")
    try:
        runtime.submit("alice", research["id"], task)
        assert entered.wait(timeout=10)
    finally:
        runtime.close()
    runtime.store.recover()
    interrupted = runtime.store.get("alice", research["id"], task["id"])
    assert interrupted["status"] == "interrupted"
    assert interrupted["delegated_request"]["text"] == "检验组内差异。"


def test_inflight_restart_and_duplicate_continue_deliver_only_one_result(tools):
    from grammosaic.assistant.tasks.store import TaskCommand

    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    store = runtime.store
    try:
        task = start(runtime, research, "请解释上一步的比较。")
        task_id, original = task["id"], task["generation"]
        assert store.write(task_id, original, "model_started", {"call_id": "inflight"}, status="running")
        store.recover()
        store.recover()
        interrupted = store.get("alice", research["id"], task_id)
        assert interrupted["status"] == "interrupted"
        command = TaskCommand(operation_id=str(uuid4()), expected_version=interrupted["version"])
        resumed = store.command("alice", research["id"], "continue", command, task_id)
        replay = store.command("alice", research["id"], "continue", command, task_id)
        assert replay["generation"] == resumed["generation"] > original
        assert not store.write(task_id, original, "result", {"text": "迟到的回答"}, status="succeeded")
        assert store.write(task_id, resumed["generation"], "result", {"text": "当前回答"}, status="succeeded")
        assert not store.write(task_id, resumed["generation"], "result", {"text": "重复的回答"}, status="succeeded")
        store.recover()
        with store.database.session() as session:
            events = list(session.scalars(select(EventRow).where(EventRow.task_id == task_id)))
        assert [e.payload["data"]["text"] for e in events if e.payload["kind"] == "result"] == ["当前回答"]
        unknown = [e.payload["data"] for e in events if e.payload["kind"] == "external_call_unknown"]
        assert len(unknown) == 1 and unknown[0]["call_id"] == "inflight"
        assert unknown[0]["automatic_replay"] is False
    finally:
        runtime.close()


def test_background_feedback_keeps_original_request_separate_from_host_message(tools):
    original = "Run plan A and explain its result"
    frame = {
        "current_request": {
            "text": "The original run failed: concrete reason",
            "source": "host_continuation",
        },
        "delegated_request": {"text": original, "event_id": 17, "operation_id": "private"},
    }
    messages = SessionPrompt(frame, [], SkillRegistry()).messages("", [], [])
    assert not any(item.get("role") == "user" for item in messages)
    assert json.loads(messages[2]["content"]) == {
        "source": "host_continuation",
        "feedback": frame["current_request"]["text"],
    }
    projection = json.loads(messages[1]["content"])
    assert projection["delegated_request"] == {"event_id": 17, "text": original}
    assert "private" not in json.dumps(messages)
    assert frame["delegated_request"]["text"] == original


def test_delegation_clarification_has_one_live_user_reply_and_exact_original_context(tools):
    original = "  Run plan A and explain its result.\nKeep the original inputs.  "
    delegated = {
        "text": original,
        "event_id": 17,
        "task_id": "original-task",
        "generation": 1,
        "operation_id": "private",
    }
    frame = {
        "current_request": {
            "text": "只解释类别概率。",
            "source": "actual_user_message",
            "original_message": {"event_id": 25, "task_id": "delivery", "generation": 2},
        },
        "delegated_request": delegated,
    }
    history = [
        {
            "event_id": 24,
            "task_id": "delivery",
            "generation": 1,
            "source": "assistant",
            "status": "needs_clarification",
            "text": "要解释类别概率，还是有方向差异？",
        }
    ]
    before = deepcopy((frame, history))
    messages = SessionPrompt(frame, history, SkillRegistry()).messages("", [], [])
    assert messages[2:] == [{"role": "user", "content": "只解释类别概率。"}]
    context = json.loads(messages[1]["content"])
    assert context["delegated_request"] == {
        key: value for key, value in delegated.items() if key != "operation_id"
    }
    assert context["recent_conversation"][0]["text"] == history[0]["text"]
    assert context["current_request"]["original_message"]["event_id"] == 25
    assert "text" not in context["current_request"]
    assert "private" not in json.dumps(messages)
    assert (frame, history) == before


def test_only_latest_delivery_task_finishes_shared_delegation(tools):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        source = start(runtime, research, "Run and explain")
        delivery = start(runtime, research, "Read original result")
        with runtime.store.database.session() as session:
            record = session.get(ResearchRecord, research["id"])
            record.payload = {
                **record.payload,
                "delegations": [
                    {
                        "id": "work",
                        "task_id": delivery["id"],
                        "deliverable": "analysis_result",
                        "status": "delivering",
                        "feedback": "Original result saved",
                    }
                ],
            }
            for identity in (source["id"], delivery["id"]):
                row = session.get(TaskRow, identity)
                row.payload = {**row.payload, "delegation_id": "work"}
            session.commit()
        assert runtime.store.write(
            source["id"], 1, "result", {"text": "Still working"}, status="succeeded"
        )
        with runtime.store.database.session() as session:
            assert (
                session.get(ResearchRecord, research["id"]).payload["delegations"][0]["status"]
                == "delivering"
            )
        assert runtime.store.write(
            delivery["id"], 1, "result", {"text": "Delivered"}, status="succeeded"
        )
        with runtime.store.database.session() as session:
            assert (
                session.get(ResearchRecord, research["id"]).payload["delegations"][0]["status"]
                == "completed"
            )
    finally:
        runtime.close()


def test_projected_overview_details_load_in_later_task(tools):
    from types import SimpleNamespace

    from grammosaic.assistant.tasks.preparation_overview import overview_context

    study = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        row = start(runtime, study, "Describe preparation")
        original = {
            "tool": "data.availability",
            "status": "ok",
            "result_ref": "result:stored-availability",
            "input": {"preparation_job_id": "p"},
            "data": {
                "value": {
                    "preparation_job_id": "p",
                    "value": {
                        "conditions": ["joint availability"],
                        "pairs": [{"id": "pair"}],
                        "languages": [{"id": "language"}],
                    },
                }
            },
        }
        assert runtime.store.write(
            row["id"],
            row["generation"],
            "tool_completed",
            {"tool": original["tool"], "result_ref": original["result_ref"], "status": "ok"},
            artifact=original,
        )
        view = overview_context(
            SimpleNamespace(
                model_dump=lambda **kw: {
                    "wide_schema": None,
                    "wide_summary": None,
                    "availability": deepcopy(original),
                }
            )
        )
        follow = start(runtime, study, "Read original members")
        fresh = Invocation(
            "alice", study["id"], follow["input"], task_id=follow["id"], task_generation=1
        )
        for read in view["availability"]["additional_reads"]:
            if read["tool"] == "evidence.result":
                result = tools.call(fresh, read["tool"], read["arguments"])
                assert result.status == "ok", result.error
                assert result.data["value"] == original["data"]["value"]["value"][read["content"]]
    finally:
        runtime.close()


@pytest.mark.parametrize("continuation", ["user", "host"])
def test_tool_failure_without_artifact_keeps_original_error_on_real_continuation(
    tools, continuation
):
    from grammosaic.app.research.actions import ResearchActionService

    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    actions = ResearchActionService(tools.service, None, runtime)
    tools.service.actions = actions
    try:
        source = start(runtime, research, "检查原保存资料，保留实际失败。")
        assert runtime.store.write(
            source["id"],
            1,
            "tool_started",
            {
                "tool": "code.execute",
                "arguments": {"code": "DO_NOT_DUPLICATE_PROGRAM"},
            },
        )
        failure = {
            "code": "invalid_input",
            "message": "Original saved column is missing",
            "user_message": "原保存列不存在，请按原文件修正列名。",
        }
        assert runtime.store.write(
            source["id"],
            1,
            "tool_completed",
            {
                "tool": "code.execute",
                "status": "error",
                "result_ref": None,
                "error": failure,
            },
        )
        assert runtime.store.write(
            source["id"], 1, "result", {"text": "原失败已保存。"}, status="succeeded"
        )
        if continuation == "user":
            child = start(runtime, tools.service.get("alice", research["id"]), "这个错误是什么？")
        else:
            resources = runtime.store.resources()
            with runtime.store.database.session() as session:
                record = session.get(ResearchRecord, research["id"])
                parent = session.get(TaskRow, source["id"])
                identity = actions._continue(
                    session,
                    record,
                    parent,
                    "alice",
                    "Saved background work has finished; read original failures.",
                    resources=resources,
                    continuation_reason="background_work",
                )
                session.commit()
            child = runtime.store.get("alice", research["id"], identity)
        history = recent_history(tools.service, "alice", research["id"], child["id"])
        original = next(item for item in history if item.get("tool") == "code.execute")
        assert original["status"] == "error" and original["error"] == failure
        original_call = read_history(
            tools.service,
            "alice",
            research["id"],
            HistoryRead(**original["call_read"]["arguments"]),
        )
        assert original_call["items"][0]["data"]["arguments"]["code"] == "DO_NOT_DUPLICATE_PROGRAM"
        full = read_history(
            tools.service, "alice", research["id"], HistoryRead(task_id=source["id"])
        )
        assert any(item.get("error") == failure for item in full["items"])
        assert "DO_NOT_DUPLICATE_PROGRAM" not in json.dumps(history)
    finally:
        runtime.close()


@pytest.mark.parametrize(
    "command,message", [("continue", "继续"), ("reply", "  只解释定义。\n保留原文。  ")]
)
def test_failed_ordinary_turn_keeps_original_request_and_current_message(tools, command, message):
    from grammosaic.assistant.tasks.session import current_turn_text
    from grammosaic.assistant.tasks.store import TaskCommand

    research = create(tools)
    original = "原请求\n研究者补充：这也是原文，不是协议。"
    model = Responses([{"step": {"kind": "finish", "disposition": "answer", "text": "已解释。"}}])
    runtime = AssistantRuntime(tools.service, tools.config, lambda: model)
    try:
        source = start(runtime, research, original)
        runtime.store.write(source["id"], source["generation"], "failed", {}, status="failed")
        failed = runtime.store.get("alice", research["id"], source["id"])
        resumed = runtime.store.command(
            "alice",
            research["id"],
            command,
            TaskCommand(
                operation_id=str(uuid4()),
                expected_version=failed["version"],
                reply=message if command == "reply" else "",
            ),
            source["id"],
        )
        assert resumed["delegated_request"]["text"] == original
        with runtime.store.database.session() as session:
            assert current_turn_text(session, session.get(TaskRow, source["id"])) == message
        runtime._execute("alice", research["id"], resumed)
        inputs = (
            model.calls[0]["messages"] if "messages" in model.calls[0] else model.calls[0]["input"]
        )
        frame = json.loads(inputs[1]["content"])
        assert frame["delegated_request"]["text"] == original
        if command == "continue":
            assert any("继续" in item.get("content", "") for item in inputs)
    finally:
        runtime.close()


def test_explicit_history_reads_late_events_complete_reply_and_failed_call(tools):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        source = start(runtime, research, "原始讨论")
        current = start(runtime, research, "读取晚到的反馈")
        arguments = {"column": "original_missing_column", "code": "original full program"}
        reply = {
            "text": "原完整回复",
            "disposition": "blocked",
            "gaps": ["缺失原保存列"],
            "delivery": {"original_input": "saved-input"},
        }
        assert runtime.store.write(
            source["id"], 1, "tool_started", {"tool": "code.execute", "arguments": arguments}
        )
        assert runtime.store.write(
            source["id"],
            1,
            "tool_completed",
            {"tool": "code.execute", "status": "error", "error": {"code": "invalid_column"}},
        )
        assert runtime.store.write(source["id"], 1, "result", reply)
        kwargs = dict(current_task_id=current["id"])
        frozen = read_history(
            tools.service, "alice", research["id"], HistoryRead(task_id=source["id"]), **kwargs
        )
        assert len(frozen["items"]) == 1
        explicit = read_history(
            tools.service,
            "alice",
            research["id"],
            HistoryRead(task_id=source["id"], include_later=True),
            **kwargs,
        )
        late = [
            e for e in explicit["items"] if e["relative_to_current_turn"] == "after_initialization"
        ]
        assert late[-1]["reply"] == reply
        failure = next(e for e in late if e["kind"] == "tool_completed")
        assert failure["original_call"]["arguments"] == arguments
        assert all(e["historical_context_only"] and e["at"] for e in late)
        assert "original full program" not in json.dumps(
            recent_history(tools.service, "alice", research["id"], current["id"])
        )
        foreign = create(tools, "bob")
        with pytest.raises(NotFoundError):
            read_history(
                tools.service,
                "bob",
                foreign["id"],
                HistoryRead(task_id=source["id"], include_later=True),
            )
    finally:
        runtime.close()


def test_ordinary_error_index_defers_failed_inputs_until_original_read(tools):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        source = start(runtime, research, "Inspect the saved table")
        arguments = {"column": "value", "code": "ORIGINAL_FULL_SCRIPT", "inputs": ["large-source"]}
        artifact = {
            "tool": "code.execute",
            "result_ref": "failed-program",
            "status": "error",
            "input": arguments,
            "error": {"code": "invalid_column", "message": "Missing column"},
        }
        runtime.store.write(
            source["id"], 1, "tool_started", {"tool": "code.execute", "arguments": arguments}
        )
        runtime.store.write(
            source["id"],
            1,
            "tool_completed",
            {k: v for k, v in artifact.items() if k != "input"},
            artifact=artifact,
        )
        follow = start(runtime, research, "Which column failed?")
        history = recent_history(
            tools.service, "alice", research["id"], follow["id"], index_errors=True
        )
        failure = next(item for item in history if item.get("result_ref") == "failed-program")
        assert failure["error"]["code"] == "invalid_column"
        assert "observation" not in failure and "ORIGINAL_FULL_SCRIPT" not in json.dumps(history)
        exact = read_history(
            tools.service,
            "alice",
            research["id"],
            HistoryRead(task_id=source["id"], after=failure["event_id"] - 1, limit=1),
            current_task_id=follow["id"],
        )
        assert exact["items"][0]["original_call"]["arguments"] == arguments
        assert saved_evidence(tools.service, "alice", research["id"], "failed-program") == artifact
    finally:
        runtime.close()


def test_explicit_parent_conversation_survives_unrelated_recent_turns(tools):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        parent = start(runtime, research, "原问题与精确限定")
        assert runtime.store.write(parent["id"], 1, "result", {"text": "原解释全文，不截断。"})
        for index in range(6):
            unrelated = start(runtime, research, f"另一个局部问题{index}")
            assert runtime.store.write(unrelated["id"], 1, "result", {"text": f"局部解释{index}"})
        current = runtime.store.command(
            "alice",
            research["id"],
            "start",
            StartTask(
                operation_id=str(uuid4()),
                expected_version=research["version"],
                question="回到原问题",
                parent_id=parent["id"],
            ),
        )
        history = recent_history(tools.service, "alice", research["id"], current["id"])
        texts = [e.get("text") for e in history]
        assert "原问题与精确限定" in texts and "原解释全文，不截断。" in texts
        assert "另一个局部问题0" not in texts
        branch = recent_history(tools.service, "alice", research["id"], current["id"], branch_only=True)
        assert {entry["task_id"] for entry in branch} == {parent["id"]}
        assert {"原问题与精确限定", "原解释全文，不截断。"} <= {entry.get("text") for entry in branch}
    finally:
        runtime.close()


def test_historical_reply_links_only_records_with_explicit_source_task(tools):
    history = [
        {
            "event_id": 7,
            "task_id": "original",
            "generation": 1,
            "source": "assistant",
            "text": "原解释",
        }
    ]
    entries = [
        {"id": "old", "status": "superseded", "source_task": "original", "superseded_by": "new"},
        {"id": "new", "status": "active", "source_task": "correction", "supersedes": "old"},
        {"id": "similar", "status": "active", "source_task": "unrelated", "summary": "原解释"},
    ]
    frame = {"research_memory": {"entries": entries}}
    original = deepcopy((frame, history))
    messages = SessionPrompt(frame, history, SkillRegistry()).messages("", [], [])
    projected = json.loads(messages[1]["content"])["recent_conversation"][0]
    assert projected["text"] == "原解释"
    assert projected["research_record_links"] == [
        {"id": "old", "status": "superseded", "superseded_by": "new"}
    ]
    assert (frame, history) == original


def test_success_history_projects_indices_in_sql_without_loading_scientific_bodies(tools):
    from sqlalchemy import event

    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        source = start(runtime, research, "保存大型合成产物")
        marker = "LARGE_ORIGINAL_SCIENTIFIC_BODY"
        artifact = {
            "tool": "code.execute",
            "status": "ok",
            "result_ref": "large-original",
            "input": {
                "code": marker * 1000,
                "inputs": [{"rows": [marker] * 1000}],
                "purpose": "Retain the original program and data",
            },
            "data": {"rows": [marker] * 1000},
        }
        assert runtime.store.write(
            source["id"],
            1,
            "tool_completed",
            {key: artifact[key] for key in ("tool", "status", "result_ref")},
            artifact=artifact,
        )
        follow = start(runtime, research, "查看原工作目录")
        statements = []

        def observe(_connection, _cursor, statement, _parameters, _context, _many):
            if "workspace_task_artifacts" in statement:
                statements.append(statement)

        event.listen(tools.service.database.engine, "before_cursor_execute", observe)
        try:
            history = recent_history(tools.service, "alice", research["id"], follow["id"])
        finally:
            event.remove(tools.service.database.engine, "before_cursor_execute", observe)
        assert statements
        assert any("CASE WHEN" in sql and "json_object" in sql for sql in statements)
        assert all("SELECT workspace_task_artifacts.task_id" not in sql for sql in statements)
        assert all("SELECT workspace_task_artifacts.payload" not in sql for sql in statements)
        entry = next(e for e in history if e["kind"] == "task_history_index")
        assert entry["tools"] == {"code.execute": 1}
        assert "input" not in entry
        assert marker not in json.dumps(history)
        assert saved_evidence(tools.service, "alice", research["id"], "large-original") == artifact
    finally:
        runtime.close()


@pytest.mark.parametrize("previously_visible", [False, True])
def test_mid_turn_correction_only_receives_previously_visible_native_messages(tools, previously_visible):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    stage = "三份原结果已读取：形态格与语序使用各自保存样本；语系基线沿原输入解释。"
    try:
        source = start(runtime, research, "继续解释三份原结果，不重新计算。")
        native = {
            "output": [
                {"type": "reasoning", "encrypted_content": "PRIVATE_REASONING_ITEM"},
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {"type": "output_text", "text": stage},
                        {"type": "reasoning_text", "text": "PRIVATE_REASONING_TEXT"},
                    ],
                },
                {
                    "type": "function_call",
                    "call_id": "stage-read",
                    "name": "analysis__result",
                    "arguments": "PRIVATE_TOOL_ARGUMENTS",
                },
            ]
        }
        data = {"response": native}
        if not previously_visible:
            data["tool_narration_public"] = False
        assert runtime.store.write(source["id"], 1, "model_completed", data)
        current = runtime.store.command(
            "alice",
            research["id"],
            "start",
            StartTask(
                operation_id=str(uuid4()),
                expected_version=research["version"],
                question="纠正刚才解释：不要把类别关联说成普遍规律。",
                parent_id=source["id"],
            ),
        )
        history = recent_history(tools.service, "alice", research["id"], current["id"])
        if not previously_visible:
            assert all(e.get("text") != stage for e in history)
            return
        shown = next(e for e in history if e.get("text") == stage)
        assert shown["source"] == "assistant" and shown["task_id"] == source["id"]
        assert shown["messages"] == [stage]
        expanded = read_history(
            tools.service,
            "alice",
            research["id"],
            HistoryRead(**shown["read"]["arguments"]),
            current_task_id=current["id"],
        )
        assert expanded["items"][0]["messages"] == [stage]
        serialized = json.dumps((history, expanded), ensure_ascii=False)
        assert "PRIVATE_" not in serialized and "function_call" not in serialized
        assert "encrypted_content" not in serialized
    finally:
        runtime.close()


def test_final_message_only_is_present_once_through_saved_result(tools):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        source = start(runtime, research, "只解释原结果")
        text = "原结果解释已保存。"
        message = {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": text}],
        }
        assert runtime.store.write(
            source["id"], 1, "model_completed", {"response": {"output": [message]}}
        )
        assert runtime.store.write(
            source["id"],
            1,
            "model_completed",
            {
                "response": {
                    "output": [
                        {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": "\n\t\u2003"}],
                        },
                        {"type": "function_call", "name": "research__context", "arguments": "{}"},
                    ]
                }
            },
        )
        assert runtime.store.write(source["id"], 1, "result", {"text": text}, status="succeeded")
        follow = start(runtime, research, "你刚才的解释是什么意思？")
        history = recent_history(tools.service, "alice", research["id"], follow["id"])
        assert sum(e.get("text") == text for e in history) == 1
        assert not any(e["kind"] == "model_completed" for e in history)
        detail = read_history(
            tools.service, "alice", research["id"], HistoryRead(task_id=source["id"])
        )
        assert sum(e.get("text") == text for e in detail["items"]) == 1
    finally:
        runtime.close()


@pytest.mark.parametrize("annotated_answer", [True, False])
def test_persisted_native_web_items_replay_outside_next_turn_summary(tools, annotated_answer):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    web = {
        "type": "web_search_call",
        "kind": "deepseek_web_search",
        "id": "web-1",
        "signature": "unchanged-signature",
        "page": {"text": "large-source-marker"},
        "action": {"query": "linguistics"},
        "status": "failed",
        "error": {"code": "read_failed"},
    }
    annotated = {
        "type": "message",
        "role": "assistant",
        "content": [
            {
                "type": "output_text",
                "text": "Read source.",
                "annotations": [{"type": "url_citation", "url": "https://example.org"}],
            }
        ],
    }
    if not annotated_answer:
        annotated["content"][0].pop("annotations")
    try:
        source = start(runtime, research, "Read original source")
        for output in ([web], [annotated]):
            assert runtime.store.write(
                source["id"], 1, "model_completed", {"response": {"output": output}}
            )
        follow = start(runtime, research, "Continue with that source")
        history = recent_history(tools.service, "alice", research["id"], follow["id"])
        prompt = SessionPrompt(
            {"current_request": {"text": "Continue with that source"}}, history, SkillRegistry()
        ).messages("guidance", [], [])
        original_user = {"role": "user", "content": "Read original source"}
        current_user = {"role": "user", "content": "Continue with that source"}
        assert original_user in prompt and web in prompt and annotated in prompt
        assert prompt.index(original_user) < prompt.index(web) < prompt.index(annotated)
        assert prompt.index(annotated) < prompt.index(current_user)
        assert not any(item.get("type") == "function_call" for item in prompt)
        developer = json.loads(
            next(item["content"] for item in prompt if item.get("role") == "developer")
        )
        assert "large-source-marker" not in json.dumps(developer)
        prior = next(
            item
            for item in developer["recent_conversation"]
            if item.get("source") == "user_request"
        )
        assert "text" not in prior
        assert prior["text_from"] == "native user message replay"
        assert prompt.index(web) < prompt.index(annotated) < len(prompt) - 1
    finally:
        runtime.close()


def test_task_history_outcome_never_infers_error_repair_from_later_success(tools):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        source = start(
            runtime, research, "专家纠正：保留原来的有限结论，不将另一方案的成功视为修复。"
        )
        runtime.store.write(
            source["id"],
            1,
            "tool_completed",
            {
                "tool": "workspace.report.generate",
                "status": "error",
                "error": {"code": "missing_evidence", "message": "Original report was not saved"},
            },
        )
        runtime.store.write(
            source["id"],
            1,
            "tool_completed",
            {
                "tool": "variables.read",
                "status": "ok",
                "result_ref": "unrelated-success",
            },
        )
        runtime.store.write(
            source["id"],
            1,
            "result",
            {
                "text": "另一测量已读取；原报告仍缺证据。",
                "disposition": "blocked",
                "gaps": ["原报告缺证据"],
            },
        )
        current = start(runtime, research, "继续原任务")
        history = recent_history(tools.service, "alice", research["id"], current["id"])
        index = next(item for item in history if item["kind"] == "task_history_index")
        assert index["generation"] == 1
        assert index["latest_delivery"]["disposition"] == "blocked"
        assert index["continuation_context"]["gaps"] == ["原报告缺证据"]
        assert "historical_errors" not in index  # Exact failure is retained once below.
        error = next(item for item in history if item.get("status") == "error")
        assert error["error"]["code"] == "missing_evidence"
        expanded = read_history(
            tools.service,
            "alice",
            research["id"],
            HistoryRead(task_id=index["task_id"], after=0, limit=50),
        )
        assert expanded["items"][0]["text"].startswith("专家纠正：")
        assert expanded["items"][-1]["text"] == "另一测量已读取；原报告仍缺证据。"
    finally:
        runtime.close()


def test_task_process_indexes_keep_generations_and_unknown_outcomes_separate(tools):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        source = start(runtime, research, "Original task")
        runtime.store.write(
            source["id"],
            1,
            "tool_completed",
            {
                "tool": "variables.read",
                "status": "ok",
                "result_ref": "first-generation-read",
            },
        )
        runtime.store.write(
            source["id"],
            1,
            "result",
            {
                "text": "First generation reply",
                "disposition": "answer",
            },
        )
        with runtime.store.database.session() as session:
            session.add(
                EventRow(
                    task_id=source["id"],
                    generation=2,
                    payload={
                        "kind": "message",
                        "data": {"source": "host_continuation", "text": "Continue original task"},
                    },
                )
            )
            session.add(
                EventRow(
                    task_id=source["id"],
                    generation=2,
                    payload={
                        "kind": "tool_completed",
                        "data": {"tool": "variables.read", "status": "ok"},
                    },
                )
            )
            session.commit()
        current = start(runtime, research, "Follow up")
        history = recent_history(tools.service, "alice", research["id"], current["id"])
        indexes = [item for item in history if item["kind"] == "task_history_index"]
        assert [item["generation"] for item in indexes] == [1, 2]
        assert indexes[0]["latest_delivery"]["disposition"] == "answer"
        assert indexes[1]["continuation_context"] == {"delivery_outcome": "not_observed"}
        assert "latest_delivery" not in indexes[1]
        assert all("read" not in item for item in indexes)
    finally:
        runtime.close()


def test_history_opening_uses_one_reader_rule_for_exact_originals():
    history = [
        {
            "event_id": 42,
            "task_id": "original-task",
            "generation": 3,
            "kind": "tool_completed",
            "status": "error",
            "error": {"code": "original-error"},
            "read": {
                "tool": "research.history",
                "arguments": {"task_id": "original-task", "after": 41, "limit": 1},
            },
            "call_read": {
                "tool": "research.history",
                "arguments": {"task_id": "original-task", "after": 40, "limit": 1},
            },
        }
    ]
    original = deepcopy(history)
    messages = SessionPrompt({}, history, SkillRegistry()).messages("", [], [])
    frame = json.loads(messages[1]["content"])
    item = frame["recent_conversation"][0]
    assert frame["history_reader"]["tool"] == "research.history"
    assert "next_after" in frame["history_reader"]["instructions"]
    assert item["call_event_id"] == 41
    assert item["event_id"] == 42 and item["generation"] == 3
    assert item["error"] == {"code": "original-error"}
    assert "read" not in item and "call_read" not in item
    assert history == original
