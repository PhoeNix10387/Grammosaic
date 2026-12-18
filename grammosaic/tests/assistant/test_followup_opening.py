"""Ordinary turns retain referents, original wording and scientific qualifications."""

import json
from types import SimpleNamespace

import pytest

from grammosaic.assistant.tasks.followup import conversation_index
from grammosaic.assistant.tasks.object_readings import object_readings
from grammosaic.assistant.tasks.session import SessionPrompt
from grammosaic.errors import NotFoundError


def event(task, eid, role, text):
    source, kind = ("user_request", "message") if role == "user" else ("assistant", "result")
    return dict(task_id=task, generation=1, event_id=eid, source=source, kind=kind, text=text)


def test_branch_context_keeps_original_proposal_and_expert_correction_separate():
    history = [
        event("a", 1, "user", "Compare the alternatives."),
        event("a", 2, "assistant", "I suggest separating subgroup A."),
        event("b", 3, "user", "How do I interpret the map?"),
        event("b", 4, "assistant", "Map explanation."),
    ]
    frame = {
        "_user_followup": True,
        "_followup_parent": "a",
        "current_request": {
            "source": "actual_user_message",
            "text": "What about the other one?",
            "screen_focus_at_send": {"kind": "material", "material_id": "b"},
        },
        "references": [{"kind": "material", "request": {"material_id": "a"}}],
        "research_state": {"materials": [{"id": "a"}, {"id": "b"}], "requirements": []},
        "research_memory": {
            "entries": [
                {
                    "id": "rule",
                    "record_type": "expert_guidance",
                    "summary": "Keep dialects separate.",
                },
                {"id": "new", "targets": [{"id": "a"}], "supersedes": "old"},
                {"id": "old", "status": "superseded"},
                {"id": "unrelated", "targets": [{"id": "b"}]},
            ]
        },
        "current_work": {"pending_questions": ["still waiting"]},
    }
    registry = SimpleNamespace(catalogue=lambda: [])
    prompt = SessionPrompt(frame, history, registry)
    messages = prompt.messages("guidance", [], [])
    opening = json.loads(messages[1]["content"])
    assert [e["text"] for e in opening["recent_conversation"]] == [
        history[0]["text"],
        history[1]["text"],
    ]
    assert [(d["task_id"], d["question"], d["answer"]) for d in opening["previous_turns"]] == [
        ("a", 1, 2),
        ("b", 3, 4),
    ]
    assert [r["id"] for r in opening["research_memory"]["entries"]] == ["rule", "new", "old"]
    assert opening["research_state"]["materials"] == [{"id": "a"}]
    assert opening["current_work"] == frame["current_work"]
    assert messages[-1]["content"] == frame["current_request"]["text"]
    assert prompt._last_frame == opening
    # A host continuation or a newly granted mandate must recover its wider frame.
    frame["delegation"] = {"id": "mandate"}
    next_opening = json.loads(
        SessionPrompt(frame, history, registry).messages("", [], [])[1]["content"]
    )
    assert len(next_opening["recent_conversation"]) == 4
    assert next_opening["research_state"]["materials"] == frame["research_state"]["materials"]
    assert "_user_followup" not in next_opening


def test_background_delivery_does_not_displace_latest_user_exchange():
    history = [
        event("question", 1, "user", "Separate the two populations."),
        event("question", 2, "assistant", "I will compare them."),
        event("fit", 3, "assistant", "The comparison is ready."),
    ]
    text, locations, _ = conversation_index(history)
    assert [i["event_id"] for i in text] == [1, 2, 3]
    assert locations[-1]["answer"] == 3


