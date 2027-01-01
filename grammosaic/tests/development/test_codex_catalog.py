"""A menu revision must decode to exactly what validation and execution will use."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.platform.codex_cli import ContinuousCodexClient


def menu():
    return {
        "type": "function", "name": "write", "strict": False, "description": "Review or write.",
        "parameters": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "rows": {"type": "array", "items": {"$ref": "#/$defs/Row"}},
                "write": {"$ref": "#/$defs/Target"},
                "scope": {"type": "string", "description": "Locate original records. " * 50},
            },
            "required": ["rows"],
            "$defs": {
                "Row": {"type": "string", "description": "A label from the source. " * 50},
                "Target": {"type": "string", "enum": ["table", "chart"]},
            },
        },
    }


def decode(previous, delta):
    """Independent simulation of the model-facing instruction, without a schema resolver."""
    result = deepcopy(delta)
    reuse = result.pop("reuse")
    if reuse == "parameters":
        result["parameters"] = previous["parameters"]
    else:
        for section, keys in reuse.items():
            for key in keys:
                assert key not in result["parameters"][section]
                result["parameters"][section][key] = previous["parameters"][section][key]
    return result


def client_with_confirmed(tool):
    cursor = SimpleNamespace(claim=lambda: "current", prompt_state={}, tool_catalog=None)
    cursor.save = lambda tid, **state: vars(cursor).update(state)
    client = ContinuousCodexClient()
    client.bind_research_thread(cursor)
    assert client.project_tools([tool]) == [tool]
    client.checkpoint_tools({"codex_thread_id": "current"}, [tool])
    return client, cursor


def test_current_menu_revision_copies_exact_fields_and_never_grants_an_omitted_option():
    first = menu()
    client, cursor = client_with_confirmed(first)
    narrow = deepcopy(first)
    narrow["description"] = "Review only."
    del narrow["parameters"]["properties"]["write"]
    del narrow["parameters"]["$defs"]["Target"]
    before = deepcopy(cursor.tool_catalog)
    wire = client.project_tools([narrow])
    assert wire["upsert"] == wire["remove"] == []
    [patch] = wire["revise"]
    assert patch["reuse"] == {"properties": ["rows", "scope"], "$defs": ["Row"]}
    assert decode(first, patch) == narrow
    assert cursor.tool_catalog == before
    assert client.project_tools([narrow]) == wire
    client.checkpoint_tools({"codex_thread_id": "current"}, [narrow])
    assert client.project_tools([narrow]) is None
    assert "A label from" not in str(cursor.tool_catalog)
    assert client.project_tools([first])["restore"] == [
        {"name": "write", "fields": ["rows", "scope", "write"]},
    ]


def test_changed_constraints_are_always_delivered_in_full():
    old = menu()
    client, _ = client_with_confirmed(old)
    updated = deepcopy(old)
    updated["parameters"]["$defs"]["Row"]["type"] = "number"
    updated["parameters"]["required"] = ["rows", "scope"]
    updated["parameters"]["properties"]["rows"]["minItems"] = 1
    patch = client.project_tools([updated])["revise"][0]
    assert "rows" not in patch["reuse"]["properties"]
    assert "Row" not in patch["reuse"]["$defs"]
    assert decode(old, patch) == updated
    client.checkpoint_tools({"codex_thread_id": "current"}, [updated])
    renamed = {**updated, "description": "Use only for a saved draft."}
    patch = client.project_tools([renamed])["revise"][0]
    assert patch["reuse"] == "parameters"
    assert decode(updated, patch) == renamed
    # Native dictionary equality conflates 1 and 1.0. Keep the original serialization.
    number = deepcopy(updated)
    number["parameters"]["properties"]["rows"]["minItems"] = 1.0
    assert "rows" not in client.project_tools([number])["revise"][0]["reuse"]["properties"]


@pytest.mark.parametrize("state", ["removed", "resume", "compaction", "interrupted", "mutated"])
def test_revisions_need_a_confirmed_active_prior_definition_in_this_context(state):
    first = menu()
    new = {**deepcopy(first), "description": "Read only."}
    client, cursor = client_with_confirmed(first)
    transport = {"codex_thread_id": "current"}
    if state == "resume":
        client.bind_research_thread(cursor)
    elif state == "removed":
        client.checkpoint_tools(transport, [])
    elif state == "mutated":
        first["parameters"]["properties"]["rows"]["type"] = "string"
    else:
        flag = "codex_context_compacted" if state == "compaction" else "codex_interrupted"
        client.checkpoint_tools({**transport, flag: True}, [first])
    wire = client.project_tools([new])
    assert (wire if isinstance(wire, list) else wire["upsert"]) == [new]
