"""Current requests and source coding survive without replaying historical instructions."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.assistant.tasks.context import model_research_state, turn_context
from grammosaic.assistant.tasks.session import SessionPrompt
from grammosaic.assistant.tools.types import Invocation, ToolFailure
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.research.evidence_readings import resolve
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_free_reply_and_old_display_are_separate_from_suggestions_and_operations():
    ctx = Invocation(
        "owner",
        "study",
        {
            "question": "Research question",
            "bag": [],
            "view": {"analysis_result": "original-result"},
        },
        task_id="next",
    )
    state = {
        "choices": [{"id": "choice", "continuation_task_id": "next", "outcome": "free_text"}],
        "questions": [{"id": "old", "question": "Stop saving?", "origin": {}}],
    }
    view = turn_context(ctx, {}, "Save the new design; do not start", None, state, [])
    assert view["current_request"]["source"] == "linked_user_choice"
    assert view["current_request"]["text"] == "Save the new design; do not start"
    assert "discussion_target" not in view["research_state"]
    assert view["references"] == []
    assert "question_history" not in view["operations"]
    assert view["operations"]["linked_user_choices"][0]["id"] == "choice"


def test_screen_focus_is_visible_without_becoming_a_requested_read():
    ctx = Invocation("owner", "study", {"question": "Research question"}, task_id="local")
    focus = {"kind": "research_path"}
    frame = turn_context(ctx, {"screen_focus_at_send": focus}, "Continue", None, {}, [])
    assert frame["current_request"]["screen_focus_at_send"] == focus


@pytest.mark.parametrize("request_text", ["Revise the saved report", "Investigate the question"])
def test_completion_scope_keeps_task_delivery_distinct_from_scientific_closure(request_text):
    ctx = Invocation("owner", "study", {"question": "Research question"}, task_id="local")
    frame = turn_context(ctx, {}, request_text, None, {}, [])
    assert frame["current_request"]["text"] == request_text
    # Task data carries the actual request; the underlying rule is shared.
    assert "completion_scope" not in frame
    from grammosaic.assistant.workflows.research_guidance import research_instructions

    assert "Completing a task does not by itself close the scientific investigation" in research_instructions()


def test_saved_receipt_registers_its_locations_only_once(monkeypatch):
    from grammosaic.assistant.workflows import analysis_evidence

    reading = {"tool": "variables.read", "result_ref": "one", "status": "ok",
               "data": {"items": [{"label": "Original definition"}]}}
    handles = EvidenceHandles()
    handles.register(reading)
    reference = handles.decode("E1.definition1")
    assert resolve({"one": reading}, reference) == reading["data"]["items"][0]
    monkeypatch.setattr(analysis_evidence, "resolve", lambda *_: pytest.fail("Rebuilt a registered location"))
    handles.register(reading)
    assert handles.decode("E1.definition1") == reference
    handles.register({"tool": "variables.read", "result_ref": "two", "status": "error", "data": None})
    assert handles.locations["E2"] == "two"
    assert "E2.definition1" not in handles.locations


def test_deferred_memory_text_has_a_resolvable_original_handle():
    original = {
        "result_ref": "saved",
        "tool": "research.memory",
        "status": "ok",
        "data": {"value": {"entries": [{"text": "Original qualification"}]}},
    }
    handles = EvidenceHandles()
    handles.register(original)
    ref = "saved#/data/value/entries/0/text"
    alias = handles.encode(ref)
    assert alias == "E1.memory1.text"
    assert handles.decode(alias) == ref
    assert resolve({"saved": original}, handles.decode(alias)) == "Original qualification"


def test_worker_keeps_user_nonce_private_and_sends_measurement_definition_once():
    card = {
        "measurement": {"id": "grambank:GB059", "sha256": "original"},
        "definition": {
            "id": "grambank:GB059",
            "definition": "Original operational definition and exception",
            "value_domain": {"categories": [{"code": 1, "label": "Present"}]},
        },
        "interpretations": [],
        "interpretation_refs": [],
    }
    read = {
        "result_ref": "read",
        "tool": "variables.read",
        "status": "ok",
        "data": {"items": [card]},
    }
    ctx = Invocation(
        "owner",
        "study",
        {"question": "Question", "bag": [card["measurement"]], "view": {}},
        results={"read": read},
    )
    message = SimpleNamespace(
        model_dump=lambda **kw: {
            "operation_id": "user-command",
            "text": "Save design",
            "event_id": 7,
        }
    )
    frame = turn_context(ctx, {}, "Save design", message, {}, [read])
    assert frame["current_request"]["original_message"] == {"event_id": 7}
    assert frame["delivery_language_source"] == "current_request"
    assert "already_read_definitions" not in frame
    assert len(frame["requested_reads"]) == 1
    mixed = {
        **read,
        "data": {"items": [card, {**card, "measurement": {"id": "other", "sha256": "x"}}]},
    }
    frame = turn_context(ctx, {}, "Read definitions", message, {}, [mixed])
    shown = frame["requested_reads"][0]
    assert [item["measurement"] for item in shown["data"]["items"]] == [
        item["measurement"] for item in mixed["data"]["items"]
    ]
    for index, item in enumerate(shown["data"]["items"]):
        assert item["definition"] == card["definition"]
        assert item["definition_ref"] == f"read#/data/items/{index}"
        original = resolve({"read": mixed}, item["definition_ref"])
        assert item == {
            **{key: original[key] for key in ("measurement", "definition", "interpretations")},
            "definition_ref": item["definition_ref"],
            "value_domain_ref": f"read#/data/items/{index}/definition/value_domain",
        }
        assert "card" not in item
    assert mixed["data"]["items"][0]["definition"] == card["definition"]
    frame = turn_context(ctx, {}, "Status?", message, {}, [])
    assert "already_read_definitions" not in frame


def test_original_run_snapshot_and_background_delegation_remain_readable():
    run = {"id": "A", "revision_id": "rev1", "inputs": [{"name": "sample.csv"}]}
    reference = {"kind": "code", "request": {"kind": "code", "run_id": "A"}, "value": run}
    original = {"text": "请运行脚本 A，并用中文说明。", "references": [reference]}
    ctx = Invocation("owner", "study", {"question": "Question", "bag": [], "view": {}})
    frame = turn_context(
        ctx,
        {"references": [reference], "delegated_request": original},
        "Calculation A completed",
        None,
        {},
        [],
    )
    assert frame["current_request"]["source"] == "host_continuation"
    assert frame["delivery_language_source"] == "delegated_request"
    assert frame["delegated_request"]["text"] == original["text"]
    assert frame["references"][0]["value"] == run
    assert frame["current_request"]["text"] != original["text"]


@pytest.mark.parametrize("kind", ["report", "material", "variable", "exploration"])
def test_attachment_body_is_supplied_once_with_exact_reads_from_both_indexes(kind):
    from grammosaic.assistant.tasks.actions import read_discussion

    reference = {
        "kind": kind,
        "request": {"kind": kind, "id": "original"},
        "value": {
            "id": "original",
            "version": 1,
            "definition": "Original definition and coding exception",
            "scope": {"families": ["family-a"]},
        },
        "selection": {"members": ["language-a"]},
    }
    row = {
        "references": [reference],
        "delegated_request": {"text": "Explain this selected material", "references": [reference]},
    }
    before = deepcopy(row)
    ctx = Invocation(
        "owner", "study", {"question": "Question", "evidence": None}, references=[reference]
    )
    reads = read_discussion(None, ctx)
    frame = turn_context(ctx, row, "Continue", None, {}, reads)
    assert json.dumps(frame).count("Original definition and coding exception") == 1
    for entry in (frame["references"][0], frame["delegated_request"]["references"][0]):
        assert entry["kind"] == kind and entry["request"] == reference["request"]
        assert resolve(ctx.results, entry["read"]["arguments"]["result_ref"]) == reference
    assert frame["requested_reads"][0]["data"]["value"]["selection"] == reference["selection"]
    assert row == before


def test_same_identity_different_snapshot_is_not_replaced_by_current_attachment_read():
    from grammosaic.assistant.tasks.actions import read_discussion

    old = {
        "kind": "material",
        "request": {"kind": "material", "material_id": "X"},
        "value": {"id": "X", "definition": "Old definition", "scope": "original scope"},
    }
    current = deepcopy(old)
    current["value"].update(definition="Corrected definition", scope="changed scope")
    row = {
        "references": [current],
        "delegated_request": {"text": "Reconsider after correction", "references": [old]},
    }
    ctx = Invocation(
        "owner", "study", {"question": "Question", "evidence": None}, references=[current]
    )
    frame = turn_context(ctx, row, "Continue", None, {}, read_discussion(None, ctx))
    assert frame["delegated_request"]["references"] == [old]
    assert (
        resolve(ctx.results, frame["references"][0]["read"]["arguments"]["result_ref"]) == current
    )
    assert "Corrected definition" in json.dumps(frame["requested_reads"])


def test_live_delegation_is_distinct_from_progress_request_and_nonce_is_private():
    delegation = {"id": "work", "request": "Run A and explain", "status": "waiting"}
    ctx = Invocation("owner", "study", {"delegations": [delegation]})
    frame = turn_context(
        ctx,
        {
            "delegation_id": "work",
            "delegated_request": {
                "text": "Run A and explain",
                "operation_id": "private",
                "event_id": 17,
            },
        },
        "How is it going?",
        None,
        {},
        [],
    )
    assert frame["delegation"] == delegation
    assert frame["research_state"]["delegations"] == [delegation]
    assert "operation_id" not in frame["delegated_request"]
    assert frame["current_request"]["text"] == "How is it going?"


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("workspace.proposal.create", {}),
        ("exploration.form", {"mode": "freeze"}),
        ("exploration.form", {}),
        ("exploration.pairing_compare", {"exact_only": True}),
        ("exploration.sensitivity", {"bootstrap_replicates": 0}),
        ("exploration.masked_prediction", {}),
        ("exploration.imputation", {"mode": "analyze"}),
        ("workspace.report.generate", {"complete": False, "closure_record_id": "review"}),
        ("code.execute", {"language": "python"}),
        ("code.execute", {"repeat_run_id": "saved"}),
        ("code.workspace", {"action": "write"}),
    ],
)
def test_background_delivery_cannot_write_or_run_without_authority(tools, name, args):
    from grammosaic.assistant.tasks.execution import DurableTools

    scoped = object.__new__(DurableTools)
    scoped.tools = tools.tools
    scoped.row = {"background_delivery": True}
    assert name in scoped.tools
    with pytest.raises(ToolFailure, match="Background delivery may read the original work"):
        scoped.call(None, name, args)


def test_background_uses_original_delegation_with_current_materials():
    materials = [{"id": "current"}]
    original = {"text": "Explain original", "targets": [{"kind": "material", "id": "original"}]}
    ctx = Invocation("owner", "study", {"materials": materials})
    frame = turn_context(
        ctx,
        {"background_delivery": True, "delegated_request": original},
        "Original work completed",
        None,
        {},
        [],
    )
    assert frame["research_state"]["materials"] == materials
    assert frame["delegated_request"] == original


def test_measurement_handles_use_current_materials_over_historical_receipts():
    from grammosaic.assistant.workflows.runner import ResearchAgent

    original = {"id": "grambank:Y", "sha256": "original"}
    updated = {"id": "grambank:Y", "sha256": "updated"}
    material = {"id": "source", "measurement": original}
    agent = object.__new__(ResearchAgent)
    agent.ctx = Invocation(
        "owner", "study", {"materials": [material]},
        results={"saved": {
            "tool": "workspace.reference",
            "status": "ok",
            "data": {"value": {"kind": "material", "value": material}},
        }},
    )
    assert agent.measurement_references() == {"grambank:Y": original}
    agent.ctx.research["materials"] = [{**material, "measurement": updated}]
    assert agent.measurement_references() == {"grambank:Y": updated}


def test_user_choices_carry_only_authority_for_the_exact_continuation():
    from grammosaic.assistant.tasks.context import cited_operations

    actual = {
        "id": "one",
        "outcome": "chosen",
        "selected": ["B"],
        "question_id": "q",
        "continuation_task_id": "next",
    }
    state = {
        "choices": [
            {**actual, "nonce": "private"},
            {**actual, "id": "two", "continuation_task_id": "earlier"},
        ]
    }
    result = cited_operations(SimpleNamespace(task_id="next"), state)
    assert result == {"linked_user_choices": [actual]}
    assert state["choices"][0]["nonce"] == "private"
    assert cited_operations(SimpleNamespace(task_id="elsewhere"), state) == {
        "linked_user_choices": []
    }


def test_current_state_preserves_distinct_adopted_scopes_and_ignores_old_receipts(monkeypatch):
    material = {
        "id": "a",
        "name": "Number",
        "measurement": {"kind": "source", "id": "wals:49A"},
        "scope": {"families": ["family-a"]},
    }
    research = {
        "materials": [material, {**material, "id": "b", "scope": None}],
        "bag": ["b"],
        "files": [{"id": "file"}],
    }
    original = deepcopy(research)
    readings = {"wals:49A": {"observation_unit": "language"}}
    monkeypatch.setattr(
        "grammosaic.research.measurement_interpretations.adopted_context",
        lambda service, identity, entries: readings,
    )
    monkeypatch.setattr("grammosaic.research.report_editions.selected_reading", lambda *args: None)
    state = model_research_state(None, "owner", "study", research)
    assert [m["scope"] for m in state["materials"]] == [material["scope"], None]
    assert [m["in_bag"] for m in state["materials"]] == [False, True]
    assert state["files"] == [{"id": "file"}]
    assert state["measurement_readings"] == readings
    assert research == original
def test_history_keeps_reply_text_clarification_and_candidate_order():
    history = [
        {
            "event_id": 1,
            "task_id": "old",
            "source": "assistant",
            "status": "answered",
            "text": "Old parameter inventory",
        },
        {
            "event_id": 2,
            "task_id": "clarify",
            "source": "assistant",
            "status": "needs_clarification",
            "text": "Which comparison?",
        },
        {"event_id": 3, "source": "user_request", "text": "The second comparison."},
        {
            "event_id": 4,
            "task_id": "last",
            "source": "assistant",
            "status": "answered",
            "text": "First: A. Second: B.",
            "candidates": [{"position": 1, "name": "A"}, {"position": 2, "name": "B"}],
        },
    ]
    history.append(dict(history[-1]))
    original = deepcopy(history)
    surface = SessionPrompt(
        {"current_request": {"text": "Use your second option"}},
        history,
        SimpleNamespace(catalogue=lambda **kw: []),
    )
    messages = surface.messages("", [], [])
    host = json.loads(messages[1]["content"])
    assert len(host["recent_conversation"]) == 4
    assert host["history_reader"]["tool"] == "research.history"
    assert host["recent_conversation"][0]["task_id"] == "old"
    assert host["recent_conversation"][0]["event_id"] == 1
    texts = [message.get("content") for message in messages[2:]]
    assert texts == ["Use your second option"]
    assert [e["text"] for e in host["recent_conversation"]] == [
        "Old parameter inventory",
        "Which comparison?",
        "The second comparison.",
        "First: A. Second: B.",
    ]
    assert host["recent_conversation"][-1]["candidates"][1] == {"position": 2, "name": "B"}
    assert host["recent_conversation"][-1]["task_id"] == "last"
    assert host["recent_conversation"][-1]["event_id"] == 4
    assert texts[-1] == "Use your second option"
    assert history == original


def test_answered_user_requests_are_attributed_history_not_new_commands():
    history = [
        {
            "event_id": 10,
            "task_id": "old",
            "generation": 1,
            "source": "user_request",
            "text": "Explain the saved plan and how to start.",
        },
        {
            "event_id": 11,
            "task_id": "old",
            "generation": 1,
            "source": "assistant",
            "status": "answered",
            "text": "Previous answer.",
        },
    ]
    original = deepcopy(history)
    surface = SessionPrompt(
        {"current_request": {"text": "Does pairwise mean every pair?"}},
        history,
        SimpleNamespace(catalogue=lambda **kw: []),
    )
    surface.append_output(
        "current-read", {"tool": "code.artifact", "status": "ok", "result_ref": "original-result"}
    )
    messages = surface.messages("", [], [])
    assert [m["content"] for m in messages if m.get("role") == "user"] == [
        "Does pairwise mean every pair?"
    ]
    index = json.loads(messages[1]["content"])["recent_conversation"]
    assert index[0] == history[0]
    assert index[1]["text"] == history[1]["text"]
    assert index[1]["task_id"] == "old" and index[1]["event_id"] == 11
    assert json.loads(messages[1]["content"])["history_reader"]["tool"] == "research.history"
    assert messages[-1] == surface.exchanges[-1]
    assert json.loads(messages[-1]["output"])["result_ref"] == "original-result"
    assert history == original


def test_clarification_keeps_original_request_as_history_and_current_reply_as_user():
    history = [
        {
            "event_id": 20,
            "task_id": "active",
            "generation": 1,
            "source": "user_request",
            "text": "Compare the selected variables.",
        },
        {
            "event_id": 21,
            "task_id": "active",
            "generation": 1,
            "source": "assistant",
            "status": "needs_clarification",
            "text": "Which outcome should be the event?",
        },
    ]
    surface = SessionPrompt(
        {"current_request": {"text": "Presence should be the event."}},
        history,
        SimpleNamespace(catalogue=lambda **kw: []),
    )
    messages = surface.messages("", [], [])
    assert json.loads(messages[1]["content"])["recent_conversation"][0] == history[0]
    assert (
        json.loads(messages[1]["content"])["recent_conversation"][1]["text"] == history[1]["text"]
    )
    assert messages[2:] == [
        {"role": "user", "content": "Presence should be the event."},
    ]


def test_saved_message_is_authoritative_over_worker_text():
    ctx = Invocation("owner", "study", {})
    message = SimpleNamespace(
        model_dump=lambda **kw: {
            "event_id": 8,
            "text": "Only explain; do not run",
            "operation_id": "private",
        }
    )
    frame = turn_context(ctx, {}, "Run another analysis", message, {}, [])
    assert frame["current_request"]["text"] == "Only explain; do not run"
    assert frame["current_request"]["source"] == "actual_user_message"


def test_selected_delegation_refreshes_without_mutating_original_request():
    original = {"text": "Run A and explain", "event_id": 17}
    work = {"id": "work", "request": "Run A and explain", "status": "stopped"}
    other = {"id": "other", "request": "Read definition", "status": "completed"}
    ctx = Invocation("owner", "study", {"delegations": [work, other]})
    frame = turn_context(
        ctx,
        {"delegation_id": "work", "delegated_request": original},
        "Late run finished",
        None,
        {},
        [],
    )
    assert frame["delegation"] == work
    assert frame["delegated_request"] == original
    assert frame["research_state"]["delegations"] == [work, other]
    assert ctx.research["delegations"] == [work, other]


def test_current_delegation_has_one_copy_and_never_supplies_a_new_user_message():
    work = {"id": "work", "request": "Run A", "status": "stopped"}
    other = {"id": "other", "status": "completed"}
    frame = {
        "current_request": {"source": "host_continuation", "text": "Late completion"},
        "delegation": work,
        "research_state": {"delegations": [work, other]},
    }
    before = deepcopy(frame)
    prompt = SessionPrompt(frame, [], SimpleNamespace(catalogue=lambda **kw: []))
    messages = prompt.messages("", [], [])
    state = json.loads(messages[1]["content"])
    assert state["delegation"] == work
    assert state["research_state"]["delegations"] == [other]
    assert not any(m.get("role") == "user" for m in messages)
    assert "delegated_request" not in state
    assert frame == before


def test_turn_prefix_survives_correction_and_native_tool_feedback():
    from tests.fixtures.assistant.native import current_frame

    frame = {
        "current_request": {"source": "actual_user_message", "text": "Explain the result"},
        "research_memory": {"entries": [{"id": "r1", "summary": "Original", "status": "active"}]},
        "current_work": {"background_status": [{"id": "run1", "status": "running"}]},
        "delegation": {"id": "d1", "status": "running"},
    }
    prompt = SessionPrompt(frame, [], SimpleNamespace(catalogue=lambda: []))
    first = prompt.messages("Stable guidance", [], [])
    original = deepcopy(first)
    native = [
        {"type": "reasoning", "id": "opaque", "encrypted_content": "unchanged", "summary": []},
        {"type": "function_call", "call_id": "c1", "name": "research__context", "arguments": "{}"},
    ]
    prompt.extend(native)
    prompt.append_output("c1", {"status": "ok", "result_ref": "E1"})
    # A concurrent expert correction and stop are fresh on the very next call.
    frame["research_memory"]["entries"][0].update(summary="Corrected", status="needs_review")
    frame["current_work"]["background_status"] = []
    frame["delegation"]["status"] = "stopped"
    second = prompt.messages("Stable guidance", [], [{"result_ref": "E1"}])
    assert first == original == second[: len(first)]
    assert second[len(first) : len(first) + 2] == native
    assert second[-2]["type"] == "function_call_output"
    update = json.loads(second[-1]["content"])
    assert update["source"] == "research_context_update"
    assert "current_request" not in update["replace"]
    current = current_frame(second)
    for key in frame:
        expected = (
            {k: v for k, v in frame[key].items() if k != "text"}
            if key == "current_request"
            else frame[key]
        )
        assert current[key] == expected
    assert prompt.messages("Stable guidance", [], [{"result_ref": "E1"}]) == second


def test_context_update_removes_fields_replaces_empty_values_and_loads_skills():
    from tests.fixtures.assistant.native import current_frame

    frame = {"optional_context": {"id": "old"}, "operations": ["old"]}
    prompt = SessionPrompt(
        frame,
        [],
        SimpleNamespace(
            catalogue=lambda: [
                {
                    "id": "analysis",
                    "summary": "Analysis guidance",
                    "parts": ["entry"],
                    "part_summaries": {"entry": "Method guidance"},
                }
            ]
        ),
    )
    first = prompt.messages("guidance", [], [])
    del frame["optional_context"]
    frame["operations"] = []
    material = {"id": "analysis", "part": "entry", "content": "Full method guidance"}
    second = prompt.messages("guidance", [material], [])
    assert second[:len(first)] == first
    update = json.loads(second[-1]["content"])
    assert update["remove"] == ["optional_context"]
    assert update["replace"] == {"operations": []}
    assert update["directory_updates"]["active_skills"]["upsert"] == [material]
    assert sum("Full method guidance" in item.get("content", "") for item in second) == 1
    assert current_frame(second)["active_skills"] == [material]
    assert "optional_context" not in current_frame(second)
    assert current_frame(second)["operations"] == []
    assert prompt.messages("guidance", [material], []) == second


def test_background_continuation_stays_host_feedback_during_updates():
    prompt = SessionPrompt(
        {
            "current_request": {"source": "host_continuation", "text": "Run finished"},
            "current_work": {},
        },
        [],
        SimpleNamespace(catalogue=lambda: []),
    )
    first = prompt.messages("guidance", [], [])
    prompt.frame["current_work"] = {"pending_questions": ["q1"]}
    second = prompt.messages("guidance", [], [])
    assert second[: len(first)] == first
    assert not any(message.get("role") == "user" for message in second)
    assert json.loads(second[2]["content"]) == {
        "source": "host_continuation",
        "feedback": "Run finished",
    }


def test_history_correction_updates_only_its_event_and_preserves_native_feedback():
    from tests.fixtures.assistant.native import current_frame

    history = [
        {
            "event_id": 10,
            "task_id": "prior",
            "generation": 1,
            "source": "user_request",
            "text": "Keep mixed distinct from missing.",
        },
        {
            "event_id": 11,
            "task_id": "prior",
            "generation": 1,
            "source": "assistant",
            "text": "The earlier three-category sample has 262 languages.",
        },
    ]
    record = {"id": "finding", "source_task": "prior", "status": "active"}
    prompt = SessionPrompt(
        {"research_memory": {"entries": [record]}},
        history,
        SimpleNamespace(catalogue=lambda: []),
    )
    first = prompt.messages("guidance", [], [])
    native = [
        {"type": "reasoning", "id": "r", "encrypted_content": "opaque"},
        {
            "type": "function_call",
            "call_id": "c",
            "name": "research__record__save",
            "arguments": "{}",
        },
    ]
    prompt.extend(native)
    prompt.append_output("c", {"status": "ok", "result_ref": "E1"})
    record.update(status="superseded", superseded_by="revised")
    messages = prompt.messages("guidance", [], [])
    update = json.loads(messages[-1]["content"])
    delta = update["directory_updates"]["recent_conversation"]
    assert "recent_conversation" not in update["replace"]
    assert [item["event_id"] for item in delta["upsert"]] == [11]
    assert "order" not in delta
    assert messages[: len(first)] == first
    assert messages[len(first) : len(first) + 2] == native
    current = current_frame(messages)["recent_conversation"]
    assert current[0]["text"] == history[0]["text"]
    assert current[1]["text"] == history[1]["text"]
    assert current[1]["research_record_links"] == [
        {"id": "finding", "status": "superseded", "superseded_by": "revised"}
    ]
    assert prompt.messages("guidance", [], []) == messages


def test_history_directory_preserves_removal_append_order_and_failure_detail():
    from tests.fixtures.assistant.native import current_frame

    history = [
        {"event_id": 1, "task_id": "t", "generation": 1, "text": "Original expert opinion"},
        {
            "event_id": 2,
            "task_id": "t",
            "generation": 1,
            "kind": "error",
            "observation": {"error": "Missing source"},
        },
    ]
    prompt = SessionPrompt({}, history, SimpleNamespace(catalogue=lambda: []))
    prompt.messages("guidance", [], [])
    prompt.history = [
        {"event_id": 3, "task_id": "t", "generation": 2, "text": "Updated expert opinion"},
        history[1],
    ]
    messages = prompt.messages("guidance", [], [])
    delta = json.loads(messages[-1]["content"])["directory_updates"]["recent_conversation"]
    assert delta["remove"] == [[1, "t", 1]]
    assert delta["order"] == [[3, "t", 2], [2, "t", 1]]
    assert current_frame(messages)["recent_conversation"] == prompt.history
    prompt.history = []
    assert current_frame(prompt.messages("guidance", [], []))["recent_conversation"] == []


def test_tool_catalogue_supplies_current_descriptions_once_and_preserves_native_exchanges():
    from tests.fixtures.assistant.native import current_frame

    tools = [
        {"name": "measurement.read", "description": "Read the adopted definition."},
        {"name": "exploration.read", "description": "Read the shared sample."},
    ]
    prompt = SessionPrompt({"tools": tools}, [], SimpleNamespace(catalogue=lambda: []))
    prompt.messages("guidance", [], [])
    opaque = {"type": "reasoning", "encrypted_content": "Keep the original reasoning exactly"}
    call = {
        "type": "function_call",
        "call_id": "open",
        "name": "tools",
        "arguments": json.dumps({"names": ["measurement.read"]}),
    }
    prompt.extend([opaque, call])
    prompt.append_output("open", {"status": "ok"})
    native = deepcopy(prompt.exchanges)
    prompt.frame["tools"] = [{"name": "measurement.read"}, tools[1]]
    messages = prompt.messages("guidance", [], [])
    assert json.loads(messages[1]["content"])["tools"] == tools
    assert messages[2:-1] == native
    assert "Read the adopted definition." not in messages[-1]["content"]
    assert sum("Read the shared sample." in item.get("content", "") for item in messages) == 1
    assert current_frame(messages)["tools"] == prompt.frame["tools"]
    # Closing a native schema restores its discoverable description.
    prompt.frame["tools"] = tools
    restored = prompt.messages("guidance", [], [])
    assert current_frame(restored)["tools"] == tools
    assert restored[:-1] == messages
    prompt.frame["tools"] = [tools[0]]
    revoked = prompt.messages("guidance", [], [])
    assert current_frame(revoked)["tools"] == [tools[0]]
    assert revoked[:-1] == restored
    assert "Read the shared sample." not in revoked[-1]["content"]


def test_memory_directory_exposes_meaning_and_qualifications_without_full_bodies():
    from grammosaic.assistant.workflows.tool_feedback import compact

    entry = {
        "id": "record",
        "kind": "researcher_note",
        "title": "Expert correction",
        "summary": "Keep the two constructs distinct.",
        "record_type": "correction",
        "status": "needs_review",
        "basis": "researcher_decision",
        "qualification": "Applies only to the original sample.",
        "limitations": ["Unverified outside the recorded target."],
        "targets": [{"kind": "code", "id": "original-run"}],
        "related_record_ids": ["prior"],
        "motivates": [],
        "origin": {"kind": "expert"},
        "text": "Full original correction and details.",
        "content": "Original long scientific content.",
        "evidence_refs": ["source"],
    }
    original = {
        "tool": "research.memory",
        "status": "ok",
        "result_ref": "result:memory",
        "data": {"value": {"version": 2, "entries": [entry]}},
    }
    handles = EvidenceHandles()
    handles.register(original)
    view = handles.encode(compact(original))["data"]["value"]
    item = view["entries"][0]
    for key in ("title", "summary", "status", "basis", "qualification", "limitations", "targets"):
        assert item[key] == entry[key]
    assert "text" not in item and "content" not in item
    assert item["evidence_refs"] == entry["evidence_refs"]
    assert resolve({original["result_ref"]: original}, handles.decode(item["entry_read"])) == entry
    assert original["data"]["value"]["entries"][0] == entry


def test_unreferenced_screen_cannot_manufacture_a_discussion_target():
    from grammosaic.assistant.tasks.actions import read_discussion

    ctx = Invocation("owner", "study", {"view": {"code_run_id": "live"}}, references=[])
    assert not read_discussion(None, ctx)
    assert not ctx.results


def test_existing_memory_directory_uses_readable_first_statement_and_omits_empty_metadata():
    from grammosaic.assistant.workflows.tool_feedback import compact

    value = {
        "tool": "research.memory",
        "status": "ok",
        "result_ref": "saved",
        "data": {
            "value": {
                "entries": [
                    {
                        "id": "candidate",
                        "kind": "suggestion",
                        "status": "active",
                        "text": "Candidate group: possession.\nFull source details.",
                        "title": "研究发现",
                        "summary": "Candidate group: possession.",
                        "limitations": [],
                        "origin": None,
                    }
                ]
            }
        },
    }
    item = compact(value)["data"]["value"]["entries"][0]
    assert item["title"] == "研究发现"
    assert item["summary"] == "Candidate group: possession."
    assert "origin" not in item and "limitations" not in item
    assert "Full source details" not in json.dumps(item)


def test_history_preserves_unscreened_recall_and_reviewed_partial_group():
    from grammosaic.research.task_history import PENDING_SCREENING_GAP, event_view

    card = {"measurement": {"id": "source:A"}, "name": "A", "evidence_refs": ["source:A"]}
    group = {"branch": {"concept": "C"}, "status": "partial", "candidates": [card]}
    groups = [
        {**group, "gaps": [PENDING_SCREENING_GAP]},
        {**group, "gaps": ["Missing a source definition"], "adjacent_candidates": [card]},
    ]
    event = SimpleNamespace(id=1, task_id="t", generation=1,
                            payload={"kind": "result", "data": {"candidate_groups": groups}})
    candidates = event_view(event)["candidates"]
    assert [row["correspondence"] for row in candidates] == ["unreviewed", "direct", "adjacent"]


def test_background_can_find_and_read_scripts_but_cannot_edit(tools):
    from grammosaic.assistant.tasks.execution import DurableTools
    from grammosaic.assistant.tools.native_bindings import NativeBindings
    from grammosaic.assistant.tools.types import tool_effect

    scoped = object.__new__(DurableTools)
    scoped.tools = tools.tools
    scoped.row = {"background_delivery": True}
    scoped.workspace_reads_only = True
    binding = NativeBindings()
    binding.tools = scoped
    binding.requirements = SimpleNamespace(background_delivery=True)
    props = binding.tool_schema("code.workspace")["properties"]
    assert props["action"]["enum"] == ["list", "read", "search", "diff"]
    assert "text" not in props and "from_run_id" not in props
    for action in props["action"]["enum"]:
        assert tool_effect(tools.tools["code.workspace"], {"action": action}) == "read"
    for name in ["code.workspace", "code.edit"]:
        with pytest.raises(ToolFailure, match="only inspect script"):
            scoped.call(None, name, {"action": "write"})


def test_scoped_material_counts_retain_study_scope_and_distinguish_absence():
    from grammosaic.assistant.tasks.followup import scoped_state

    state = {"materials": [{"id": "a", "measurement": {"id": "m1"}},
                           {"id": "b", "measurement": {"id": "m2"}}], "bag": ["a"], "files": []}
    scoped = scoped_state(state, {"a"})
    assert [m["id"] for m in scoped["materials"]] == ["a"]
    assert scoped["study_counts"] == {"materials": 2, "bag": 1, "files": 0}
    assert scoped_state(scoped, set())["study_counts"] == scoped["study_counts"]
    assert "study_counts" not in scoped_state({}, set())


def test_background_readers_can_open_frozen_design_and_coverage_only(tools):
    from grammosaic.assistant.tools.native_bindings import NativeBindings
    from grammosaic.assistant.tools.types import background_operation, background_reader

    binding = NativeBindings()
    binding.tools = tools
    binding.requirements = SimpleNamespace(background_delivery=True)
    for name, mode, fields in [
        ("exploration.form", "read", {"design_ref"}),
        ("exploration.imputation", "coverage", {
            "sample_ref", "target_column", "predictor_columns",
        }),
    ]:
        schema = binding.tool_schema(name)
        assert background_reader(tools.tools[name])
        assert background_operation(tools.tools[name], {"mode": mode})
        assert set(schema["properties"]) == {"mode"} | fields
        assert schema["properties"]["mode"]["const"] == mode
        assert set(schema["required"]) >= fields
    for name in (
        "exploration.sensitivity", "exploration.pairing_compare", "exploration.masked_prediction",
    ):
        assert not background_reader(tools.tools[name])
    binding.requirements.background_delivery = False
    assert "imputations" in binding.tool_schema("exploration.imputation")["properties"]
