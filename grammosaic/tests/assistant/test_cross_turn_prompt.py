"""Cross-turn shared knowledge is reusable without reusing earlier research state."""

import json
from copy import deepcopy
from types import SimpleNamespace

from grammosaic.assistant.tasks.session import SessionPrompt
from tests.fixtures.assistant.native import current_frame


def registry():
    return SimpleNamespace(
        catalogue=lambda: [
            {
                "id": "research",
                "summary": "Research",
                "parts": ["entry"],
                "part_summaries": {"entry": "Advance the current research"},
            },
            {
                "id": "analysis",
                "summary": "Analysis",
                "parts": ["entry"],
                "part_summaries": {"entry": "Choose appropriate methods"},
            },
        ]
    )


def frame(source, text, version):
    return {
        "current_request": {"source": source, "text": text},
        "research_state": {"version": version, "question": "Current question"},
        "memory_refresh_note": "Read current guidance before continuing.",
        "tool_discovery": "Use exact registered tool names.",
        "history_reader": "research.history",
        "memory_reader": "research.memory",
        "tools": [{"name": "research.context"}],
    }


def test_new_turn_keeps_shared_prefix_but_uses_actual_reply_and_latest_correction():
    materials = [{"id": "research", "part": "entry", "content": "Shared research guidance"}]
    history = [{"source": "user", "event_id": 1, "text": "Keep the original coding"}]
    old = frame("actual_user_message", "Explain this result", 1)
    old["research_memory"] = {"entries": [{"id": "r1", "summary": "Original interpretation"}]}
    first_prompt = SessionPrompt(old, history, registry())
    first = first_prompt.messages("Shared guidance", materials, [])
    first_prompt.extend([{"type": "reasoning", "encrypted_content": "old-turn-only"}])
    first_prompt.append_output("old-call", {"status": "ok"})

    new = frame("actual_user_message", "Use observed behavior, not norms", 2)
    new["research_memory"] = {
        "entries": [
            {"id": "r1", "status": "superseded", "superseded_by": "r2"},
            {"id": "r2", "summary": "Observed behavior only", "origin": {"actor": "user"}},
        ]
    }
    second = SessionPrompt(new, history, registry()).messages("Shared guidance", materials, [])
    boundary = first[1]["content"].index('"current_request"')
    assert first[1]["content"][:boundary] == second[1]["content"][:boundary]
    projected = current_frame(second)
    assert projected["research_memory"] == new["research_memory"]
    assert projected["research_state"]["version"] == 2
    assert second[-1] == {"role": "user", "content": new["current_request"]["text"]}
    assert not any(item.get("type") in {"reasoning", "function_call_output"} for item in second)
    assert current_frame(first)["research_state"]["version"] == 1


def test_background_opening_shares_knowledge_without_reissuing_user_authorization():
    user = frame("actual_user_message", "Proceed within this scope", 1)
    background = frame("host_continuation", "Original run completed", 2)
    background["delegated_request"] = {"text": "Proceed within this scope", "task_id": "origin"}
    background["current_work"] = {"pending_questions": [], "background_status": []}
    a = SessionPrompt(user, [], registry()).messages("guide", [], [])
    b = SessionPrompt(background, [], registry()).messages("guide", [], [])
    boundary = a[1]["content"].index('"current_request"')
    assert a[1]["content"][:boundary] == b[1]["content"][:boundary]
    assert not any(item.get("role") == "user" for item in b)
    assert json.loads(b[-1]["content"]) == {
        "source": "host_continuation",
        "feedback": "Original run completed",
    }
    assert current_frame(b)["delegated_request"]["task_id"] == "origin"


def test_installed_knowledge_order_is_independent_of_attachment_order_and_does_not_preload():
    research = {"id": "research", "part": "entry", "content": "Research guidance"}
    analysis = {"id": "analysis", "part": "entry", "content": "Analysis guidance"}
    original = [analysis, research]
    before = deepcopy(original)
    a = SessionPrompt({}, [], registry()).messages("guide", original, [])
    b = SessionPrompt({}, [], registry()).messages("guide", list(reversed(original)), [])
    assert a == b
    assert original == before
    empty = SessionPrompt({}, [], registry()).messages("guide", [], [])
    assert current_frame(empty)["active_skills"] == []
    changed = SessionPrompt({}, [], registry()).messages(
        "guide", [{**research, "content": "New"}], []
    )
    assert current_frame(changed)["active_skills"][0]["content"] == "New"


