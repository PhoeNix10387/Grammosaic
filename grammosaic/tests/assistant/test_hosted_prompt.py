import asyncio
import json
from types import SimpleNamespace

from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.hosted_prompt import HostedPrompt, hosted_conversation
from grammosaic.assistant.workflows.runner import Decision
from grammosaic.platform.model_requests import ModelResponseError
from tests.fixtures.assistant.advice import driver


def render(prompt, state, question="First question"):
    return prompt.render(dict(state), "guidance", question, None)


def test_new_receipts_only_and_reopening_after_tools_and_stage_transition():
    handles = EvidenceHandles()
    prompt = HostedPrompt({}, [], None, {}, handles)
    frame = {"current_work": {"job": "pending"}, "measurement": "Original definition"}
    start = render(prompt, frame)
    assert [item["role"] for item in start] == ["system", "developer", "user"]
    calls = [{"type": "function_call", "name": "read", "call_id": f"call-{n}",
              "arguments": json.dumps({"row": n})} for n in range(2)]
    prompt.extend(calls)
    for n in (1, 0):
        prompt.append_output(f"call-{n}", {"status": "ok", "value": f"original-row-{n}"})
    frame["current_work"] = {"job": "ready"}
    step = render(prompt, frame)
    assert [msg.get("call_position") for msg in step if msg.get("call_id")] == [2, 1]
    assert all(msg.get("type") != "function_call" for msg in step)
    assert "First question" not in str(step) and "Original definition" not in str(step)
    assert "ready" in step[0]["content"]
    prompt.extend([{"type": "function_call", "name": "finish", "call_id": "done", "arguments": "{}"}])
    prompt.append_output("done", {"disposition": "continue"})
    prompt.handoff(0, [], "task1", 1)
    latest = render(prompt, {**frame, **prompt.frame})
    assert "original-row" not in str(latest) and "continue" in str(latest)
    resumed = HostedPrompt({}, [], None, prompt.state, handles)
    assert render(resumed, {**frame, **prompt.frame}, "Why?") == [{"role": "user", "content": "Why?"}]


def test_corrected_state_transmits_changed_records_removals_and_order():
    prompt = HostedPrompt({}, [], None, {}, EvidenceHandles())
    def make(*records):
        return {"research_memory": {"entries": [{"id": k, "text": v} for k, v in records]}}
    render(prompt, make(("a", "unrelated"), ("b", "former judgment"), ("c", "withdrawn")))
    changed = render(prompt, make(("b", "expert correction"), ("a", "unrelated")))
    delta, = json.loads(changed[0]["content"])["research_state_changes"]
    assert delta["upsert"] == [{"id": "b", "text": "expert correction"}]
    assert delta["order"] == [["b"], ["a"]] and delta["remove_keys"] == [["c"]]
    assert "unrelated" not in str(changed) and "former judgment" not in str(changed)
    assert "expert correction" not in str(prompt.state)
    assert render(prompt, make(("b", "expert correction"), ("a", "unrelated"))) == []


def test_compaction_reissues_the_current_selected_rows_and_decision_not_the_old_turn():
    state = {
        "current_request": {"task_id": "task"},
        "requested_reads": [{"selection": {"members": 408}, "result_ref": "E12#/rows"}],
        "selected_recommendation": {"text": "compare the two groups"},
        "research_state": {"requirements": [{"id": "scope", "text": "six orders"}]},
        "recent_conversation": [{"text": "obsolete denominator"}],
    }
    prompt = HostedPrompt({}, [], None, {}, EvidenceHandles())
    render(prompt, state)
    assert render(prompt, state) == []
    prompt.state["compacted"] = True
    delta = str(render(prompt, state))
    assert "408" in delta and "E12#/rows" in delta and "two groups" in delta
    assert "six orders" in delta and "obsolete denominator" not in delta
    assert render(prompt, state) == []


