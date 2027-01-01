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


def test_fork_reuses_only_the_matching_script_just_read_on_this_thread():
    script = "print('estimate')\n"
    read = {"text_field": "code", "run_id": "source", "text": script, "start_line": 1}
    copy = {
        "source_run_id": "source", "name": "copy.py", "revision": "copy-1",
        "text": script, "start_line": 1, "read": {"tool": "code.workspace"},
    }

    def deliver(tool, value, **submitted):
        prompt.extend([{"type": "function_call", "call_id": "c", "name": tool}])
        prompt.append_output("c", {
            "tool": tool, "status": "ok", "data": {"value": value},
        }, submitted=submitted)
        output, = [m["output"] for m in render(prompt, {}) if "output" in m]
        return output["data"]["value"]

    prompt = HostedPrompt({}, [], None, {}, EvidenceHandles())
    assert deliver("code.workspace", copy, action="fork")["text"] == script
    assert deliver("code.read", read)["text"] == script
    forked = deliver("code.workspace", copy, action="fork")
    assert "text" not in forked and forked["text_unchanged_from_run"] == "source"
    assert forked["revision"] == "copy-1" and forked["read"] == copy["read"]
    assert copy["text"] == script
    # Retry in a fresh thread must include the original body, not a dangling reference.
    prompt.reset_thread([])
    assert next(m for m in render(prompt, {}) if "output" in m)["output"]["data"]["value"] == copy
    for changes in ({"text": script + "# edit"}, {"run_id": "different"}, {"text_field": "stdout"}):
        deliver("code.read", {**read, **changes})
        assert deliver("code.workspace", copy, action="fork")["text"] == script
    deliver("code.read", read)
    assert deliver("code.workspace", copy, action="read")["text"] == script
    deliver("code.read", read)
    prompt.state["compacted"] = True
    assert deliver("code.workspace", copy, action="fork")["text"] == script


def test_frozen_reads_relate_to_the_current_question_once_per_sample_without_rewriting_receipts():
    from grammosaic.assistant.tasks.discussion_scope import inquiry_readers

    def state(question, scenario):
        return {"inquiry": inquiry_readers({
            "focus": question,
            "pairings": [{
                "sample_ref": "sample.1",
                "basis": "adopted_scenario" if scenario else "original_sample",
                **({"scenario_ref": scenario} if scenario else {}),
            }],
        })}

    def observed(tool, sample="sample.1", **kwargs):
        return {
            "status": "ok", "tool": tool,
            "data": {"value": {
                "sample_ref": sample, "matching": {"selection": "default"}, **kwargs,
            }},
        }

    def step(frame, results):
        calls = [
            {"type": "function_call", "name": value["tool"], "call_id": f"read-{index}",
             "arguments": "{}"} for index, value in enumerate(results)
        ]
        prompt.extend(calls)
        for call, result in zip(calls, results, strict=True):
            prompt.append_output(call["call_id"], result)
        return [m["output"] for m in render(prompt, frame) if "output" in m]

    frame = state("first", "pairing.1")
    prompt = HostedPrompt({}, [], None, {}, EvidenceHandles())
    render(prompt, frame)
    original = observed("exploration.diagnose")
    aligned = observed("exploration.diagnose", matching={
        "selection": "frozen", "reused_from": {"scenario_ref": "pairing.1"},
    })
    unrelated = [observed("data.connections"), observed("exploration.sample", "sample.2"), aligned]
    replies = step(frame, [*unrelated, original, observed("exploration.sample")])
    assert [i for i, reply in enumerate(replies) if "pairing_scope" in reply] == [3]
    assert replies[3]["pairing_scope"] == {
        "computed_on": "sample.1", "question_id": "first",
        "adopted_scenario_not_applied": "pairing.1",
        "changes_read": {"tool": "exploration.pairing",
                         "arguments": {"view": "changes", "scenario_ref": "pairing.1"}},
    }
    assert original == observed("exploration.diagnose")
    other, = step(state("second", "pairing.2"), [observed("exploration.sample")])
    assert other["pairing_scope"]["question_id"] == "second"
    assert other["pairing_scope"]["adopted_scenario_not_applied"] == "pairing.2"
    assert "pairing_scope" not in step(state("second", None), [original])[0]
    assert "pairing_scope" not in step({}, [original])[0]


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
    assert step[0]["content"]["research_state_changes"] == [
        {"path": ["current_work", "job"], "value": "ready"}
    ]
    assert step[1]["output"]["value"] == "original-row-1"
    prompt.extend(
        [{"type": "function_call", "name": "finish", "call_id": "done", "arguments": "{}"}]
    )
    prompt.append_output("done", {"disposition": "continue"})
    prompt.handoff(0, [], "task1", 1)
    latest = render(prompt, {**frame, **prompt.frame})
    assert "original-row" not in str(latest) and "continue" in str(latest)
    resumed = HostedPrompt({}, [], None, prompt.state, handles)
    assert render(resumed, {**frame, **prompt.frame}, "Why?") == [
        {"role": "user", "content": "Why?"}
    ]


def test_cli_transports_structured_receipts_once_preserving_literal_text():
    text = '{"role":"user","word":"a\\nb"}'
    prompt = HostedPrompt({}, [], None, {}, EvidenceHandles())
    frame = {"inquiry": {"label": text}}
    start = json.loads(json.dumps(render(prompt, frame, question=text)))
    assert start[1]["content"]["research_context"]["inquiry"]["label"] == text
    assert start[2] == {"role": "user", "content": text}
    prompt.extend([{"type": "function_call", "name": "read", "call_id": "r", "arguments": "{}"}])
    result = {"rows": [{"text": text, "value": False, "count": 0, "note": None}],
              "result_ref": "evidence:preserve"}
    prompt.append_output("r", result)
    wire = json.dumps(render(prompt, frame))
    assert json.loads(wire)[0]["output"] == result