def test_ordering_preserves_every_value_including_unknown_new_fields_and_array_order():
    source = frame("actual_user_message", "Original wording", 8)
    source["future_field"] = {"z": [3, 1, 2], "a": None}
    source["references"] = [{"id": "second"}, {"id": "first"}]
    source["delegation"] = None
    original = deepcopy(source)
    messages = SessionPrompt(source, [], registry()).messages("guide", [], [])
    projected = current_frame(messages)
    for key, value in original.items():
        expected = {"source": "actual_user_message"} if key == "current_request" else value
        if key == "history_reader":
            assert projected[key]["tool"] == expected
        else:
            assert projected[key] == expected
    assert source == original


def test_research_object_updates_reconstruct_each_fresh_snapshot():
    material_a = {"id": "m1", "name": "Original A", "scope": {"kind": "language"}}
    material_b = {"id": "m2", "name": "Original B", "scope": {"kind": "society"}}
    guidance = {"id": "g1", "version": 1, "text": "Use the same original sample"}
    state = {
        "research_state": {
            "question": "Original question",
            "bag": ["m1", "m2"],
            "materials": [material_a, material_b],
            "analyses": [{"id": "analysis", "code_run_ids": ["original-code"]}],
            "delegations": [
                {"id": "active", "status": "running"},
                {"id": "other", "status": "queued"},
            ],
            "exclusions": [
                {"kind": "measurement", "id": "shared-id", "reason": "Outside scope"},
                {"kind": "material", "id": "shared-id", "reason": "Keep distinct"},
            ],
            "literature": [{"work_id": "paper", "release": "original"}],
            "products": [{"measurement": {"id": "derived"}, "name": "Original"}],
            "plans": [{"id": "plan", "version": 1}],
            "reductions": [{"id": "reduction", "outputs": ["score"]}],
            "requirements": [guidance],
            "trial": {"id": "draft"},
            "old_field": None,
        },
        "delegation": {"id": "active", "plan": {"id": "p", "version": 2}, "status": "running"},
        "current_work": {
            "pending_questions": [{"id": "q1", "text": "Keep going?"}],
            "background_status": [
                {"kind": "run", "id": "job", "status": "succeeded"},
                {"kind": "predictive:prior", "id": "job", "status": "running"},
            ],
        },
        "operations": {
            "preparations": [{"id": "prep", "status": "running"}],
            "submitted_operations": [{"id": "receipt", "status": "queued"}],
            "linked_user_choices": [],
            "receipt_note": "Read the original receipt",
        },
        "research_memory": {
            "entries": [
                {"id": "requirement:g1:1", "status": "active", "summary": guidance["text"]},
                {"id": "finding", "status": "active", "summary": "Original result"},
            ]
        },
    }
    prompt = SessionPrompt(state, [], registry())
    initial = prompt.messages("guide", [], [])
    assert "context_update_protocol" in current_frame(initial)
    current = state["research_state"]
    current.update(
        question="Revised question",
        bag=["m2", "m1"],
        materials=[material_b, {**material_a, "name": "Corrected A"}],
        analyses=[{"id": "analysis", "code_run_ids": ["original-code", "next-code"]}],
        delegations=[{"id": "active", "status": "stopped"}],
        exclusions=[current["exclusions"][1]],
        literature=[{"work_id": "paper", "release": "corrected"}],
        products=[{"measurement": {"id": "derived"}, "name": "Corrected"}],
        plans=[{"id": "plan", "version": 2}],
        reductions=[],
        requirements=[{**guidance, "version": 2, "text": "Use the revised sample"}],
        trial=None,
        new_field={"future": [2, 1]},
    )
    del current["old_field"]
    state["research_memory"]["entries"][1].update(status="superseded", superseded_by="retirement")
    state["research_memory"]["entries"].append(
        {"id": "retirement", "action": "retire", "supersedes": "finding"}
    )
    state["delegation"].update(status="stopped", waiting=None)
    state["current_work"]["pending_questions"] = []
    state["current_work"]["background_status"][1]["status"] = "stopped"
    state["operations"].update(
        preparations=[],
        submitted_operations=[{"id": "receipt", "status": "stopped"}],
        linked_user_choices=[{"id": "choice", "outcome": "cancelled"}],
    )
    del state["operations"]["receipt_note"]

    updated = prompt.messages("guide", [], [])
    update = json.loads(updated[-1]["content"])
    assert updated[: len(initial)] == initial
    assert "instruction" not in update and "context_update_protocol" not in update
    assert update["replace"] == {}
    updates = update["object_updates"]
    assert updates["delegation"]["replace"] == {"status": "stopped", "waiting": None}
    assert updates["research_state"]["remove"] == ["old_field"]
    directories = updates["research_state"]["directory_updates"]
    assert directories["materials"]["upsert"] == [current["materials"][1]]
    assert directories["materials"]["order"] == [["m2"], ["m1"]]
    assert directories["literature"]["remove"] == []
    assert directories["exclusions"]["remove"] == [["measurement", "shared-id"]]
    assert updates["current_work"]["directory_updates"]["background_status"]["upsert"] == [
        state["current_work"]["background_status"][1]
    ]
    assert updates["operations"]["remove"] == ["receipt_note"]
    fresh = SessionPrompt(state, [], registry()).messages("guide", [], [])
    assert current_frame(updated) == current_frame(fresh)
    assert prompt.messages("guide", [], []) == updated

    # Removing, adding, or clearing an entire object uses the outer field update.
    for change in ({}, {"research_state": None}, {"research_state": {"version": 9}}):
        state.pop("research_state", None)
        state.update(change)
        updated = prompt.messages("guide", [], [])
        fresh = SessionPrompt(state, [], registry()).messages("guide", [], [])
        assert current_frame(updated) == current_frame(fresh)


