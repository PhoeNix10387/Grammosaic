"""Staged recommendations use the ordinary task, history and user-message boundaries."""

import asyncio
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.context import worker_context
from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.session import (
    SessionPrompt,
    recent_history,
)
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskOut, TaskResult, TaskStore
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.delivery import NextStepDraft, Report
from grammosaic.assistant.workflows.runner import ResearchAgent
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.task_history import HistoryRead, read_history
from grammosaic.research.user_messages import read_user_message
from grammosaic.research.workbench.state import CreateResearch
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.assistant.native import current_frame, native_parameters, response
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def operation(**fields):
    return {"operation_id": str(uuid4()), **fields}


def start(store, research, question, **fields):
    return store.command(
        "alice",
        research["id"],
        "start",
        StartTask(**operation(expected_version=research["version"], question=question, **fields)),
    )


def finish(*, disposition="answer", text="Here is what the material can establish.", **fields):
    return response(
        {
            "step": {
                "kind": "finish",
                "disposition": disposition,
                "text": text,
                "report": None,
                **fields,
            }
        }
    )


def recommendation(references=()):
    return {
        "title": "Check coding",
        "reason": "The two coding rules may refer to different constructions.",
        "message": "Find candidate measurements and compare their coding rules.",
        "references": list(references),
    }


def test_discussion_keeps_order_and_scope_when_the_later_option_is_preferred(tools):
    research = tools.service.command("alice", "create", CreateResearch(**operation()))
    ctx = tools.begin("alice", research["id"])
    agent = ResearchAgent(tools, ctx)
    broad = {
        **recommendation(),
        "title": "看有无",
        "message": "先讨论有无，不计算。",
        "sketch": {"scope": "两项都有记录的语言", "groups": ["两种都有", "只见一种", "两种都没有"]},
    }
    narrow = {
        **recommendation(),
        "title": "看形式",
        "message": "只讨论形式。",
        "sketch": {"scope": "两种冠词都存在的语言", "from_group": "两种都有", "preferred": True},
    }
    reply = TaskResult.model_validate(
        asyncio.run(
            agent.run(
                None,
                {},
                saved=[
                    finish(
                        text="看有无和看形式的范围不同。",
                        next_steps=[broad, narrow],
                    )
                ],
            )
        )
    )
    first, second = reply.next_steps
    assert first.title == "看有无" and first.sketch.groups == broad["sketch"]["groups"]
    assert second.sketch.from_group == first.sketch.groups[0] and second.sketch.preferred
    assert second.message == narrow["message"]
    assert reply.direction is None and not reply.claims


def test_initial_interest_delivers_editable_advice_without_discovery_or_a_followup_task(
    tools, monkeypatch
):
    research = tools.service.command(
        "alice", "create", CreateResearch(**operation(question="Kinship and possession"))
    )
    runtime = AssistantRuntime(tools.service, tools.config)
    request = "我想研究亲属组织与领属表达。"
    task = start(runtime.store, research, request, origin="initial_question")
    advice = recommendation()
    calls = []
    submitted = []

    class Client:
        async def respond(self, **kwargs):
            calls.append(kwargs)
            assert len(calls) == 1
            return (
                finish(
                    text="先区分结构类型和社会范畴。目前变量可用性有待核查。",
                    next_steps=[advice],
                ),
                {},
            )

        async def close(self):
            pass

    runtime.client_factory = Client
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args))
    try:
        runtime._execute("alice", research["id"], task)
        saved = TaskOut.model_validate(runtime.store.get("alice", research["id"], task["id"]))
        assert saved.status == "succeeded", saved.error
        assert saved.result.disposition == "answer"
        assert saved.result.next_steps[0].model_dump(mode="json") == advice
        assert saved.result.candidate_groups == []
        assert len(calls) == 1
        finish_tool = next(t for t in calls[0]["tools"] if t["name"] == "finish")
        offered = list(finish_tool["parameters"]["properties"])
        assert offered.index("next_steps") < offered.index("text")
        assert not submitted
        assert len(runtime.store.list("alice", research["id"])) == 1
        assert tools.service.get("alice", research["id"])["delegations"] == []
        receipts = runtime.store.artifacts("alice", research["id"], task["id"])
        assert not any(receipt["tool"].startswith("variables.") for receipt in receipts.values())
        messages = runtime.store.events("alice", research["id"], task["id"])
        initial = next(event for event in messages if event["kind"] == "message")
        assert initial["data"]["source"] == "initial_question"
        assert initial["data"]["text"] == request
    finally:
        runtime.close()