def test_corrected_state_transmits_changed_records_removals_and_order():
    prompt = HostedPrompt({}, [], None, {}, EvidenceHandles())
    def make(*records):
        return {"research_memory": {"entries": [{"id": k, "text": v} for k, v in records]}}
    render(prompt, make(("a", "unrelated"), ("b", "former judgment"), ("c", "withdrawn")))
    changed = render(prompt, make(("b", "expert correction"), ("a", "unrelated")))
    delta, = changed[0]["content"]["research_state_changes"]
    assert delta["upsert"] == [{"id": "b", "text": "expert correction"}]
    assert delta["order"] == [["b"], ["a"]] and delta["remove_keys"] == [["c"]]
    assert "unrelated" not in str(changed) and "former judgment" not in str(changed)
    assert "expert correction" not in str(prompt.state)
    assert render(prompt, make(("b", "expert correction"), ("a", "unrelated"))) == []


def test_reading_focus_changes_preserve_judgment_scope_and_expert_corrections():
    prompt = HostedPrompt({}, [], None, {}, EvidenceHandles())
    statement = {
        "id": "claim", "summary": "Applies only to paired societies",
        "qualification": "One language may have several societies",
        "targets": [{"kind": "code", "id": "run", "artifact_name": "all.csv"}],
        "source_readings": [{"ref": "E7"}], "read_by_id": True,
    }
    relation = "cites this object as evidence; the claim retains its own scope"

    def frame(row, **overrides):
        item = {**statement, **overrides}
        if row is not None:
            item["focus_relation"] = relation
            item["evidence_objects"] = [{**statement["targets"][0], "row_indices": [row]}]
        return {"research_memory": {"entries": [item]}}

    start = frame(0)
    memory = render(prompt, start)[1]["content"]["research_context"]["research_memory"]
    assert memory["entries"] == [statement]
    assert memory["record_links_in_focus"][0]["focus_relation"] == relation
    assert "evidence_objects" in start["research_memory"]["entries"][0]
    step, = render(prompt, frame(1))
    delta, = step["content"]["research_state_changes"]
    assert delta["path"] == ["research_memory", "record_links_in_focus"]
    link, = delta["upsert"]
    assert link["id"] == "claim"
    assert link["evidence_objects"][0]["row_indices"] == [1]
    assert statement["summary"] not in str(step["content"])
    corrected = {"summary": "Expert correction", "applicability": "review_required"}
    revised, = render(prompt, frame(1, **corrected))
    change, = revised["content"]["research_state_changes"]
    assert change["path"] == ["research_memory", "entries"]
    assert change["upsert"] == [{**statement, **corrected}]
    prompt.state["compacted"] = True
    refresh = str(render(prompt, frame(1, **corrected)))
    assert "Expert correction" in refresh and "review_required" in refresh
    assert "row_indices" in refresh and statement["summary"] not in refresh
    removed, = render(prompt, frame(None, **corrected))
    assert removed["content"]["research_state_changes"] == [
        {"path": ["research_memory", "record_links_in_focus"], "remove": True},
    ]


def test_large_record_positions_keep_the_denominator_without_widening_to_a_whole_chart():
    prompt = HostedPrompt({}, [], None, {}, EvidenceHandles())
    focus = {
        "run_id": "source",
        "artifact_name": "original.csv",
        "role": "records",
        "row_indices": list(range(58)),
        "reference_rows": list(range(93)),
    }
    target = {
        "kind": "code",
        "id": "figure",
        "artifact_name": "count.view.json",
        "selection_ids": ["subset"],
        "member_focus": focus,
    }
    record = {"id": "claim", "targets": [target]}
    state = {"research_memory": {"entries": [record]}}
    message = render(prompt, state)[1]
    [claim] = message["content"]["research_context"]["research_memory"]["entries"]
    [item] = claim["targets"]
    assert item["position"]["records"] == 58
    assert item["position"]["reference_records"] == 93
    assert item["record_read"]["arguments"] == {"record_id": "claim"}
    assert "row_indices" not in str(message)
    assert record["targets"][0]["member_focus"]["row_indices"] == list(range(58))


def test_selected_direction_survives_cli_delta_and_compaction_without_unsent_draft():
    handles = EvidenceHandles()
    prompt = HostedPrompt({}, [], None, {}, handles)
    render(prompt, {"current_work": {}})
    suggestion = {
        "title": "Do these units share a category?",
        "reason": "The summary counts domains alone.",
        "message": "Fit the extended model and replace my old table.",
        "references": [{"kind": "code", "run_id": "removed-file"}],
    }
    event = {"event_id": 42, "next_steps": [suggestion]}
    selection = {"suggestion_from_event": 42, "index": 0, "historical_context_only": True}
    frame = {
        "selected_recommendation": selection,
        "recent_conversation": [event],
        "references": [{"kind": "code", "run_id": "user-choice"}],
    }
    question = "请只讨论怎么解释这张表。"
    resumed = HostedPrompt({}, [], None, prompt.state, handles)
    change, request = render(resumed, frame, question)
    assert request == {"role": "user", "content": question}
    resumed.state["compacted"] = True
    for step in (change, *render(resumed, frame, question)):
        if step["role"] != "developer":
            continue
        view = str(step)
        assert suggestion["title"] in view and suggestion["reason"] in view
        assert "removed-file" not in view and suggestion["message"] not in view
        assert "user-choice" in view
    assert render(resumed, frame, question) == []
    assert "message" in event["next_steps"][0]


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


