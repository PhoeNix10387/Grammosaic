"""Memory feedback preserves field deletion, identity, and segment boundaries."""

import json
from copy import deepcopy
from types import SimpleNamespace

from grammosaic.assistant.tasks.session import SessionPrompt
from tests.fixtures.assistant.native import current_frame


def registry():
    return SimpleNamespace(catalogue=lambda: [])


def test_memory_fields_guidance_replacement_and_pending_impacts():
    old = {
        "id": "requirement:g:1",
        "summary": "Original instruction",
        "status": "active",
        "superseded_by": None,
        "pending_impacts": [{"id": "m", "status": "pending"}],
        "temporary": "drop",
        "nullable": "clear",
    }
    state = {
        "research_memory": {
            "entries": [deepcopy(old)],
            "updated_at": "t1",
            "scope": "all",
            "read": {"tool": "research.memory"},
            "temporary": "drop",
            "nullable": "clear",
        }
    }
    prompt = SessionPrompt(state, [], registry())
    opening = prompt.messages("guide", [], [])
    memory = state["research_memory"]
    entry = memory["entries"][0]
    entry.update(
        status="superseded",
        superseded_by="requirement:g:2",
        nullable=None,
        pending_impacts=[{"id": "m", "status": "applied"}],
    )
    del entry["temporary"]
    replacement = {
        "id": "requirement:g:2",
        "summary": "Revised instruction",
        "status": "active",
        "supersedes": old["id"],
        "version": 2,
    }
    memory["entries"].append(replacement)
    memory.update(updated_at="t2", nullable=None)
    del memory["temporary"]
    messages = prompt.messages("guide", [], [])
    delta = json.loads(messages[-1]["content"])["memory_update"]
    assert delta["upsert"] == [replacement]
    assert delta["entry_updates"] == {
        old["id"]: {
            "replace": {
                "status": "superseded",
                "superseded_by": replacement["id"],
                "nullable": None,
                "pending_impacts": [{"id": "m", "status": "applied"}],
            },
            "remove": ["temporary"],
        }
    }
    assert delta["metadata"] == {
        "replace": {"updated_at": "t2", "nullable": None},
        "remove": ["temporary"],
    }
    assert "order" not in delta
    assert current_frame(messages)["research_memory"] == memory
    assert messages[: len(opening)] == opening
    assert prompt.messages("guide", [], []) == messages
    fresh = SessionPrompt(state, [], registry()).messages("guide", [], [])
    assert len(fresh) == 2
    assert current_frame(fresh)["research_memory"] == memory
    assert "memory_update" not in json.loads(fresh[1]["content"])


def test_memory_order_removal_and_append_only_emit_required_order():
    state = {"research_memory": {"entries": [{"id": key} for key in "abc"]}}
    prompt = SessionPrompt(state, [], registry())
    prompt.messages("guide", [], [])
    for keys, expected_order, removed in [
        ("acd", None, ["b"]),
        ("dca", ["d", "c", "a"], []),
        ("dc", None, ["a"]),
    ]:
        state["research_memory"]["entries"] = [{"id": key} for key in keys]
        messages = prompt.messages("guide", [], [])
        delta = json.loads(messages[-1]["content"])["memory_update"]
        assert delta.get("order") == expected_order
        assert delta["remove"] == removed
        assert "metadata" not in delta
        assert current_frame(messages)["research_memory"] == state["research_memory"]


def test_saved_full_memory_updates_still_replay():
    state = {"research_memory": {"entries": [{"id": "a", "status": "active"}], "scope": "old"}}
    messages = SessionPrompt(state, [], registry()).messages("guide", [], [])
    messages.append(
        {
            "role": "developer",
            "content": json.dumps(
                {
                    "source": "research_context_update",
                    "replace": {},
                    "remove": [],
                    "memory_update": {
                        "upsert": [{"id": "a", "status": "superseded"}, {"id": "b"}],
                        "remove": [],
                        "order": ["b", "a"],
                        "metadata": {"scope": "new"},
                    },
                }
            ),
        }
    )
    assert current_frame(messages)["research_memory"] == {
        "scope": "new",
        "entries": [{"id": "b"}, {"id": "a", "status": "superseded"}],
    }