def test_choices_attach_the_actual_table_positions_files_and_chart_marks_across_turns(tools):
    research = tools.service.command("alice", "create", CreateResearch(**operation()))
    rid = research["id"]
    store = TaskStore(tools.service, tools.config)
    parent = start(store, research, "Which comparison?")
    handles = EvidenceHandles()

    def save(tool, value):
        ref = f"result:{uuid4()}"
        receipt = {
            "status": "ok", "result_ref": ref, "tool": tool, "input": {}, "data": {"value": value}
        }
        assert store.write(parent["id"], 1, "tool", {}, artifact=receipt)
        handles.register(receipt)
        return handles.encode(compact(receipt))

    sha = "a" * 64
    files = save("research.files", {"files": [
        {"filename": "terms.csv", "id": i, "sha256": sha} for i in ("old-copy", "new-copy")
    ]})["data"]["value"]["files"]
    workbook = save("research.files", {
        "file": {"id": "book", "filename": "terms.xlsx", "sha256": sha},
        "sheet": "Terms", "rows": [["one"]], "columns": ["term"],
    })["data"]["value"]
    page = save("research.files", {
        "file": {"id": "new-copy", "filename": "terms.csv", "sha256": sha},
        "format": "csv", "columns": ["term", "note"], "offset": 8,
        "rows": [["A", ""], ["B", "not observed"]],
    })["data"]["value"]
    run = save("code.execute", {
        "id": "run", "status": "succeeded",
        "artifacts": [{"name": "groups.csv"}, {"name": "counts.csv"}],
        "saved_tables": [{"name": "counts.csv", "row_indices": [0, 1], "rows": [[6], [5]]}],
    })["data"]["value"]
    table = save("code.artifact", {
        "run_id": "run", "name": "groups.csv",
        "selection": {"row_indices": [8, 3], "columns": ["value"], "rows": [[2], [7]]},
    })
    marks = save("code.artifact", {
        "run_id": "run", "name": "groups.view.json",
        "visual_selection": {"items": [{"id": key, "sources": []} for key in ("east", "west")]},
    })
    next_ctx = tools.begin("alice", rid)
    agent = ResearchAgent(tools, next_ctx)
    draft = recommendation([
        files[0]["attach_ref"], files[1]["attach_ref"], workbook["attach_ref"],
        run["saved_tables"][0]["attach_ref"], run["artifacts"][1]["attach_ref"],
        table["result_ref"], table["data"]["value"]["selection_ref"],
        marks["result_ref"], page["page_rows_ref"], page["page_rows_ref"] + "/1/1",
        "result:not-issued",
    ])
    restored = EvidenceHandles()
    restored.restore_addresses(handles.thread_addresses())
    response = agent.next_step_recommendation(NextStepDraft(**restored.decode_inputs(draft)))
    old, new, sheet, counts, rows, figure, records, cell = response["references"]
    assert [old, new] == [
        {"kind": "upload", "file_id": i, "sha256": sha} for i in ("old-copy", "new-copy")
    ]
    assert sheet == {"kind": "upload", "file_id": "book", "sha256": sha, "sheet": "Terms"}
    assert counts["artifact_name"] == "counts.csv" and counts["run_id"] == "run"
    assert rows["artifact_name"] == "groups.csv" and rows["row_indices"] == [8, 3]
    assert figure["selection_ids"] == ["east", "west"]
    assert records == {**new, "row_indices": [8, 9]}
    assert cell == {**new, "row_indices": [9], "column": "note"}

    agent.handles.restore_addresses(handles.thread_addresses())
    start_ref = page["page_rows_ref"]
    again = recommendation([start_ref + "/1"])
    again["reason"] = (
        f"Read [the second]({start_ref}/1) and [the first]({start_ref}/0) side by side."
    )
    again["message"] = f"Compare [the first]({start_ref}/0) with [this note]({start_ref}/1/1)."
    selected = agent.next_step_recommendation(NextStepDraft(**agent.handles.decode_inputs(again)))
    assert selected["reason"] == "Read the second and the first side by side."
    assert selected["message"] == "Compare the first with this note."
    assert selected["references"] == [{**new, "row_indices": [9, 8]}, cell]