def test_role_update_on_a_persistent_thread_does_not_replay_the_study_or_lose_corrections():
    from grammosaic.assistant.workflows.research_guidance import research_instructions

    state = {
        "research_state": {
            "question": "Distribution of word orders",
            "requirements": [{"id": "unit", "text": "Retain dialect entries separately"}],
        },
        "recent_conversation": [{"text": "superseded question"}],
    }
    prompt = HostedPrompt({}, [], None, {}, EvidenceHandles())
    render(prompt, state)
    guide = research_instructions()

    def step():
        return prompt.render(dict(state), guide, "First question", None)

    assert step() == [{"role": "system", "content": guide}]
    assert step() == []
    prompt.state["compacted"] = True
    restored = step()
    assert [item["role"] for item in restored] == ["system", "developer"]
    assert restored[0]["content"] == guide
    assert "Distribution of word orders" in str(restored[1])
    assert "Retain dialect entries separately" in str(restored[1])
    assert "superseded question" not in str(restored)
    assert step() == []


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
    frame = messages[1]["content"]["research_context"]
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


def test_compaction_restores_authorized_page_directory_once_and_respects_removal():
    directory = {
        "reader": "evidence.page", "total": 1,
        "locations": [{
            "title": "Grammar.pdf", "source": {"kind": "upload", "id": "book"},
            "authorized_regions_on_pages": [17],
            "read_text": {"tool": "research.files", "arguments": {"file_id": "book"}},
        }],
    }
    prompt = HostedPrompt({"authorized_page_readings": directory}, [], SkillRegistry(), {},
                          EvidenceHandles())
    assert "Grammar.pdf" in str(prompt.messages("g", [], []))
    prompt.state["compacted"] = True
    restored = prompt.messages("g", [], [])
    changes = restored[1]["content"]["research_state_changes"]
    assert [p for p in changes if p["path"] == ["authorized_page_readings"]] == [
        {"path": ["authorized_page_readings"], "value": directory}
    ]
    assert prompt.messages("g", [], []) == []
    prompt.frame.pop("authorized_page_readings")
    prompt.state["compacted"] = True
    revoked = prompt.messages("g", [], [])
    assert "Grammar.pdf" not in str(revoked)
    assert {"path": ["authorized_page_readings"], "remove": True} in (
        revoked[1]["content"]["research_state_changes"]
    )


def test_returned_thread_uses_followup_sources_and_only_confirmed_receipt_positions():
    prompt = HostedPrompt({}, [], SkillRegistry(), {"seen_refs": ["E1"]}, EvidenceHandles())
    prompt.messages("g", [], [])
    side = HostedPrompt({}, [], SkillRegistry(), prompt.state, EvidenceHandles())
    side.messages("g", [], [{"tool": "literature.web", "result_ref": "E3",
                             "source": {"url": "https://example.org"}}])
    prompt.restore_cursor({**side.state, "seen_refs": ["E1", "E2"]})
    prompt.resume_after_interjection()
    assert prompt.has_sources and prompt.seen_refs == {"E1", "E2"}
    assert prompt.messages("g", [], []) == []
    prompt.restore_cursor({**prompt.state, "compacted": True})
    prompt.resume_after_interjection()
    assert not prompt.seen_refs
    restored = str(prompt.messages("g", [], []))
    assert "evidence.sources" in restored and "example.org" not in restored
    assert prompt.messages("g", [], []) == []
    prompt.restore_cursor({})
    assert not prompt.has_sources and not prompt.seen_refs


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
    guide = registry.load("materials", "sample-sensitivity")
    url = guide["method_references"][0]["url"]
    first = prompt.messages("guidance", [guide], [])
    assert url in str(first)
    assert prompt.messages("guidance", [guide], []) == []
    prompt.state["compacted"] = True
    rebuilt = prompt.messages("guidance", [guide], [])
    assert rebuilt[0] == {"role": "system", "content": "guidance"}
    changes = rebuilt[1]["content"]["research_state_changes"]
    values = {p["path"][0]: p["value"] for p in changes}
    assert values["capabilities"] == frame["capabilities"]
    assert values["tool_discovery"] == "find tools"
    active, = values["active_skills"]
    assert active["content"] == guide["content"]
    assert active["method_references"] == guide["method_references"]
    assert prompt.messages("guidance", [guide], []) == []


def _hosted_menu(agent):
    return {tool["name"]: tool["parameters"] for tool in agent.native_surface(hosted=True)[0]}


def test_new_question_needs_no_menu_and_ordinary_lookup_loads_no_judgment_forms():
    agent = driver()
    agent.brief_delivery = True
    agent.ctx.results.clear()
    agent.ctx.research = {"files": [], "analyses": []}
    agent.requirements.discoverable_tools = list(agent.tools.tools)
    compact = _hosted_menu(agent)["finish"]
    assert set(compact["properties"]) == {"disposition", "text", "direction", "next_steps"}
    open_only = compact["$defs"]["DiscussionUpdate"]
    assert set(open_only["required"]) == set(open_only["properties"]) == {"action", "text"}
    assert open_only["properties"]["action"]["const"] == "open"
    assert not {"AnalysisUse", "ReplyClaim", "FindingUse"} & compact["$defs"].keys()
    step = Decision(step={
        "kind": "finish", "disposition": "answer", "text": "已记下。",
        "direction": {"action": "open", "text": "词序和格标记相关吗？"},
    })
    assert step.step.direction.action == "open"
    agent.ctx.results.update({
        "definition": {"tool": "variables.read", "status": "ok"},
        "unavailable": {"tool": "code.artifact", "status": "error"},
    })
    assert _hosted_menu(agent)["finish"] == compact
    for names in (["finish.direction", "original observations"], ["edit inquiry"]):
        agent.apply(Decision(step={"kind": "tools", "names": names}))
        full = _hosted_menu(agent)["finish"]
        assert {"AnalysisUse", "ReplyClaim", "FindingUse"} <= full["$defs"].keys()
        assert "report" in full["properties"]
        agent.close_stage_contracts()
        assert _hosted_menu(agent)["finish"] == compact
    agent.discussion_objects.add("visualization")
    assert _hosted_menu(agent)["finish"] == compact
    agent.discussion_objects.add("analysis")
    assert _hosted_menu(agent)["finish"] == full