def test_hosted_web_directory_defers_unread_links_but_keeps_assigned_sources():
    prompt = HostedPrompt({}, [], SkillRegistry(), {}, EvidenceHandles())
    hit = {
        "tool": "literature.web",
        "result_ref": "E1",
        "source": {"title": "A", "url": "https://example.org/text"},
        "reading": {"call_id": "transport", "scope": "search_snippet"},
    }
    opened = {**hit, "result_ref": "E2", "reading": {"scope": "citation_only"}}
    cited = {
        **hit,
        "result_ref": "E3",
        "available_for_writing": True,
        "reading": {"scope": "page_read"},
    }
    retained = {**opened, "result_ref": "E4", "retained_in_workspace": True}
    messages = prompt.messages("guidance", [], [hit, opened, cited, retained])
    frame = json.loads(messages[1]["content"])["research_context"]
    assert frame["saved_evidence"] == [cited, retained]
    assert frame["source_recovery"]["tool"] == "evidence.sources"
    render(prompt, frame)
    follow = HostedPrompt({}, [], None, prompt.state, EvidenceHandles())
    follow_frame = {"saved_evidence": []}
    follow._locate_evidence(follow_frame)
    assert follow_frame["source_recovery"] == frame["source_recovery"]


def test_thread_skips_seen_receipts_but_not_new_locations_or_citation_scope():
    handles = EvidenceHandles()
    first = HostedPrompt({}, [], SkillRegistry(), {}, handles)
    entry = {"result_ref": "E1", "tool": "code.execute", "status": "ok"}
    first.extend([{"type": "function_call", "name": "code__execute",
                   "call_id": "compute", "arguments": "{}"}])
    first.append_output("compute", {**entry, "data": {"text": "the original contents"}})
    first.messages("guidance", [], [entry])
    assert "original contents" not in str(first.state)

    follow = HostedPrompt({}, [], SkillRegistry(), first.state, handles)
    location = {**entry, "result_ref": "E1#/data/table"}
    host = {"tool": "variables.source", "result_ref": "E2"}
    frame = {"saved_evidence": [entry, location, host]}
    follow._locate_evidence(frame)
    assert frame["saved_evidence"] == [location, host]
    citation = {**entry, "available_for_writing": True, "reading": {"scope": "abstract_only"}}
    frame = {"saved_evidence": [citation]}
    follow._locate_evidence(frame)
    assert frame["saved_evidence"][0]["reading"] == citation["reading"]
    for state in ({}, {**first.state, "compacted": True}):
        rebuilt = HostedPrompt({}, [], SkillRegistry(), state, EvidenceHandles())
        frame = {"saved_evidence": [entry]}
        rebuilt._locate_evidence(frame)
        assert frame["saved_evidence"] == [entry]


def test_compaction_reopens_sources_without_replaying_search_results():
    from grammosaic.assistant.workflows.hosted_prompt import HostedConversation

    class Client:
        async def respond(self, **kwargs):
            return {}, {"codex_context_compacted": True}

    handles = EvidenceHandles()
    prompt = HostedPrompt({}, [], SkillRegistry(), {}, handles)
    entry = {"tool": "literature.web", "result_ref": "E1", "source": {"url": "https://example.org"}}
    messages = prompt.messages("guidance", [], [entry])
    saved = []
    conversation = HostedConversation(Client(), "alice", prompt, "high", None, lambda: None)
    conversation.save_state = saved.append
    conversation.handles = handles
    asyncio.run(conversation.respond(messages, [], None))
    follow = HostedPrompt({}, [], SkillRegistry(), saved[0], handles)
    restored = follow.messages("guidance", [], [])
    assert "evidence.sources" in str(restored)
    assert "example.org" not in str(restored)
    assert follow.messages("guidance", [], []) == []


def test_hosted_tool_menu_only_promises_controls_the_thread_can_honor():
    agent = driver()

    def tools_menu(hosted):
        functions, _, _ = agent.native_surface(hosted=hosted)
        return next(item for item in functions if item["name"] == "tools")

    menu = tools_menu(True)
    assert menu["parameters"]["required"] == ["names"]
    assert "keep_readings" not in json.dumps(menu)
    assert "keep_readings" in tools_menu(False)["parameters"]["properties"]