def test_unavailable_screen_never_substitutes_another_sample_or_changes_write_scope(monkeypatch):
    def missing(service, owner, research_id, sample, selection):
        assert (owner, research_id, sample) == ("owner", "study", "sample")
        raise NotFoundError("Missing original")

    monkeypatch.setattr("grammosaic.research.common_samples.read_sample_location", missing)
    svc = SimpleNamespace()
    ctx = SimpleNamespace(owner="owner", research_id="study", research={"materials": []}, references=[])
    screen = dict(kind="common_sample", sample_ref="sample")
    assert object_readings(svc, ctx, screen) == [
        {"kind": "common_sample", "source": "screen", "status": "unavailable"}
    ]
    assert ctx.references == []
    ctx.references = [
        {"kind": "material", "request": {"kind": "material", "material_id": "other"}, "value": {}}
    ]
    assert object_readings(svc, ctx, screen) == []
    ctx.research["materials"].append({"id": "other"})
    [selected] = object_readings(svc, ctx, screen)
    assert selected["source"] == "attachment" and selected["kind"] == "material"
    assert selected["current_distribution_read"]["arguments"] == {"query": {"variables": ["other"]}}


@pytest.mark.parametrize("visible", [False, True])
def test_records_have_one_origin_and_unknown_inputs_remain_accessible(visible):
    frame = {
        "_user_followup": True,
        "current_request": {"source": "actual_user_message", "text": "And then?"},
        "research_state": {
            "requirements": [{"id": "rule", "version": 1, "text": "Keep the whole sample"}]
        },
        "research_memory": {
            "entries": [{"id": "requirement:rule:1", "summary": "Keep the whole sample"}]
        },
    }
    if visible:
        frame["current_request"]["screen_focus_at_send"] = {
            "kind": "activity",
            "activity_id": "visible",
        }
    evidence = [
        {
            "tool": "evidence.result",
            "result_ref": "E2",
            "original_ref": "E1#/data",
            "reading_kind": "coverage",
            "input": {"result_ref": "E1#/data"},
        }
    ]
    msgs = SessionPrompt(frame, [], SimpleNamespace(catalogue=lambda: [])).messages(
        "", [], evidence
    )
    view = json.loads(msgs[1]["content"])
    assert (
        view["research_state"]["requirements"][0]["record_id"]
        == view["research_memory"]["entries"][0]["id"]
    )
    assert view["saved_evidence"][0]["original_ref"] == "E1#/data"
    assert "input" not in view["saved_evidence"][0]


def test_unseen_audit_fields_are_returned_when_requested():
    from grammosaic.assistant.workflows.segment_supply import segment_feedback

    entry = {
        "id": "r",
        "record_type": "expert_guidance",
        "summary": "Use the observed-language denominator.",
        "evidence_refs": ["E1.row3"],
        "read": {"tool": "research.record.read", "arguments": {"record_id": "r"}},
    }
    frame = {
        "_user_followup": True,
        "current_request": {"source": "actual_user_message", "text": "Which sample?"},
        "research_memory": {"entries": [entry]},
    }
    prompt = SessionPrompt(frame, [], SimpleNamespace(catalogue=lambda: []))
    prompt.messages("guidance", [], [])
    shown = prompt._last_frame["research_memory"]["entries"][0]
    assert shown["summary"] == entry["summary"]
    assert shown["evidence_refs_count"] == 1 and "evidence_refs" not in shown
    requested = {
        "tool": "research.memory",
        "status": "ok",
        "result_ref": "E2",
        "data": {"value": {"entries": [{**entry, "entry_read": "E2.entry"}]}},
    }
    assert segment_feedback(requested, context=prompt._last_frame, supplied={}) == requested


def test_failed_code_and_unrelated_attachment_details_have_exact_original_readers():
    frame = {
        "_user_followup": True,
        "current_request": {"source": "actual_user_message", "text": "Why did this fail?"},
    }
    evidence = [
        {
            "tool": "code.execute",
            "status": "error",
            "result_ref": "E9",
            "input": {"code": "private-long-program", "inputs": [1, 2, 3]},
        }
    ]
    msgs = SessionPrompt(frame, [], SimpleNamespace(catalogue=lambda: [])).messages(
        "", [], evidence
    )
    item = json.loads(msgs[1]["content"])["saved_evidence"][0]
    assert item["status"] == "error" and item["failed_input_read"] == "E9#/input"
    assert "private-long-program" not in str(msgs)