def test_linked_analysis_can_organize_findings_without_a_menu_or_a_second_round():
    agent = driver()
    agent.brief_delivery = True
    agent.requirements.discoverable_tools.extend(
        ["workspace.inquiry.save", "workspace.judgment.save"]
    )
    agent.discussion_objects.add("analysis")
    for _ in range(2):
        finish = _hosted_menu(agent)["finish"]
        assert {"direction", "report"} <= finish["properties"].keys()
        assert "instruction" in finish["$defs"]["FindingUse"]["properties"]
        assert "ReplyClaim" in finish["$defs"]
        assert not {"ActivityUpdate", "LiteratureSynthesis"} & finish["$defs"].keys()
        agent.close_stage_contracts()
    assert not agent.ctx.trace
    agent.requirements.background_delivery = True
    assert "direction" not in _hosted_menu(agent)["finish"]["properties"]


def test_named_groups_open_the_minimal_usable_inputs_and_explicit_names_restore_every_field():
    agent = driver()
    agent.requirements.discoverable_tools = list(agent.tools.tools)

    def request(*names):
        return agent.apply(Decision(step={"kind": "tools", "names": list(names)}))

    request("report", "save readings", "research questions", "save finding", "visualization",
            "source lookup table")
    first = _hosted_menu(agent)
    assert not {"code__edit", "code__workspace"} & first.keys()
    assert first["code__execute"]["properties"]["files"]["items"] == {
        "$ref": "#/$defs/SourceTableInput"
    }
    assert first["workspace__report__generate"]["required"] == ["report"]
    assert first["workspace__report__generate"]["properties"]["complete"]["enum"] == [False]
    assert first["research__record__save"]["properties"]["record_type"]["enum"] == ["finding"]
    assert "evidence" not in first["workspace__read"]["properties"]["part"]["enum"]
    assert "table" not in first["knowledge__save"]["$defs"]["ReadingDraft"]["properties"]
    assert "contributions" not in first["chart__save"]["$defs"]["ChartSettings"]["properties"]
    assert "comparison_refs" in first["chart__save"]["properties"]
    assert not {"workspace__inquiry__save", "workspace__judgment__save"} & first.keys()

    precise = ["workspace.report.generate", "knowledge.save", "workspace.read", "chart.save",
               "research.record.save", "code.execute"]
    expansion = request("report", "code execution", "research questions", *precise)
    assert set(precise) <= set(expansion["opened_tools"])
    full = _hosted_menu(agent)
    control = driver()
    control.requirements.allowed_tools = list(precise)
    contracts = _hosted_menu(control)
    for name in precise:
        key = name.replace(".", "__")
        assert first[key] != full[key] == contracts[key]
    request("report", "source lookup table", "save readings")
    assert full == _hosted_menu(agent)


def test_requested_groups_compose_and_script_and_source_inputs_survive_together():
    agent = driver()
    agent.requirements.discoverable_tools = list(agent.tools.tools)
    agent.apply(Decision(step={
        "kind": "tools",
        "names": ["reusable source files", "source lookup table", "save coding table"],
    }))
    menu = _hosted_menu(agent)
    fields = menu["code__execute"]["properties"]
    assert {"files", "workspace_entry", "workspace_snapshot"} <= fields.keys()
    assert "assessment" not in fields
    assert "table" in menu["knowledge__save"]["$defs"]["ReadingDraft"]["properties"]
    from grammosaic.assistant.workflows.research_guidance import (
        MISSINGNESS_SCOPE,
        research_instructions,
    )

    menu = agent.native_surface(hosted=True)[0]
    code = next(t for t in menu if t["name"] == "code__execute")
    assert "fresh_inputs" in code["description"]
    assert research_instructions().count(MISSINGNESS_SCOPE) == 1
    assert MISSINGNESS_SCOPE not in json.dumps(menu)
    assert MISSINGNESS_SCOPE not in agent.tools.tools["code.execute"].description


def test_mandate_guide_and_finish_follow_the_authorized_task_only():
    agent = driver()
    agent.brief_delivery = True
    mandate = {"id": "mandate", "task_id": "parent", "status": "active"}
    agent.ctx.research["delegations"] = [mandate]
    agent.interrupted_work = {"task_id": "parent"}

    def finish_description():
        return next(t["description"] for t in agent.native_surface(hosted=True)[0]
                    if t["name"] == "finish")

    agent.refresh_delegated_tools()
    assert not agent.active_skills
    assert "Plain text" in finish_description()
    assert "workspace.delegation.materials" not in agent.requirements.discoverable_tools

    agent.interrupted_work = None
    mandate["task_id"] = agent.ctx.task_id
    # Both saving a mandate and opening a resumed step refresh these instructions.
    agent.refresh_delegated_tools()
    agent.refresh_delegated_tools()
    assert [(s["id"], s["part"]) for s in agent.active_skills] == [("research", "delegation")]
    assert "workspace.delegation.materials" in agent.requirements.discoverable_tools
    assert "Plain text" not in finish_description()
    assert "explicit disposition" in finish_description()