def test_review_directory_keeps_queue_notice_order_and_replaced_generations():
    saved = {"id": "review1", "generation": 1, "status": "succeeded", "current_basis": False}
    running = {"id": "review2", "generation": 1, "status": "running", "current_basis": True}
    queued = {"nodes": ["finding:new"], "reason": "Waiting for child-task slot", "status": "queued"}
    state = {"independent_reviews": [saved, running, queued]}
    prompt = SessionPrompt(state, [], registry())
    prompt.messages("guide", [], [])
    next_attempt = {**running, "generation": 2, "status": "queued"}
    state["independent_reviews"] = [next_attempt, saved]
    updated = prompt.messages("guide", [], [])
    assert json.loads(updated[-1]["content"])["directory_updates"]["independent_reviews"] == {
        "key_fields": ["id"],
        "upsert": [next_attempt],
        "remove": [[None]],
        "order": [["review2"], ["review1"]],
    }
    assert current_frame(updated)["independent_reviews"] == state["independent_reviews"]

    # A queue notice has no worker identity. Ambiguity preserves the whole list.
    state["independent_reviews"] += [queued, {**queued, "nodes": ["finding:other"]}]
    updated = prompt.messages("guide", [], [])
    assert json.loads(updated[-1]["content"])["replace"] == state
    assert current_frame(updated)["independent_reviews"] == state["independent_reviews"]