def test_compression_restores_the_selected_guide_and_its_sources_once():
    registry = SkillRegistry()
    frame = {"tool_discovery": "find tools", "capabilities": {"domains": ["samples"]}}
    prompt = HostedPrompt(frame, [], registry, {}, EvidenceHandles())
    guide = registry.load("materials", "sample-validation")
    url = guide["method_references"][0]["url"]
    first = prompt.messages("guidance", [guide], [])
    assert url in str(first)
    assert prompt.messages("guidance", [guide], []) == []
    prompt.state["compacted"] = True
    rebuilt = prompt.messages("guidance", [guide], [])
    assert rebuilt[0] == {"role": "system", "content": "guidance"}
    changes = json.loads(rebuilt[1]["content"])["research_state_changes"]
    values = {p["path"][0]: p["value"] for p in changes}
    assert values["capabilities"] == frame["capabilities"]
    assert values["tool_discovery"] == "find tools"
    active, = values["active_skills"]
    assert active["content"] == guide["content"]
    assert active["method_references"] == guide["method_references"]
    assert prompt.messages("guidance", [guide], []) == []


def _hosted_menu(agent):
    return {tool["name"]: tool["parameters"] for tool in agent.native_surface(hosted=True)[0]}


def test_plain_delivery_keeps_suggestions_and_opens_only_the_selected_record():
    agent = driver()
    agent.brief_delivery = True
    agent.requirements.discoverable_tools.append("workspace.inquiry.save")
    menu = _hosted_menu(agent)
    reply = menu["finish"]
    assert reply["required"] == ["disposition"]
    assert set(reply["properties"]) == {"disposition", "text", "next_steps"}
    assert not {"DiscussionUpdate", "ReplyClaim", "ActivityUpdate"} & reply["$defs"].keys()
    assert menu["skill"]["required"] == ["name"]
    section = menu["skill"]["properties"]["part"]
    assert section["default"] == "entry"
    assert "sample-validation" in section["description"] and "regression" in section["description"]
    assert not agent.active_skills
    names = ["finish.direction", "library catalogue"]
    receipt = agent.apply(Decision(step={"kind": "tools", "names": names}))
    assert set(receipt["opened_tools"]) == {"finish.direction", "literature.catalogue"}
    decision = _hosted_menu(agent)["finish"]
    assert "direction" in decision["properties"] and "ReplyClaim" in decision["$defs"]
    assert "activity_update" not in decision["properties"]
    assert "worker_output" not in str(decision) and "LiteratureSynthesis" not in decision["$defs"]
    agent.close_stage_contracts()
    assert _hosted_menu(agent)["finish"] == reply
    agent.interrupted_work = {"original_task": "a"}
    assert "interrupted_work_disposition" in _hosted_menu(agent)["finish"]["properties"]
    agent.apply(Decision(step={"kind": "tools", "names": ["finish.report"]}))
    attached = _hosted_menu(agent)["finish"]
    assert "LiteratureSynthesis" in attached["$defs"]
    assert not {"direction", "activity_update"} & attached["properties"].keys()
    agent.apply(Decision(step={"kind": "tools", "names": ["finish.activity", "finish.direction"]}))
    combined = _hosted_menu(agent)["finish"]
    assert {"report", "activity_update", "direction"} <= combined["properties"].keys()
    agent.close_stage_contracts()
    closed = _hosted_menu(agent)["finish"]["properties"]
    assert not {"report", "activity_update", "direction"} & closed.keys()


def test_script_table_and_full_inputs_share_the_same_executor_with_scoped_permissions():
    agent = driver()
    existing = dict(agent.ctx.results)
    agent.offer_execution("script")
    assert "code__execute" not in _hosted_menu(agent)
    agent.requirements.discoverable_tools += ["code.execute", "code.edit", "code.workspace"]
    agent.offer_execution("table")
    table = _hosted_menu(agent)["code__execute"]
    assert table["required"] == ["title"]
    assert table["properties"]["files"]["items"] == {"$ref": "#/$defs/SourceTableInput"}
    assert "SourceTableInput" in table["$defs"] and "PredictionStudy" not in table["$defs"]
    agent.close_stage_contracts()
    assert "code__execute" not in _hosted_menu(agent)
    agent.apply(Decision(step={"kind": "tools", "names": ["code.edit", "code.execute"]}))
    script = _hosted_menu(agent)["code__execute"]
    required = {
        "workspace_entry", "workspace_snapshot", "inherit_inputs_from_run_id", "science_choices"
    }
    assert required <= script["properties"].keys()
    assert not {"files", "assessment"} & script["properties"].keys()
    assert "SourceTableInput" not in script["$defs"]
    receipt = agent.apply(Decision(step={"kind": "tools", "names": ["code execution"]}))
    assert "code.execute" in receipt["opened_tools"]
    full = _hosted_menu(agent)["code__execute"]
    bindings = {"SourceTableInput", "UploadInput", "CommonSampleInput", "PredictionStudy"}
    assert bindings <= full["$defs"].keys()
    agent.offer_execution("script")
    assert _hosted_menu(agent)["code__execute"] == full
    assert agent.ctx.results == existing