def test_hosted_section_menu_comes_from_the_readers_visible_registry():
    agent = driver()
    skill = next(t for t in agent.native_surface(hosted=True)[0] if t["name"] == "skill")
    menu = skill["parameters"]["properties"]["part"]["description"]
    assert "worker" not in menu
    for item in agent.skills.catalogue():
        guide = f"{item['id']} ({item['part_summaries']['entry']})"
        sections = item["parts"][1:]
        if sections:
            guide += ": " + ", ".join(sections)
        assert menu.count(guide) == 1
        assert not any(item["part_summaries"][part] in menu for part in sections)
    assert not agent.skills.loaded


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
    assert "sample-sensitivity" in section["description"] and "regression" in section["description"]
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
    agent.offer_execution("source_table")
    table = _hosted_menu(agent)["code__execute"]
    assert table["required"] == ["title"]
    assert table["properties"]["files"]["items"] == {"$ref": "#/$defs/SourceTableInput"}
    assert "SourceTableInput" in table["$defs"] and "PredictionStudy" not in table["$defs"]
    agent.close_stage_contracts()
    assert "code__execute" not in _hosted_menu(agent)
    agent.apply(Decision(step={"kind": "tools", "names": ["reusable source files"]}))
    script = _hosted_menu(agent)["code__execute"]
    required = {
        "workspace_entry", "workspace_snapshot", "inherit_inputs_from_run_id", "science_choices"
    }
    assert required <= script["properties"].keys()
    assert not {"files", "assessment"} & script["properties"].keys()
    assert "SourceTableInput" not in script["$defs"]
    receipt = agent.apply(Decision(step={"kind": "tools", "names": ["code execution"]}))
    assert "code.execute" in receipt["opened_tools"]
    general = _hosted_menu(agent)["code__execute"]
    assert {"SourceTableInput", "UploadInput", "FrozenRunInput"} <= general["$defs"].keys()
    assert required <= general["properties"].keys()
    assert not {"assessment", "cases", "case_keys"} & general["properties"].keys()
    receipt = agent.apply(Decision(step={"kind": "tools", "names": ["code.edit", "code.execute"]}))
    assert "code.execute" in receipt["opened_tools"]
    full = _hosted_menu(agent)["code__execute"]
    bindings = {"SourceTableInput", "UploadInput", "CommonSampleInput", "PredictionStudy"}
    assert bindings <= full["$defs"].keys()
    agent.offer_execution("script")
    assert _hosted_menu(agent)["code__execute"] == full
    assert agent.ctx.results == existing


def _table_opening(*, selection=None, analyses=(), brief=True, computation=True):
    agent = driver()
    agent.brief_delivery = brief
    agent.ctx.results.clear()
    item = {"id": "file", "filename": "survey.csv", "purpose": "data"}
    agent.ctx.research = {"files": [item], "analyses": list(analyses)}
    agent.ctx.references = [{"kind": "upload", "request": {"file_id": "file", **(selection or {})}}]
    agent.reference_kinds = {"upload"}
    agent.requirements.allowed_tools = ["research.files"]
    if computation:
        agent.requirements.discoverable_tools = list(agent.tools.tools)
    reading = {"file": item, "complete_file": {"kind": "upload", "file_id": "file"}}
    agent.offer_opening_inputs({"requested_reads": [{
        "tool": "workspace.reference", "status": "ok", "data": {"value": reading},
    }]})
    return agent, reading


def test_whole_upload_can_be_read_alone_or_opened_with_its_execution_contract():
    agent, _ = _table_opening()
    assert "code__execute" not in _hosted_menu(agent)
    agent.apply(Decision(step={"kind": "tools", "names": ["code execution"]}))
    menu = _hosted_menu(agent)
    assert not {"code__workspace", "code__edit", "data__source_schema"} & menu.keys()
    narrow = menu["code__execute"]
    assert narrow["properties"]["files"]["items"]["$ref"] == "#/$defs/UploadInput"
    agent.apply(Decision(step={"kind": "tools", "names": ["code execution", "source data"]}))
    combined = _hosted_menu(agent)["code__execute"]
    assert {"SourceTableInput", "UploadInput"} <= combined["$defs"].keys()
    assert "FrozenRunInput" not in combined["$defs"]
    agent.apply(Decision(step={"kind": "tools", "names": ["code.execute"]}))
    full = _hosted_menu(agent)["code__execute"]
    assert {"FrozenRunInput", "PredictionStudy", "UploadInput"} <= full["$defs"].keys()


def test_upload_expands_for_a_partial_preview_and_preserves_an_explicit_selection():
    from grammosaic.assistant.tools.native_bindings import receipt_inputs

    agent, reading = _table_opening()

    def offer(**page):
        value = {**reading, "rows": [["a"], ["b"]], **page}
        receipt = {"tool": "research.files", "status": "ok", "data": {"value": value}}
        agent.offer_execution(*receipt_inputs(receipt, defer_upload=agent._defer_upload_execution))
        return "code__execute" in _hosted_menu(agent)

    assert not offer(total_rows=2)
    assert not offer(total_rows=200, lookup={"row_indices": [3, 40]})
    assert offer(total_rows=200, next_offset=2)
    assert offer(total_rows=2)
    for options in (
        {"selection": {"row_indices": [0]}}, {"selection": {"sheet": "Survey"}},
        {"analyses": [{"id": "prior"}]}, {"brief": False},
    ):
        selected, _ = _table_opening(**options)
        assert "code__execute" in _hosted_menu(selected)
    restricted, _ = _table_opening(computation=False)
    assert "code.execute" not in restricted.permitted_routes()
    assert "code__execute" not in _hosted_menu(restricted)


def test_new_source_calculation_exposes_usable_bindings_and_can_still_reuse_files():
    agent = driver()
    agent.requirements.discoverable_tools = list(agent.tools.tools)
    agent.ctx.results.clear()
    agent.ctx.research = {"files": [], "analyses": []}

    def request(*names):
        agent.apply(Decision(step={"kind": "tools", "names": list(names)}))
        return _hosted_menu(agent)

    menu = request("code execution", "source data")
    assert not {"code__workspace", "code__edit"} & menu.keys()
    narrow = menu["code__execute"]
    assert narrow["properties"]["files"]["items"]["$ref"] == "#/$defs/SourceTableInput"
    links = narrow["$defs"]["CalculationInput"]["properties"]
    assert not {"pairing_side", "row_indices"} & links.keys()
    assert "source_rows_column" in links
    assert "science_choices" in narrow["properties"]
    agent.close_stage_contracts()
    script = request("reusable source files")["code__execute"]
    assert "files" not in script["properties"]
    assert "case_keys" not in script["properties"]["repeat_run_id"]["description"]
    wider = request("code execution", "source data")["code__execute"]
    assert "workspace_entry" in wider["properties"]
    assert "SourceTableInput" in wider["$defs"]
    agent.close_stage_contracts()
    agent.ctx.research["analyses"] = [{"id": "prior"}]
    regular = request("source data", "code execution")["code__execute"]
    assert {"FrozenRunInput", "ArtifactInput", "UploadInput"} <= regular["$defs"].keys()
    assert "inherit_inputs_from_run_id" in regular["properties"]
    assert {"workspace_entry", "assessment", "cases"} <= request("code__execute")[
        "code__execute"
    ]["properties"].keys()