def test_memory_changes_preserve_correction_scope_removal_and_native_prefix():
    original = {
        "updated_at": "t1",
        "read": {"tool": "research.memory", "arguments": {}},
        "entries": [
            {"id": "old", "summary": "Initial finding", "status": "active"},
            {"id": "kept", "summary": "Unchanged qualification", "limitations": ["Sparse sample"]},
        ],
    }
    state = {"research_memory": deepcopy(original)}
    prompt = SessionPrompt(state, [], registry())
    opening = prompt.messages("guide", [], [])
    native = [
        {"type": "reasoning", "encrypted_content": "opaque"},
        {"type": "function_call", "call_id": "call", "name": "save", "arguments": "{}"},
    ]
    prompt.extend(native)
    prompt.append_output("call", {"status": "ok"})
    state["research_memory"] = {
        **original,
        "updated_at": "t2",
        "entries": [
            {**original["entries"][0], "status": "superseded", "superseded_by": "new"},
            original["entries"][1],
            {
                "id": "new",
                "summary": "Expert correction",
                "supersedes": "old",
                "origin": {"actor": "user"},
                "targets": [{"kind": "material", "id": "m1"}],
            },
        ],
    }
    updated = prompt.messages("guide", [], [])
    delta = json.loads(updated[-1]["content"])
    assert "research_memory" not in delta["replace"]
    assert [x["id"] for x in delta["memory_update"]["upsert"]] == ["new"]
    assert delta["memory_update"]["entry_updates"]["old"]["replace"] == {
        "status": "superseded",
        "superseded_by": "new",
    }
    assert current_frame(updated)["research_memory"] == state["research_memory"]
    assert updated[: len(opening)] == opening
    assert updated[len(opening) : len(opening) + len(native)] == native
    assert prompt.messages("guide", [], []) == updated
    # A scoped read can remove entries; removal must not retire the saved record.
    state["research_memory"] = {
        **state["research_memory"],
        "entries": [state["research_memory"]["entries"][2]],
    }
    scoped = prompt.messages("guide", [], [])
    assert json.loads(scoped[-1]["content"])["memory_update"]["remove"] == ["old", "kept"]
    assert current_frame(scoped)["research_memory"] == state["research_memory"]
    state["research_memory"] = {**state["research_memory"], "entries": []}
    empty = prompt.messages("guide", [], [])
    assert current_frame(empty)["research_memory"]["entries"] == []
    fresh = SessionPrompt(state, [], registry()).messages("guide", [], [])
    assert current_frame(fresh)["research_memory"] == state["research_memory"]
    assert len(fresh) == 2


def test_guidance_text_has_one_source_only_when_exact_version_is_in_memory():
    guidance = {
        "id": "g1",
        "version": 2,
        "text": "Use the observed category",
        "status": "active",
        "targets": [{"kind": "material", "id": "m1"}],
    }
    entry = {"id": "requirement:g1:2", "summary": guidance["text"], "status": "active"}
    state = {
        "research_state": {"requirements": [guidance]},
        "research_memory": {"entries": [entry]},
    }
    original = deepcopy(state)
    prompt = SessionPrompt(state, [], registry())
    initial = prompt.messages("guide", [], [])
    actual = current_frame(initial)["research_state"]["requirements"][0]
    assert "text" not in actual and actual["record_id"] == entry["id"]
    assert actual["targets"] == guidance["targets"]
    assert state == original
    # A scoped memory selection must never silently lose guidance wording.
    state["research_memory"] = {"entries": []}
    scoped = prompt.messages("guide", [], [])
    assert current_frame(scoped)["research_state"]["requirements"] == [guidance]
    # A changed/withdrawn version cannot link to an older record's wording.
    state["research_memory"] = original["research_memory"]
    state["research_state"]["requirements"] = [
        {**guidance, "version": 3, "status": "withdrawn", "text": "Revised guidance"}
    ]
    revised = prompt.messages("guide", [], [])
    assert current_frame(revised)["research_state"]["requirements"][0]["text"] == "Revised guidance"