def test_selection_follows_members_across_runs_and_separates_same_turn_operations():
    from grammosaic.assistant.tasks.followup import relevant_memory
    from grammosaic.research.objects import RecordTarget

    def source(run, file):
        return {"kind": "code", "id": run, "artifact_name": file}

    def operation(identity, target):
        return {
            "id": identity, "reading_role": "context", "status": "active", "read_by_id": True,
            "origin": {"actor": "assistant"}, "source_task": "previous", "targets": [target],
        }

    plotted = source("draw", "means.csv")
    members = source("older", "societies.csv")
    entries = [
        operation("operation:plotted", plotted), operation("operation:members", members),
        operation("operation:sibling", source("draw", "other.csv")),
        operation("operation:unrelated", source("parallel", "other.csv")),
        {"id": "finding", "source_task": "previous", "targets": [plotted],
         "related_record_ids": ["expert"]},
        {"id": "expert", "record_type": "expert_guidance", "targets": [members],
         "summary": "Keep individual societies distinguishable."},
    ]
    targets = [RecordTarget.model_validate(v) for v in (plotted, members)]
    shown = relevant_memory(entries, {"draw", "older"}, set(), {"previous"}, set(), targets)
    assert {r["id"] for r in shown} == {"operation:plotted", "operation:members", "finding", "expert"}
    explicit = relevant_memory(entries, {"draw", "older"}, {"operation:sibling"}, {"previous"}, set(), targets)
    assert "operation:sibling" in {r["id"] for r in explicit}


def test_old_answer_brings_current_revision_and_scoped_expert_reason():
    history = [event("old-turn", 100, "assistant", "Originally we counted both forms.")]
    records = [
        {"id": "old", "source_task": "old-turn", "status": "superseded", "superseded_by": "new"},
        {
            "id": "new",
            "supersedes": "old",
            "summary": "Only the productive form qualifies.",
            "status": "active",
            "targets": [{"id": "measure-a"}],
        },
        {
            "id": "review",
            "judgment_review": {
                "reviewed_record_id": "old",
                "resulting_record_id": "new",
                "trigger_record_ids": ["correction"],
            },
        },
        {
            "id": "correction",
            "record_type": "expert_guidance",
            "targets": [{"id": "measure-a"}],
            "summary": "Exclude lexical remnants.",
        },
        {
            "id": "another-review",
            "judgment_review": {
                "reviewed_record_id": "elsewhere",
                "trigger_record_ids": ["correction"],
            },
        },
        {"id": "elsewhere", "summary": "Independent interpretation."},
        {"id": "local", "origin": {"actor": "user"}, "targets": [{"id": "measure-b"}]},
        {"id": "global", "record_type": "expert_guidance", "summary": "Preserve source coding."},
    ]
    frame = {
        "_user_followup": True,
        "current_request": {
            "source": "actual_user_message",
            "text": "Does that conclusion still hold?",
        },
        "research_memory": {"entries": records},
    }
    msg = SessionPrompt(frame, history, SimpleNamespace(catalogue=lambda: [])).messages("", [], [])
    view = json.loads(msg[1]["content"])
    selected = {i["id"]: i for i in view["research_memory"]["entries"]}
    assert set(selected) == {"old", "new", "review", "correction", "global"}
    assert selected["new"]["summary"] == records[1]["summary"]
    assert selected["old"]["superseded_by"] == "new"
    assert selected["correction"]["summary"] == records[3]["summary"]