def test_issued_table_location_expands_an_overview_and_keeps_the_exact_rows_callable():
    from grammosaic.assistant.tools.handlers.code import table_basis
    from grammosaic.assistant.tools.native_bindings import direct_readers

    agent = driver()
    agent.requirements.discoverable_tools = list(agent.tools.tools)
    agent.apply(Decision(step={"kind": "tools", "names": ["research questions"]}))
    assert "target" not in _hosted_menu(agent)["workspace__read"]["properties"]
    basis = table_basis("saved", "data.csv", [0, 4])
    artifact = {"tool": "code.artifact", "data": {"value": {"basis_read": basis}}}
    sample = {"tool": "workspace.read", "arguments": {
        "part": "evidence", "target": {"kind": "common_sample", "id": "sample"},
    }}

    def offer(*receipts):
        groups = []
        readers = direct_readers(agent.permitted_routes(), *receipts, selected=groups)
        agent.open_tools(readers, groups=groups)
        return _hosted_menu(agent)["workspace__read"]

    table = offer(artifact)
    target = table["$defs"]["RecordTarget"]["properties"]
    assert set(basis["arguments"]["target"]) <= target.keys()
    assert target["kind"]["const"] == "code"
    assert "selection_ref" in str(table["properties"]["target"])
    assert "member_offset" in table["properties"]
    assert not {"SampleReading", "AuditPosition", "ChartMemberFocus"} & table["$defs"].keys()
    both = offer(artifact, sample)
    assert "SampleReading" in both["$defs"]
    assert offer(artifact) == both
    agent.close_stage_contracts()
    assert offer(artifact) == table
    agent.apply(Decision(step={"kind": "tools", "names": ["workspace__read"]}))
    assert _hosted_menu(agent)["workspace__read"] == both


def test_audit_and_table_readers_keep_both_addresses_without_unrelated_target_types():
    from jsonschema import Draft202012Validator

    from grammosaic.assistant.tools.handlers.code import table_basis
    from grammosaic.assistant.tools.native_bindings import direct_readers

    directory = {
        "tool": "workspace.read", "arguments": {"part": "audit", "audit_kind": "revisions"}
    }
    audit = {
        "tool": "workspace.report.read", "input": {"reading": "audit"},
        "data": {"value": {"revision_directory_read": directory}},
    }
    basis = table_basis("saved", "data.csv", [0, 4])
    artifact = {"tool": "code.artifact", "data": {"value": {"basis_read": basis}}}

    def offer(agent, *receipts):
        groups = []
        names = direct_readers(agent.permitted_routes(), *receipts, selected=groups)
        agent.open_tools(names, groups=groups)
        return _hosted_menu(agent)["workspace__read"]

    agent = driver()
    overview = offer(agent, audit)
    assert "target" not in overview["properties"]
    table = offer(agent, artifact)
    assert table["$defs"]["RecordTarget"]["properties"]["kind"]["const"] == "code"
    assert "SampleReading" not in table["$defs"]
    for schema in (overview, table):
        validator = Draft202012Validator(schema)
        validator.validate(directory["arguments"])
        validator.validate({
            **directory["arguments"], "audit_revision": {"subject_id": "q", "version": 2},
        })
    Draft202012Validator(table).validate(basis["arguments"])
    reverse = driver()
    assert offer(reverse, artifact) == table
    assert offer(reverse, audit) == table
    assert offer(driver(), audit, artifact) == table
    agent.apply(Decision(step={"kind": "tools", "names": ["workspace.read"]}))
    assert "SampleReading" in offer(agent, audit)["$defs"]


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


def test_project_only_current_file_kinds_and_expand_the_same_executor_on_request():
    from grammosaic.assistant.tools.native_bindings import computation_inputs, receipt_inputs

    agent = driver()
    agent.requirements.discoverable_tools.extend(["code.execute", "code.edit", "code.workspace"])
    upload = {
        "kind": "upload",
        "value": {"filename": "table.csv", "purpose": "data"},
        "complete_file": {"kind": "upload", "file_id": "upload-id", "name": "table.csv"},
    }
    receipt = {"tool": "workspace.reference", "status": "ok", "data": {"value": upload}}
    assert not receipt_inputs({**receipt, "status": "error"})
    assert not receipt_inputs({**receipt, "tool": "literature.read"})
    assert not computation_inputs({"rows": [upload], "text": str(upload)})
    assert not computation_inputs(
        {**upload, "value": {"filename": "paper.pdf", "purpose": "literature"}}
    )
    agent.offer_execution(*receipt_inputs(receipt))
    executor = next(
        tool for tool in agent.native_surface(hosted=True)[0] if tool["name"] == "code__execute"
    )
    assert "file labels" in executor["description"]
    short = executor["parameters"]
    assert "reusable" in short["properties"]["code"]["description"]
    assert short["properties"]["files"]["items"] == {"$ref": "#/$defs/UploadInput"}
    assert {"science_choices", "operation_basis", "input_refs"} <= short["properties"].keys()
    assert not {"cases", "workspace_snapshot", "assessment"} & short["properties"].keys()
    assert not {"PredictionStudy", "ChartMembersInput", "FrozenRunInput"} & short["$defs"].keys()
    agent.offer_execution(*computation_inputs({
        "visual_selection": {"member_input": {"kind": "chart_members"}},
        "complete_file": {"kind": "artifact"},
        "resolved_files": [{"mount_again": {"kind": "run_input"}}],
    }))
    multiple = _hosted_menu(agent)["code__execute"]
    assert {"UploadInput", "ChartMembersInput", "ArtifactInput", "FrozenRunInput"} <= multiple[
        "$defs"
    ].keys()
    assert "PredictionStudy" not in multiple["$defs"]
    assert "inherit_inputs_from_run_id" in multiple["properties"]
    before = agent.apply(Decision(step={"kind": "tools", "names": ["code__execute"]}))
    assert "code.execute" in before["opened_tools"]
    full = _hosted_menu(agent)["code__execute"]
    assert {"cases", "case_keys", "assessment"} <= full["properties"].keys()
    assert {"PredictionStudy", "UploadInput", "SourceTableInput", "PredictionFrameInput"} <= full[
        "$defs"
    ].keys()
    agent.offer_execution("script")
    assert _hosted_menu(agent)["code__execute"] == full