def test_evidence_growth_sends_only_changes_without_losing_original_feedback():
    state = frame("host_continuation", "Run completed", 2)
    state["delegated_request"] = {"task_id": "original", "text": "Continue this research"}
    prompt = SessionPrompt(state, [], registry())
    evidence = [{"result_ref": "E1", "tool": "variables.read", "input": {"id": "Y"}}]
    opening = prompt.messages("guide", [], evidence)
    opaque = {"type": "reasoning", "encrypted_content": "keep-exactly"}
    call = {"type": "function_call", "call_id": "C2", "name": "code__execute", "arguments": "{}"}
    prompt.extend([opaque, call])
    failure = {"status": "error", "error": {"code": "conflict", "message": "Select a scope"}}
    prompt.append_output("C2", failure)
    evidence.append({"result_ref": "E2", "tool": "code.execute", "status": "error"})
    updated = prompt.messages("guide", [], evidence)
    delta = json.loads(updated[-1]["content"])["directory_updates"]["saved_evidence"]
    assert delta == {"key_fields": ["result_ref"], "upsert": [evidence[1]], "remove": []}
    assert updated[: len(opening)] == opening
    assert updated[len(opening) : len(opening) + 2] == [opaque, call]
    assert json.loads(updated[-2]["output"]) == failure
    assert current_frame(updated)["saved_evidence"] == evidence
    assert prompt.messages("guide", [], evidence) == updated
    # A changed entry and reordered directory remain exact, including removals.
    evidence = [{**evidence[1], "relation": "original-input"}, evidence[0]]
    reordered = prompt.messages("guide", [], evidence)
    delta = json.loads(reordered[-1]["content"])["directory_updates"]["saved_evidence"]
    assert delta["upsert"] == [evidence[0]]
    assert delta["order"] == [["E2"], ["E1"]]
    assert current_frame(reordered)["saved_evidence"] == evidence
    cleared = prompt.messages("guide", [], [])
    assert current_frame(cleared)["saved_evidence"] == []
    assert current_frame(cleared)["delegated_request"] == state["delegated_request"]
    assert not any(item.get("role") == "user" for item in cleared)


def test_skill_loading_does_not_replay_other_parts_and_new_turn_starts_complete():
    research = {"id": "research", "part": "entry", "content": "Research guidance"}
    analysis = {"id": "analysis", "part": "entry", "content": "Method guidance"}
    prompt = SessionPrompt({}, [], registry())
    prompt.messages("guide", [analysis], [])
    opaque = {"type": "reasoning", "encrypted_content": "Keep the original reasoning exactly"}
    call = {
        "type": "function_call",
        "call_id": "read",
        "name": "research__memory",
        "arguments": "{}",
    }
    prompt.extend([opaque, call])
    prompt.append_output("read", {"status": "ok", "data": {"value": "Original observation"}})
    native = deepcopy(prompt.exchanges)
    both = prompt.messages("guide", [analysis, research], [])
    assert json.loads(both[1]["content"])["active_skills"] == [analysis]
    assert both[2:-1] == native
    assert sum("Research guidance" in item.get("content", "") for item in both) == 1
    assert sum("Method guidance" in item.get("content", "") for item in both) == 1
    assert current_frame(both)["active_skills"] == [research, analysis]
    changed = {**research, "content": "Corrected research guidance"}
    revised = prompt.messages("guide", [changed, analysis], [])
    assert revised[:-1] == both
    assert "Research guidance" not in revised[-1]["content"]
    assert sum("Corrected research guidance" in item.get("content", "") for item in revised) == 1
    assert sum("Method guidance" in item.get("content", "") for item in revised) == 1
    assert current_frame(revised)["active_skills"] == [changed, analysis]
    fresh = SessionPrompt({}, [], registry()).messages("guide", [changed, analysis], [])
    assert current_frame(fresh)["active_skills"] == [changed, analysis]
    assert len(fresh) == 2


def test_each_evidence_entry_is_supplied_once_during_append_only_local_replay():
    prompt = SessionPrompt({}, [], registry())
    evidence = []
    prompt.messages("guide", [], evidence)
    for index in range(30):
        evidence.append(
            {"result_ref": f"E{index}", "tool": "variables.read", "input": {"id": index}}
        )
        messages = prompt.messages("guide", [], evidence)
        assert current_frame(messages)["saved_evidence"] == evidence
    updates = [json.loads(message["content"]) for message in messages[2:]]
    emitted = [
        entry
        for update in updates
        for entry in update["directory_updates"]["saved_evidence"]["upsert"]
    ]
    assert emitted == evidence
    assert all("order" not in update["directory_updates"]["saved_evidence"] for update in updates)