def test_reading_documentation_cannot_accept_an_unused_object_query():
    agent = driver()
    agent.requirements.allowed_tools = ["variables.read", "variables.source"]
    menu = _hosted_menu(agent)
    assert set(menu["variables__source"]["properties"]) == {"ids", "document_id", "section_id"}
    assert menu["variables__read"]["required"] == ["ids"]
    assert menu["variables__read"]["properties"]["for_table"]["default"] is False
    native = {fn["name"]: fn for fn in agent.native_surface()[0]}["variables__read"]
    assert native["strict"]
    assert set(native["parameters"]["required"]) == {"ids", "lookup_objects", "for_table"}


def test_evidence_addresses_retain_meaning_across_new_tasks():
    handles = EvidenceHandles()
    evidence = lambda ref: {"result_ref": ref, "status": "ok", "data": {}, "tool": "code.artifact"}
    handles.register(evidence("result:first"))
    snapshot = handles.thread_addresses()
    new_handles = EvidenceHandles()
    new_handles.restore_addresses(snapshot)
    new_handles.register(evidence("result:second"))
    assert new_handles.decode("E1#/data") == "result:first#/data"
    assert new_handles.decode("E2") == "result:second"
    assert "E2" not in snapshot["locations"]
    assert "unissued" not in new_handles.locations


def test_detached_receipts_restore_effective_inputs_and_script_without_replaying_calls():
    submitted = {"code": "print('original script')\n" * 20, "temporary": True}
    effective = {"code": submitted["code"], "language": "python"}
    result = {"tool": "code.execute", "status": "ok", "input": effective,
              "data": {"value": {"id": "run", "code": submitted["code"], "estimate": 0.5}}}
    for interrupted in (False, True):
        surface = HostedPrompt({"current_request": {"text": "Compare"}}, [], SkillRegistry(), {}, EvidenceHandles())
        surface.messages("guidance", [], [])
        surface.extend([{"type": "function_call", "name": "code__execute",
                         "call_id": "c1", "arguments": json.dumps(submitted)}])
        surface.append_output("c1", result, submitted=submitted)
        linked, = surface.messages("guidance", [], [])
        short = json.loads(linked["output"])
        assert short["input_from_call"] == "c1"
        assert short["data"]["value"]["submitted_fields_from_call"]["fields"] == ["code"]
        assert "original script" not in str(linked)
        if interrupted:
            surface.resume_after_interjection()
        rebuilt = surface.recover([])
        key = "original_task_operation_receipts" if interrupted else "completed_operations"
        receipt, = json.loads(rebuilt[-1]["content"])[key]
        assert receipt["outcome"] == result
        assert "temporary" not in str(rebuilt)
        assert all("type" not in item for item in rebuilt)
        surface.extend([])
        assert "original script" not in str(surface.messages("guidance", [], []))


def test_seen_writing_source_keeps_reading_scope_without_resending_the_passage():
    from grammosaic.assistant.tasks.writing_sources import source_entries

    result = {"result_ref": "E1", "tool": "web.fetch", "status": "ok", "data": {"value": {
        "title": "Study", "url": "https://example.org/study", "passages": ["A single passage."],
    }}}
    entry = source_entries({"E1": result})["E1"]
    prompt = HostedPrompt({}, [], SkillRegistry(), {}, EvidenceHandles())
    prompt.extend([{"type": "function_call", "name": "web__fetch", "call_id": "fetch", "arguments": "{}"}])
    prompt.append_output("fetch", result)
    messages = prompt.messages("guidance", [], [entry])
    frame = json.loads(messages[1]["content"])["research_context"]
    saved, = frame["saved_evidence"]
    assert saved["result_ref"] == "E1" and saved["available_for_writing"]
    assert saved["reading_kind"] == "web_source"
    assert saved["reading"]["scope"] == "page_read"
    assert saved["reading"]["work_coverage"] == "unverified"
    assert str(messages).count("A single passage.") == 1