def test_native_finish_restores_original_references_and_send_preserves_user_edits(tools):
    research = tools.service.command("alice", "create", CreateResearch(**operation()))
    research_id = research["id"]
    refs = [
        {
            "kind": "variable",
            "concept": None,
            "measurement": {
                "id": identity,
                "sha256": tools.service.evidence.cards[identity]["sha256"],
            },
        }
        for identity in ("grambank:GB059", "grambank:GB020")
    ]

    store = TaskStore(tools.service, tools.config)
    original = start(store, research, "Read this measurement", references=[refs[0]])
    receipt = {
        "status": "ok",
        "tool": "workspace.reference",
        "input": {},
        "result_ref": "result:original-reference",
        "data": {"value": {"request": refs[1]}},
    }
    assert store.write(original["id"], 1, "reference_read", {}, artifact=receipt)
    ctx = tools.begin("alice", research_id)
    ctx.task_id, ctx.task_generation = original["id"], 1
    ctx.references = original["references"]
    agent = ResearchAgent(tools, ctx)
    parameters = native_parameters(agent, "finish")
    reference_parameter = parameters["$defs"]["NextStepDraft"]["properties"]["references"]
    assert reference_parameter["items"]["type"] == "string"
    assert "ExplorationReference" not in parameters["$defs"]

    located = recommendation([
        "attachment:1",
        "attachment:99",
        receipt["result_ref"],
        receipt["result_ref"] + "#/data/missing",
        receipt["result_ref"] + "#/data/value/request",
    ])
    alternative = {
        **located,
        "title": "Compare samples",
        "reason": "The designs may cover different observations.",
        "message": "Compare only the sample definitions of these two designs.",
    }
    result = asyncio.run(agent.run(None, {}, saved=[finish(next_steps=[located, alternative])]))
    assert receipt["result_ref"] in ctx.loaded_evidence_refs
    result = TaskResult.model_validate(result).model_dump(mode="json")
    assert result["next_steps"] == [{**step, "references": refs} for step in (located, alternative)]
    assert store.write(original["id"], 1, "result", result, status="succeeded")

    question = "  继续\n"
    body = StartTask(
        **operation(
            expected_version=research["version"],
            question=question,
            parent_id=original["id"],
            recommendation_index=1,
            references=result["next_steps"][1]["references"],
        )
    )
    followup = store.command("alice", research_id, "start", body)
    assert followup["recommendation_index"] == 1
    assert (
        next(t for t in store.list("alice", research_id) if t["id"] == followup["id"])[
            "recommendation_index"
        ]
        == 1
    )
    assert store.command("alice", research_id, "start", body)["id"] == followup["id"]
    assert len(store.list("alice", research_id)) == 2
    with store.database.session() as session:
        row = session.get(TaskRow, followup["id"])
        message = read_user_message(session, row)
        opening = worker_context(ctx, row.payload, "ignored", message, {}, [])
    assert message.text == question
    assert [ref.request.model_dump(mode="json") for ref in message.references] == refs
    assert followup["parent_id"] == original["id"]
    selected = {
        "task_id": original["id"],
        "generation": original["generation"],
        "index": 1,
        "suggestion": result["next_steps"][1],
        "source": "assistant",
        "historical_context_only": True,
    }
    messages = SessionPrompt(opening, [], agent.skills).messages("Synthetic guidance", [], [])
    assert current_frame(messages)["selected_recommendation"] == selected
    assert messages[-1] == {"role": "user", "content": question}

    history = recent_history(tools.service, "alice", research_id, followup["id"])
    previous = next(item for item in history if item["kind"] == "result")
    assert previous["task_id"] == original["id"]
    assert previous["historical_context_only"]
    assert previous["next_steps"] == result["next_steps"]
    detailed = read_history(
        tools.service, "alice", research_id, HistoryRead(task_id=original["id"])
    )
    assert detailed["items"][-1]["reply"]["next_steps"] == result["next_steps"]

    assert store.write(followup["id"], 1, "started", {}, status="running")
    ctx = tools.begin("alice", research_id)
    ctx.task_id, ctx.task_generation = followup["id"], 1
    denied = tools.call(
        ctx,
        "workspace.delegation.start",
        operation(authorization_excerpt=result["next_steps"][1]["message"]),
    )
    assert denied.error.code == "invalid_authorization"

    assert store.write(followup["id"], 1, "error", {"message": "Synthetic error"}, status="failed")
    failed = store.get("alice", research_id, followup["id"])
    with store.database.session() as session:
        parent = session.get(TaskRow, original["id"])
        parent.payload = {**parent.payload, "result": {**result, "next_steps": []}}
        session.commit()
    retry = store.command(
        "alice",
        research_id,
        "continue",
        TaskCommand(**operation(expected_version=failed["version"])),
        followup["id"],
    )
    with store.database.session() as session:
        row = session.get(TaskRow, retry["id"])
        assert row.payload["session_context"]["selected_recommendation"] == selected