def test_original_request_text_shared_only_for_exact_persisted_message():
    original = {"event_id": 10, "task_id": "source", "generation": 1, "text": "Read these samples"}
    event = {**original, "kind": "message", "source": "user_request", "read": {"after": 9}}
    history = [event, {**event, "event_id": 11}, {**event, "event_id": 12, "source": "assistant"}]
    before = deepcopy(history)
    state = {"delegated_request": original}
    opening = SessionPrompt(state, history, registry()).messages("guide", [], [])
    projected = current_frame(opening)
    assert projected["delegated_request"] == original
    actual = projected["recent_conversation"]
    assert "text" not in actual[0] and actual[0]["text_from"] == "delegated_request.text"
    assert actual[0]["read"] == event["read"]
    assert actual[1]["text"] == actual[2]["text"] == original["text"]
    assert history == before
    for change in ({"generation": 2}, {"task_id": "another"}, {"text": "Changed direction"}):
        fresh = SessionPrompt({"delegated_request": {**original, **change}}, [event], registry())
        assert (
            current_frame(fresh.messages("guide", [], []))["recent_conversation"][0]["text"]
            == event["text"]
        )


def test_history_index_reuses_only_the_same_delivered_recommendations():
    recommendations = [{"message": "Compare the frozen samples"}]
    event = {
        "event_id": 11,
        "task_id": "source",
        "generation": 1,
        "kind": "result",
        "source": "assistant",
        "text": "The samples differ in coverage.",
        "next_steps": recommendations,
    }
    index = {
        "event_id": 10,
        "task_id": "source",
        "generation": 1,
        "kind": "task_history_index",
        "latest_delivery": {"event_id": 11},
        "continuation_context": {"next_steps": recommendations, "gaps": ["Coverage"]},
    }
    old_generation = {**index, "event_id": 12, "generation": 2}
    changed = {
        **index,
        "event_id": 13,
        "continuation_context": {"next_steps": [{"message": "Read the records"}]},
    }
    prompt = SessionPrompt({}, [index, event, old_generation, changed], registry())
    displayed = current_frame(prompt.messages("guide", [], []))["recent_conversation"]
    assert displayed[0]["continuation_context"] == {"gaps": ["Coverage"], "next_steps_event": 11}
    assert displayed[1:] == [event, old_generation, changed]
    assert index["continuation_context"]["next_steps"] == recommendations


def test_worker_corrections_append_exact_words_and_selectors_but_revisions_replace():
    first = {
        "event_id": 10,
        "text": "This is observed behavior",
        "references": [{"material_id": "m1"}],
    }
    second = {"event_id": 11, "text": "Keep the disputed observations separate", "references": []}
    state = {"pending_expert_inputs": {"meaning": "Not yet adopted guidance", "messages": [first]}}
    prompt = SessionPrompt(state, [], registry())
    opening = prompt.messages("guide", [], [])
    state["pending_expert_inputs"]["messages"].append(second)
    updated = prompt.messages("guide", [], [])
    delta = json.loads(updated[-1]["content"])
    assert delta["expert_inputs_append"] == [second] and delta["replace"] == {}
    assert current_frame(updated)["pending_expert_inputs"] == state["pending_expert_inputs"]
    assert current_frame(opening)["pending_expert_inputs"]["messages"] == [first]
    assert prompt.messages("guide", [], []) == updated
    state["pending_expert_inputs"] = {"meaning": "Not yet adopted guidance", "messages": [second]}
    revised = prompt.messages("guide", [], [])
    assert "expert_inputs_append" not in json.loads(revised[-1]["content"])
    assert current_frame(revised)["pending_expert_inputs"] == state["pending_expert_inputs"]
    fresh = SessionPrompt(state, [], registry()).messages("guide", [], [])
    assert current_frame(fresh)["pending_expert_inputs"] == state["pending_expert_inputs"]


def test_unfocused_turn_distinguishes_confirmed_empty_inventory_and_unread_memory():
    state = frame("actual_user_message", "What is in this study?", 1)
    state["research_state"].update(materials=[], bag=[], files=[])
    for count in (0, 2):
        state["research_memory"] = {"study_record_count": count, "entries": []}
        projected = current_frame(SessionPrompt(state, [], registry()).messages("guide", [], []))
        assert projected["research_state"]["study_counts"] == {"materials": 0, "bag": 0, "files": 0}
        assert ("memory_reader" in projected) == bool(count)
        assert ("memory_refresh_note" in projected) == bool(count)