@pytest.mark.parametrize(
    "tool,field,units,suffix",
    [
        ("web.fetch", "passages", ["Khasi examples", "other", "KHASI"], ""),
        (
            "literature.contents",
            "units",
            [{"text": "Khasi"}, {"text": None}, {"text": "KHASI text"}],
            "/text",
        ),
    ],
)
def test_passage_lookup_locates_original_text_only(tool, field, units, suffix):
    from grammosaic.assistant.tools.contracts import PassageLookup, ResultInput
    from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
    from grammosaic.assistant.tools.types import Invocation, ToolFailure

    reader = EvidenceTools()
    ctx = Invocation(
        "owner",
        "study",
        {},
        results={
            "r": {
                "status": "ok",
                "tool": tool,
                "result_ref": "r",
                "data": {"value": {field: units}},
            }
        },
    )

    def find(ref, text):
        return reader.find_passages(ctx, PassageLookup(result_ref=ref, text=text))["value"]

    hits = find("r", "khasi")
    assert hits["searched_units"] == 3
    assert hits["matched_passages"] == [f"r#/data/value/{field}/{i}{suffix}" for i in (0, 2)]
    for hit in hits["matched_passages"]:
        assert "khasi" in reader.result(ctx, ResultInput(result_ref=hit))["value"].casefold()
    assert "original_text" not in hits
    originals = reader.find_passages(ctx, PassageLookup(
        result_ref="r", text="kHaSi", include_text=True,
    ))["value"]["original_text"]
    assert originals == {
        hit: reader.result(ctx, ResultInput(result_ref=hit))["value"]
        for hit in hits["matched_passages"]
    }
    assert find("r", "absent")["matched_passages"] == []
    first = hits["matched_passages"][0]
    assert find(first, "khasi")["matched_passages"] == [first]
    assert find(first, "khasi")["searched_units"] == 1
    with pytest.raises(ToolFailure):
        find(f"r#/data/value/{field}/10", "khasi")
    ctx.worker_scope = {"review": {"facts": {"nodes": {}}}}
    ctx.loaded_evidence_refs.add("r")
    with pytest.raises(ToolFailure, match="scope") as error:
        find("r", "khasi")
    assert error.value.code == "invalid_authorization"


def test_source_selection_and_condition_remain_visible_from_another_page():
    reading = {
        "id": "req",
        "version": 1,
        "text": "Use this candidate only for this row.",
        "references": [{"kind": "code", "run_id": "table", "artifact_name": "pairs.csv", "row_indices": [46]}],
    }
    record = {
        "id": "requirement:req:1",
        "origin": {"actor": "user"},
        "record_type": "expert_guidance",
        "summary": reading["text"],
    }
    for run in ("table", "unrelated"):
        frame = {
            "_user_followup": True,
            "current_request": {"source": "actual_user_message", "text": "What changed?"},
            "references": [{"kind": "code", "request": {"kind": "code", "run_id": run}}],
            "research_memory": {"entries": [record]},
            "research_state": {"requirements": [reading]},
        }
        msg = SessionPrompt(frame, [], SimpleNamespace(catalogue=lambda: [])).messages("", [], [])
        opening = json.loads(msg[1]["content"])
        [rule] = opening["research_state"]["requirements"]
        [memory] = opening["research_memory"]["entries"]
        assert rule["record_id"] == memory["id"] == record["id"]
        assert memory["summary"] == reading["text"]
        assert rule["references"] == reading["references"]


def test_historical_frozen_input_keeps_callable_locator_after_directory_compaction():
    arguments = {"run_id": "r1", "matching_file": "frozen-societies"}
    frame = {"_user_followup": True, "current_request": {"source": "actual_user_message",
             "text": "Show a pairing from the saved data."}}
    receipt = {"tool": "code.read", "status": "ok", "result_ref": "E1",
               "bound_matching_rules": {"rule": {"inputs": [
                   {"example_read": {"tool": "code.read", "arguments": arguments}},
               ]}}}
    messages = SessionPrompt(frame, [], SimpleNamespace(catalogue=lambda: [])).messages(
        "guide", [], [receipt]
    )
    entry = json.loads(messages[1]["content"])["saved_evidence"][0]
    assert entry["frozen_assignment_reads"] == {"tool": "code.read", "inputs": [arguments]}