def test_history_retains_suggestion_origin_only_for_the_selected_send(tools):
    study = tools.service.command("alice", "create", CreateResearch(**operation()))
    store = TaskStore(tools.service, tools.config)
    item = recommendation()
    original = start(store, study, "What can we compare?")
    store.write(original["id"], 1, "result", {"text": "One comparison is ready.", "next_steps": [item]},
                status="succeeded")
    words = item["message"]
    for text, expected in ((words, "assistant_suggestion"), ("Use only this region.", "edited_assistant_suggestion"),
                           (words, None)):
        options = {"parent_id": original["id"], "recommendation_index": 0} if expected else {}
        sent = start(store, study, text, **options)
        store.write(sent["id"], 1, "result", {"text": "Done."}, status="succeeded")
        later = start(store, study, "What changed?", parent_id=sent["id"])
        for items in (recent_history(tools.service, "alice", study["id"], later["id"]),
                      read_history(tools.service, "alice", study["id"], HistoryRead(task_id=sent["id"]))["items"]):
            actual = next(i for i in items if i.get("task_id") == sent["id"] and i["kind"] == "message")
            assert actual["text"] == text
            assert actual["source"] == "user_request"
            assert actual.get("wording_source") == expected
        store.write(later["id"], 1, "result", {"text": "Done."}, status="succeeded")