def test_attachment_and_reading_agree_after_compaction_without_hiding_another_scope():
    mount = {"kind": "upload", "name": "data.csv", "file_id": "file-a"}
    read = {"tool": "research.files", "arguments": {"file_id": "file-a", "sheet": "one"}}
    item = {"kind": "upload", "complete_file": mount, "read": read}
    other = {**item, "source": "attachment",
             "read": {"tool": "research.files", "arguments": {"file_id": "file-a", "sheet": "two"}}}
    frame = {
        "requested_reads": [
            {"tool": "workspace.reference", "status": "ok", "data": {"value": item}}
        ],
        "object_readings": [{**item, "source": "attachment"}, other],
    }
    prompt = HostedPrompt({}, [], None, {}, EvidenceHandles())
    first = render(prompt, frame)[1]["content"]["research_context"]
    assert first["object_readings"] == [other]
    assert len(frame["object_readings"]) == 2
    prompt.state["compacted"] = True
    again = render(prompt, frame)[1]["content"]["research_state_changes"]
    links = {p["path"][0]: p["value"] for p in again}
    assert links["object_readings"] == [other]
    assert links["requested_reads"] == frame["requested_reads"]


def test_evidence_addresses_retain_meaning_across_new_tasks():
    handles = EvidenceHandles()
    def evidence(ref):
        return {"result_ref": ref, "status": "ok", "data": {}, "tool": "code.artifact"}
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
        surface = HostedPrompt(
            {"current_request": {"text": "Compare"}}, [], SkillRegistry(), {}, EvidenceHandles()
        )
        surface.messages("guidance", [], [])
        surface.extend([{"type": "function_call", "name": "code__execute",
                         "call_id": "c1", "arguments": json.dumps(submitted)}])
        surface.append_output("c1", result, submitted=submitted)
        linked, = surface.messages("guidance", [], [])
        short = linked["output"]
        assert short["input_from_call"] == "c1"
        assert short["data"]["value"]["submitted_fields_from_call"]["fields"] == ["code"]
        assert "original script" not in str(linked)
        if interrupted:
            surface.resume_after_interjection()
        rebuilt = surface.recover([])
        key = "original_task_operation_receipts" if interrupted else "completed_operations"
        receipt, = rebuilt[-1]["content"][key]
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
    prompt.extend(
        [{"type": "function_call", "name": "web__fetch", "call_id": "fetch", "arguments": "{}"}]
    )
    prompt.append_output("fetch", result)
    messages = prompt.messages("guidance", [], [entry])
    frame = messages[1]["content"]["research_context"]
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
    changes = receipt[0]["content"]["research_state_changes"]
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
        }, history=[], skills=SkillRegistry(), thinking="low", saved=None,
           check_active=lambda: None) as turn:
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
    assert (
        sum(
            m.get("role") == "user" and m["content"] == "Revise my original script" for m in rebuilt
        )
        == 1
    )
    assert "run:previous" in str(rebuilt)
    assert not any("type" in message for message in rebuilt)
    assert rebuilt[-1]["content"]["completed_operations"] == [
        {"operation": "code.execute", "outcome": {"result_ref": "run:revised", "status": "ok"}}]


def test_reactivate_only_the_same_guide_and_references_on_this_thread():
    guide = {"id": "a", "part": "sample", "content": "sample instructions",
             "method_references": [{"url": "https://example.org/v1"}]}
    other = {"id": "b", "part": "sample", "content": "other instructions"}
    original = HostedPrompt({}, [], None, {}, EvidenceHandles())
    render(original, {"active_skills": [guide, other]})
    removed, = render(original, {"active_skills": [other]})
    assert removed["content"]["research_state_changes"] == [
        {"path": ["active_skills"], "key_fields": ["id", "part"], "remove_keys": [["a", "sample"]]}
    ]
    cursor = json.loads(json.dumps(original.state))
    assert guide["content"] not in str(cursor) and "example.org" not in str(cursor)
    for update in ({}, {"content": "new instructions"}, {"method_references": []},
                   {"method_references": [{"url": "https://example.org/v2"}]}):
        prompt = HostedPrompt({}, [], None, cursor, EvidenceHandles())
        current = {**guide, **update}
        active = {"active_skills": [current, other]}
        change, = render(prompt, active)[0]["content"]["research_state_changes"]
        assert change["order"] == [["a", "sample"], ["b", "sample"]]
        item, = change["upsert"]
        if update:
            assert item == current
        else:
            assert item["id"] == "a" and item["part"] == "sample"
            assert "method references" in item["reactivate"]
            assert "content" not in item and "method_references" not in item
        assert active["active_skills"] == [current, other]
        assert render(prompt, active) == []
        render(prompt, {"active_skills": []})
        restored, = render(prompt, {"active_skills": [guide]})
        item, = restored["content"]["research_state_changes"][0]["value"]
        if update:
            assert item == guide
        else:
            assert "reactivate" in item


