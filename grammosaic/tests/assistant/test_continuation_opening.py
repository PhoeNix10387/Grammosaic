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


def test_resume_product_directory_keeps_original_scopes_and_locators():
    products = [
        {
            "measurement": {"id": "m0"},
            "input_scopes": [{"material_ids": ["x"]}],
            "meaning": {
                "membership_read": {
                    "tool": "workspace.transform.read",
                    "arguments": {"variable_id": "m0", "reading": "product"},
                }
            },
        },
        {"measurement": {"id": "m1"}, "input_scopes_ref": "#/products/0/input_scopes"},
    ]
    state = {
        "delegation": {"id": "d", "targets": [{"id": "m1"}]},
        "research_state": {"products": products},
    }
    projected = continuation_frame(state)["research_state"]["products"]
    assert projected == products
    assert projected[0]["input_scopes"] == [{"material_ids": ["x"]}]
    assert projected[0]["meaning"]["membership_read"]["arguments"]["variable_id"] == "m0"


def test_reconstructed_state_after_local_change_matches_fresh_projection():
    state = {
        "delegation": {"id": "d", "targets": []},
        "research_state": {
            "materials": [
                {"id": "a", "name": "Earlier", "scope": {"families": ["A"]}, "in_bag": True},
                {"id": "b", "name": "Second", "scope": None, "in_bag": True},
            ]
        },
    }
    registry = SimpleNamespace(catalogue=lambda: [])
    prompt = SessionPrompt(state, [], registry)
    prompt.messages("guide", [], [])
    material = state["research_state"]["materials"][0]
    material.update(name="Narrower", scope={"families": ["B"]})
    updated = prompt.messages("guide", [], [])

    delta = json.loads(updated[-1]["content"])
    patch = delta["object_updates"]["research_state"]["directory_updates"]["materials"]
    assert patch["upsert"] == [material]
    assert (
        current_frame(updated)["research_state"]
        == current_frame(SessionPrompt(state, [], registry).messages("guide", [], []))[
            "research_state"
        ]
    )