def test_selected_recommendation_requires_a_valid_completed_parent_in_the_same_study(tools):
    store = TaskStore(tools.service, tools.config)
    research, other = (
        tools.service.command("alice", "create", CreateResearch(**operation())) for _ in range(2)
    )
    parent = start(store, research, "Original discussion")
    unrelated = start(store, other, "Unrelated discussion")
    result = {"text": "The discussion is complete.", "next_steps": [recommendation()]}
    assert store.write(unrelated["id"], 1, "result", result, status="succeeded")

    with pytest.raises(ConflictError, match="已完成交付"):
        start(store, research, "继续", recommendation_index=0)
    with pytest.raises(ConflictError, match="已完成交付"):
        start(store, research, "继续", parent_id=parent["id"], recommendation_index=0)
    with pytest.raises(NotFoundError):
        start(store, research, "继续", parent_id=unrelated["id"], recommendation_index=0)
    assert store.write(parent["id"], 1, "result", result, status="succeeded")
    with pytest.raises(ConflictError, match="没有这条"):
        start(store, research, "继续", parent_id=parent["id"], recommendation_index=1)
    assert len(store.list("alice", research["id"])) == 1


def test_recommendations_do_not_change_delivery_requirements_or_running_state(tools):
    research = tools.service.command("alice", "create", CreateResearch(**operation()))
    ctx = tools.begin("alice", research["id"])
    agent = ResearchAgent(tools, ctx)
    draft = NextStepDraft.model_validate(recommendation())
    assert agent.finish_turn(Report(), "answer", [draft])["delivery"]["status"] == "partial"
    emitted = []
    agent.emit = lambda kind, data: emitted.append((kind, data))
    next_step = finish(disposition="continue", next_steps=[recommendation()])
    simple = response({"step": {"kind": "answer", "text": "One short answer."}})
    result = asyncio.run(agent.run(None, {}, saved=[next_step, simple]))
    assert result["text"] == "One short answer."
    assert "next_steps" not in result
    assert emitted and all("next_steps" not in data for _, data in emitted)

    foreign = NextStepDraft.model_validate(recommendation(["result:unknown#/data/value/reference"]))
    recovered = agent.finish_turn(Report(text="A local answer"), "answer", [foreign])
    assert recovered["text"] == "A local answer"
    assert recovered["next_steps"] == [recommendation()]

    ctx.task_id = "mandate-task"
    ctx.research["delegations"] = [
        {"task_id": ctx.task_id, "deliverable": "research", "status": "active"}
    ]
    local = agent.finish_turn(Report(text="A local answer within the mandate"), "answer", [draft])
    assert local["disposition"] == "answer"
    assert "next_steps" not in local


@pytest.mark.parametrize("user_text", ["Compare samples.", "Only compare the coastal sample."])
@pytest.mark.parametrize("visible_parent", [True, False])
def test_selected_advice_shares_only_the_exact_visible_wording(user_text, visible_parent):
    from copy import deepcopy
    from types import SimpleNamespace

    suggestion = {"title": "Compare", "reason": "Check sample differences.", "message": "Compare samples."}
    selection = {"task_id": "parent", "generation": 2, "index": 0, "suggestion": suggestion,
                 "source": "assistant", "historical_context_only": True}
    history = [{"task_id": "parent", "generation": 2 if visible_parent else 1, "event_id": 7,
                "kind": "result", "source": "assistant", "next_steps": [suggestion]}]
    opening = {"current_request": {"source": "actual_user_message", "text": user_text},
               "selected_recommendation": selection}
    saved = deepcopy((opening, history))
    prompt = SessionPrompt(opening, history, SimpleNamespace(catalogue=lambda: []))
    request = prompt.messages("guidance", [], [])
    frame = current_frame(request)
    selected = frame["selected_recommendation"]
    if visible_parent:
        assert selected["suggestion_from_event"] == 7 and "suggestion" not in selected
        shown = frame["recent_conversation"][0]["next_steps"][0]
    else:
        assert "suggestion_from_event" not in selected
        shown = selected["suggestion"]
        assert frame["recent_conversation"][0]["next_steps"] == [suggestion]
    assert shown["reason"] == suggestion["reason"]
    assert request[-1] == {"role": "user", "content": user_text}
    if user_text == suggestion["message"]:
        assert "message" not in shown and shown["message_from"] == "current_user_message"
    else:
        assert shown["message"] == suggestion["message"] and "message_from" not in shown
    assert (opening, history) == saved
