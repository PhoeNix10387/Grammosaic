import json
from copy import deepcopy
from types import SimpleNamespace

from grammosaic.assistant.tasks.continuation import continuation_frame
from grammosaic.assistant.tasks.session import SessionPrompt
from tests.fixtures.assistant.native import current_frame


def test_resuming_preserves_questions_selected_events_and_current_expert_correction():
    def delivery(i, **extra):
        return dict(
            source="assistant",
            kind="result",
            task_id=str(i),
            generation=1,
            event_id=i,
            text=f"Reply {i}",
            next_steps=[f"Proposal {i}"],
            **extra,
        )

    events = [
        delivery(1),
        delivery(2),
        delivery(3),
        delivery(4, status="needs_clarification"),
        dict(event_id=5, kind="message", source="user_request", text="同码社会仍要分开。"),
        delivery(6),
    ]
    op = dict(
        id="operation:1",
        status="active",
        reading_role="context",
        origin={"actor": "assistant"},
        read_by_id=True,
        summary="Updated scope",
        related_record_ids=["expert:1"],
        targets=[{"id": "m0"}],
    )
    entries = [
        op,
        dict(op, id="operation:2", pending_impacts=["m0"]),
        dict(id="expert:1", status="active", summary="保留各社会观察。", supersedes="old"),
        dict(id="old", status="superseded", superseded_by="expert:1"),
    ]
    frame = dict(
        delegated_request={"task_id": "origin", "text": "核查同码社会"},
        recent_conversation=events,
        research_memory={"entries": entries},
        selected_recommendation={"task_id": "2", "generation": 1},
        references=[
            {
                "kind": "activity",
                "request": {"activity_id": "a"},
                "value": {"original_message": {"event_id": 3, "task_id": "3"}},
            }
        ],
    )
    original = deepcopy(frame)
    projected = continuation_frame(frame)
    history = projected["recent_conversation"]
    assert "text" not in history[0]
    assert history[0]["next_steps"] == ["Proposal 1"]
    assert (history[0]["task_id"], history[0]["event_id"]) == ("1", 1)
    assert history[1:] == events[1:]
    memory = projected["research_memory"]["entries"]
    assert memory[1:] == entries[1:]
    assert memory[0]["read_by_id"] and memory[0]["related_record_ids"] == ["expert:1"]
    assert "targets" not in memory[0]
    assert frame == original


def test_resume_plan_directory_keeps_frozen_mounts_and_fields_referenced_by_another_plan():
    plans = [
        dict(
            id="p0",
            read="reader0",
            variables=[
                {"id": "m0", "role": "x", "categories": ["no", "yes"]},
                {"id": "m1", "role": "y", "categories": ["a", "b"], "event_codes": ["b"]},
            ],
            preparation={"id": "j0", "code_input": "frozen-j0"},
        ),
        dict(
            id="p1",
            read="reader1",
            variables=[
                {"id": "m0", "role": "x", "categories_ref": "#/plans/0/variables/0/categories"}
            ],
        ),
    ]
    state = {
        "delegation": {"id": "d", "targets": [{"id": "p1"}]},
        "research_state": {"plans": plans},
    }
    projected = continuation_frame(state)["research_state"]["plans"]
    assert projected[1] == plans[1]
    assert projected[0]["variables"][0]["categories"] == ["no", "yes"]
    assert projected[0]["variables"][1] == {"id": "m1", "role": "y", "event_codes": ["b"]}
    assert projected[0]["preparation"] == plans[0]["preparation"]


def test_reconstructed_state_after_local_change_matches_fresh_projection():
    state = {
        "delegation": {"id": "d", "targets": []},
        "research_state": {
            "plans": [
                {
                    "id": "a",
                    "read": "reader",
                    "version": 1,
                    "model": {"phylogeny": False},
                    "preparation": {"id": "f1", "code_input": "frozen-f1"},
                },
                {"id": "b", "version": 2, "read": "reader"},
            ]
        },
    }
    registry = SimpleNamespace(catalogue=lambda: [])
    prompt = SessionPrompt(state, [], registry)
    prompt.messages("guide", [], [])
    plan = state["research_state"]["plans"][0]
    plan.update(version=2, model={"phylogeny": True})
    updated = prompt.messages("guide", [], [])

    delta = json.loads(updated[-1]["content"])
    patch = delta["object_updates"]["research_state"]["directory_updates"]["plans"]
    assert patch["upsert"] == []
    assert (
        current_frame(updated)["research_state"]
        == current_frame(SessionPrompt(state, [], registry).messages("guide", [], []))[
            "research_state"
        ]
    )
    assert patch["entry_updates"][0]["changes"]["replace"] == {
        "version": 2,
        "model": {"phylogeny": True},
    }