def test_removed_guides_require_delivery_and_surviving_thread_context():
    guide = SkillRegistry().load("materials", "sample-sensitivity")
    url = guide["method_references"][0]["url"]
    prompt = HostedPrompt({}, [], SkillRegistry(), {}, EvidenceHandles())

    def project(*skills):
        return prompt.messages("guidance", list(skills), [])

    project()
    empty_branch = prompt.state
    assert url in str(project(guide))
    prompt.discard_unsent()
    assert prompt.state == empty_branch
    assert url in str(project(guide))
    project()
    assert "reactivate" in str(project(guide))
    prompt.discard_unsent()
    assert "reactivate" in str(project(guide))
    assert url in str(prompt.recover([]))
    project()
    prompt.state["compacted"] = True
    project()
    assert url in str(project(guide))
    project()
    prompt.state = empty_branch
    assert url in str(project(guide))


def test_interrupted_feedback_cannot_confirm_guide_delivery():
    from grammosaic.assistant.workflows.hosted_prompt import HostedConversation

    class Client:
        async def respond(self, **kwargs):
            return {"status": "interrupted"}, {"codex_interrupted": True}

    handles = EvidenceHandles()
    prompt = HostedPrompt({}, [], None, {}, handles)
    guide = {"id": "a", "part": "sample", "content": "sample instructions"}
    active = {"active_skills": [guide]}
    saved = []
    conversation = HostedConversation(Client(), "alice", prompt, "high", None, lambda: None)
    conversation.save_state = saved.append
    conversation.handles = handles
    asyncio.run(conversation.respond(render(prompt, active), [], None))
    for skills in ([], [guide]):
        resumed = HostedPrompt({}, [], None, saved[0], handles)
        change, = render(resumed, {"active_skills": skills})[0]["content"]["research_state_changes"]
        assert change == {"path": ["active_skills"], "value": skills}
        render(resumed, {"active_skills": []})
        if not skills:
            assert guide["content"] in str(render(resumed, active))


def test_explicit_source_names_and_cited_scripts_offer_scoped_operations_only():
    from grammosaic.assistant.tools.native_bindings import addressed_readers

    def message(text):
        return {"source": "actual_user_message", "text": text}

    for name in ("WALS", "Grambank", "EDGE", "D-PLACE", "Glottolog", "Autotyp"):
        assert addressed_readers(message(f"想核对{name}原表")) == {"data.source_schema"}
    assert addressed_readers(message("Define the edge of an area, walsis or 10.3/n")) == set()
    assert addressed_readers({"source": "host_continuation", "text": "WALS"}) == set()
    agent = driver()
    agent.requirements.allowed_tools = []
    agent.offer_opening_inputs({"current_request": message("WALS 和 doi:10.12345/example")})
    menu = _hosted_menu(agent)
    assert {"literature__catalogue", "data__source_schema"} <= menu.keys()
    assert not {"code__execute", "code__workspace"} & menu.keys()
    agent.requirements.discoverable_tools += ["code.execute", "code.workspace", "code.edit"]
    frame = {"previous_subject": {"readers": [{"tool": "code.read", "arguments": {"run_id": "r"}}]}}
    agent.offer_opening_inputs(frame)
    menu = _hosted_menu(agent)
    assert {"code__read", "code__artifact", "code__execute"} <= menu.keys()
    assert "inherit_inputs_from_run_id" in menu["code__execute"]["properties"]
    assert "assessment" not in menu["code__execute"]["properties"]
    agent.close_stage_contracts()
    agent.offer_opening_inputs({"current_request": message("重新计算")})
    assert "code__execute" not in _hosted_menu(agent)
    agent.requirements.discoverable_tools = ["research.files"]
    agent.offer_opening_inputs({**frame, "current_request": message("WALS 10.12345/x")})
    forbidden = {"data__source_schema", "literature__catalogue", "code__execute"}
    assert not forbidden & _hosted_menu(agent).keys()


def test_adopted_table_identity_and_output_limits_reach_the_next_executor():
    from grammosaic.assistant.tools.native_bindings import receipt_inputs

    table = {"complete_file": {"kind": "knowledge", "adoption_id": "exact"}}
    views = {
        "knowledge.choices": {"questions": [{"uses": [table]}]},
        "knowledge.read": {"table": table}, "knowledge.rows": table, "knowledge.adopt": table,
    }
    for name, item in views.items():
        receipt = {"status": "ok", "tool": name, "data": {"value": item}}
        assert receipt_inputs(receipt) == {"knowledge"}
        assert receipt_inputs({**receipt, "status": "error"}) == set()
        assert receipt_inputs({**receipt, "data": {"value": {"rows": [item]}}}) == set()
    agent = driver()
    agent.requirements.discoverable_tools.append("code.execute")
    for kind in ("knowledge", "script", "artifact", "common_sample", "source_table"):
        agent.offer_execution(kind)
        executor, = [item for item in agent.native_surface(hosted=True)[0]
                     if item["name"] == "code__execute"]
        if kind == "knowledge":
            assert "KnowledgeInput" in executor["parameters"]["$defs"]
            assert "knowledge.choices" in executor["description"]
        for limit in ("16 MiB", "256 MiB", "save_arrays", "code.artifact"):
            assert limit in executor["description"]
        agent.close_stage_contracts()


def test_only_a_current_delegation_can_offer_mandate_closure_on_a_report():
    agent = driver()
    assert "closure_record_id" not in agent.tool_schema("workspace.report.generate")["properties"]
    agent.ctx.task_id = "this"
    agent.ctx.research["delegations"] = [{"task_id": "other", "status": "active"}]
    assert "closure_record_id" not in agent.tool_schema("workspace.report.generate")["properties"]
    agent.ctx.research["delegations"][0]["task_id"] = "this"
    assert "closure_record_id" in agent.tool_schema("workspace.report.generate")["properties"]