def test_focused_chart_and_memory_reader_share_the_exact_object_address():
    from grammosaic.assistant.tasks.followup import followup_frame
    from grammosaic.assistant.tasks.memory import discussion_targets, select_entries
    from grammosaic.research.memory_contracts import MemoryEntry

    def code(name=None, marks=None, run="run"):
        return {k: v for k, v in {
            "kind": "code", "id": run, "artifact_name": name, "selection_ids": marks,
        }.items() if v is not None}

    def finding(identity, target, **fields):
        return {
            "id": identity, "kind": "evidence", "text": identity, "summary": identity,
            "record_type": "finding", "targets": [target], "source_task": "previous", **fields,
        }

    ref = {"kind": "code", "run_id": "run", "artifact_name": "figure.view.json",
           "selection_ids": ["west", "central"]}
    records = [
        finding("whole-run", code()),
        finding("whole-figure", code("figure.view.json")),
        finding("west", code("figure.view.json", ["west"])),
        finding("east", code("figure.view.json", ["east"])),
        finding("sibling", code("second.view.json")),
        finding("other-run", code("figure.view.json", ["west"], "unrelated")),
        finding("table", code("groups.csv", run="source-run")),
        finding("other-table", code("checks.csv", run="source-run")),
        finding("old", code("second.view.json"), status="superseded", superseded_by="west"),
    ]
    # The source table can belong to a different run. Reusing a filename alone
    # must not recover a different plot; a real correction edge stays visible.
    reading = {
        "kind": "code", "run_id": "run", "artifact_name": ref["artifact_name"],
        "encoding": {"source": {"run_id": "source-run", "artifact_name": "groups.csv"}},
    }
    targets, _ = discussion_targets([ref], object_readings=[reading])
    good = {"whole-run", "whole-figure", "west", "table", "old"}
    visible = select_entries([MemoryEntry.model_validate(row) for row in records], targets=targets)
    assert {row.id for row in visible} >= good - {"old"}
    assert not {row.id for row in visible} & {"sibling", "east", "other-table", "other-run"}
    frame = {
        "current_request": {"source": "actual_user_message", "screen_focus_at_send": ref},
        "research_memory": {"entries": records}, "object_readings": [reading],
    }
    memory = followup_frame(frame, [])["research_memory"]["entries"]
    assert {row["id"] for row in memory} == good
    assert next(row for row in memory if row["id"] == "old")["focus_relation"].startswith("linked")
    # Current wording can point back to the prior exchange without adopting its
    # other plot. Explicitly requested siblings remain available side by side.
    parent = event("previous", 88, "assistant", "There are two figures.")
    names = {row["id"] for row in followup_frame(frame, [parent])["research_memory"]["entries"]}
    assert not names & {"sibling", "east", "other-table"}
    frame["references"] = [ref, {**ref, "artifact_name": "second.view.json", "selection_ids": None}]
    names = {row["id"] for row in followup_frame(frame, [])["research_memory"]["entries"]}
    assert {"sibling", "whole-run", "west"} <= names


def test_explicit_guidance_scope_and_attached_example_are_independent():
    from grammosaic.assistant.tasks.followup import followup_frame

    example = {"kind": "code", "run_id": "run", "artifact_name": "plot.view.json",
               "selection_ids": ["east"]}
    material = {"kind": "material", "id": "m1"}
    rules = [
        {"id": name, "record_id": name, "targets": targets, "text": name, "references": [example]}
        for name, targets in (("whole study", []), ("one material", [material]))
    ]
    for focus, expected in (
        (example, {"whole study"}),
        ({"kind": "material", "material_id": "m1"}, {"whole study", "one material"}),
        ({"kind": "material", "material_id": "other"}, {"whole study"}),
    ):
        frame = {
            "current_request": {"source": "actual_user_message", "screen_focus_at_send": focus},
            "research_state": {"requirements": rules},
            "research_memory": {"entries": [
                {"id": req["id"], "record_type": "expert_guidance", "source_task": "p",
                 "summary": req["text"], "targets": req["targets"]}
                for req in rules
            ]},
        }
        view = followup_frame(frame, [event("p", 1, "assistant", "Earlier discussion")])
        assert {r["id"] for r in view["research_state"]["requirements"]} == expected
        assert {r["id"] for r in view["research_memory"]["entries"]} == expected
        assert all(r["references"] == [example] for r in view["research_state"]["requirements"])