def test_scoped_expert_revision_reaches_a_followup_without_reselecting_the_object():
    handles = EvidenceHandles()
    target = {"kind": "material", "id": "original"}

    def state(version, text, question, **extra):
        return {
            "_user_followup": True,
            "current_request": {"source": "actual_user_message", "text": question},
            "research_state": {"requirements": [
                {"id": "rule", "version": version, "text": text, "targets": [target]},
                {"id": "other", "version": 1, "text": "different material",
                 "targets": [{"kind": "material", "id": "unrelated"}]},
            ]},
            **extra,
        }

    opening = state(1, "first interpretation", "What is this?",
                    references=[{"kind": "material", "material_id": "original"}])
    first = HostedPrompt(opening, [], SkillRegistry(), {}, handles)
    assert "different material" not in str(first.messages("guidance", [], []))
    follow = state(2, "corrected interpretation", "And now?", previous_subject={
        "task_id": "previous", "generation": 1, "targets": [target], "record_ids": [],
    })
    revised = HostedPrompt(follow, [], SkillRegistry(), first.state, handles)
    receipt = revised.messages("guidance", [], [])
    changes = json.loads(receipt[0]["content"])["research_state_changes"]
    update = next(item for item in changes if item["path"] == ["research_state", "requirements"])
    assert update["upsert"] == follow["research_state"]["requirements"][:1]
    assert "different material" not in str(receipt)
    assert receipt[-1] == {"role": "user", "content": "And now?"}


def test_shared_replies_rebuild_on_compaction_and_thread_loss():
    prompt = HostedPrompt({}, [], SkillRegistry(), {}, EvidenceHandles())
    prompt.messages("guidance", [], [])
    prompt.frame["resume_original_work"] = {
        "answered_followups": [
            {"task_id": "same", "question": "原话", "reply": "同一会话答复",
             "reply_read": {"tool": "research.history", "arguments": {"task_id": "same"}}},
            {"task_id": "elsewhere", "reply": "单独交付"},
        ],
    }
    prompt.shared_replies.add("same")
    delta = str(prompt.messages("guidance", [], []))
    assert "同一会话答复" not in delta and "单独交付" in delta and "reply_read" in delta
    assert "同一会话答复" in str(prompt.recover([]))
    prompt.shared_replies.add("same")
    prompt.state["compacted"] = True
    assert "同一会话答复" in str(prompt.messages("guidance", [], []))
    assert prompt.messages("guidance", [], []) == []


def test_missing_thread_restores_current_work_without_resubmitting_a_finished_operation():
    requests = []
    writes = []

    class Client:
        async def respond(self, **request):
            requests.append(request["input"])
            if len(requests) == 2:
                raise ModelResponseError("lost thread", code="conversation_not_found")
            return {}, {}

    async def drive():
        factory = hosted_conversation({}, writes.append, EvidenceHandles(),
                                      restart_thread=lambda: True, read_branch=lambda: [])
        async with factory(Client(), SimpleNamespace(owner="alice"), frame={
            "current_request": {"text": "Revise my original script"},
            "completed_work": {"saved_work": ["run:previous"]},
        }, history=[], skills=SkillRegistry(), thinking="low", saved=None, check_active=lambda: None) as turn:
            def messages():
                return turn.surface.messages("Use the saved inputs", [], [])
            await turn.respond(messages(), [], None)
            turn.surface.extend([{"type": "function_call", "name": "code.execute",
                                  "call_id": "c1", "arguments": "{}"}])
            turn.surface.append_output("c1", {"result_ref": "run:revised", "status": "ok"})
            await turn.respond(messages(), [], None)

    asyncio.run(drive())
    assert len(requests) == 3 and len(writes) == 2
    assert len(requests[1]) == 1 and requests[1][0]["type"] == "function_call_output"
    rebuilt = requests[2]
    assert sum(m.get("role") == "user" and m["content"] == "Revise my original script" for m in rebuilt) == 1
    assert "run:previous" in str(rebuilt)
    assert not any("type" in message for message in rebuilt)
    assert json.loads(rebuilt[-1]["content"])["completed_operations"] == [
        {"operation": "code.execute", "outcome": {"result_ref": "run:revised", "status": "ok"}}]