def test_json_types_remain_distinct_in_fields_directories_and_memory():
    state = {
        "category": True,
        "research_state": {
            "materials": [{"id": "m", "dependencies": [{"category": True}]}],
        },
        "research_memory": {
            "category": True,
            "entries": [{"id": "r", "category": True, "dependencies": [{"category": True}]}],
        },
    }
    prompt = SessionPrompt(state, [], registry())
    prompt.messages("guide", [], [])
    state["category"] = 1
    state["research_state"]["materials"][0]["dependencies"][0]["category"] = 1
    memory = state["research_memory"]
    memory["category"] = 1
    memory["entries"][0].update(category=1, dependencies=[{"category": 1}])
    messages = prompt.messages("guide", [], [])
    delta = json.loads(messages[-1]["content"])
    assert type(delta["replace"]["category"]) is int
    materials = delta["object_updates"]["research_state"]["directory_updates"]["materials"]
    assert type(materials["upsert"][0]["dependencies"][0]["category"]) is int
    memory_delta = delta["memory_update"]
    assert type(memory_delta["metadata"]["replace"]["category"]) is int
    fields = memory_delta["entry_updates"]["r"]["replace"]
    assert type(fields["category"]) is int
    assert type(fields["dependencies"][0]["category"]) is int
    restored = current_frame(messages)
    assert json.dumps(restored, sort_keys=True) == json.dumps(
        current_frame(SessionPrompt(state, [], registry()).messages("guide", [], [])),
        sort_keys=True,
    )


def test_expert_selection_type_change_replaces_instead_of_appending_empty():
    state = {"pending_expert_inputs": {"messages": [{"selected_code": True}]}}
    prompt = SessionPrompt(state, [], registry())
    prompt.messages("guide", [], [])
    state["pending_expert_inputs"]["messages"][0]["selected_code"] = 1
    messages = prompt.messages("guide", [], [])
    delta = json.loads(messages[-1]["content"])
    assert "expert_inputs_append" not in delta
    assert type(delta["replace"]["pending_expert_inputs"]["messages"][0]["selected_code"]) is int
    assert (
        type(current_frame(messages)["pending_expert_inputs"]["messages"][0]["selected_code"])
        is int
    )


def test_segment_refers_only_to_visible_identical_observations_and_reopens_in_full():
    summary = "Expert corrected the unit to societies sharing a language. " * 3
    state = {"research_memory": {"entries": []}}
    prompt = SessionPrompt(state, [], registry())
    prompt.messages("guide", [], [])
    query = {"query": "social complexity and case morphology"}
    record = {"id": "r", "summary": summary, "status": "active"}
    prompt.append_output("search", {"result_ref": "E1", "tool": "literature.keyword",
                                    "status": "ok", "input": query})
    prompt.append_output("save", {"result_ref": "E2", "tool": "research.record.save",
                                  "status": "ok", "data": {"value": record}})
    directory = [{"result_ref": "E1", "tool": "literature.keyword", "status": "ok", "input": query}]
    state["research_memory"]["entries"] = [{**record, "supersedes": "older"}]
    messages = prompt.messages("guide", [], directory)
    update = json.loads(messages[-1]["content"])
    assert update["directory_updates"]["saved_evidence"]["upsert"][0]["input_from_receipt"]
    assert update["memory_update"]["upsert"][0]["wording_from_receipt"]["fields"] == ["summary"]
    assert update["memory_update"]["upsert"][0]["supersedes"] == "older"
    fresh = SessionPrompt(state, [], registry()).messages("guide", [], directory)
    assert current_frame(fresh) == current_frame(messages)
    state["research_memory"]["entries"][0]["summary"] = "Later expert correction"
    more = prompt.messages("guide", [], directory)
    assert json.loads(more[-1]["content"])["memory_update"]["entry_updates"]["r"]["replace"] == {
        "summary": "Later expert correction"
    }

    boundary = len(prompt.exchanges)
    prompt.extend([{"type": "function_call", "call_id": "done", "name": "finish"}])
    prompt.append_output("done", {"disposition": "continue"})
    prompt.handoff(boundary, [], "test-task", 1)
    reopened = prompt.messages("guide", [], directory)
    opening = json.loads(reopened[1]["content"])
    assert opening["research_memory"]["entries"] == state["research_memory"]["entries"]
    assert opening["saved_evidence"] == directory
    assert all(m.get("call_id") not in {"save", "search"} for m in reopened)


def test_directory_keeps_normalized_inputs_and_distinct_search_identities():
    state = {"research_memory": {"entries": []}}
    prompt = SessionPrompt(state, [], registry())
    prompt.messages("guide", [], [])
    observations = [("E1", "ok", {"code": True}), ("E2", "error", {"code": 1})]
    for ref, status, query in observations:
        prompt.append_output(ref, {"result_ref": ref, "tool": "lookup", "status": status, "input": query})
    entries = [
        {"result_ref": ref, "tool": "lookup", "status": status, "input": {"code": 1}}
        for ref, status in (("E1", "ok"), ("E2", "error"), ("E3", "ok"))
    ]
    messages = prompt.messages("guide", [], entries)
    assert json.loads(messages[-1]["content"])["directory_updates"]["saved_evidence"]["upsert"] == entries
