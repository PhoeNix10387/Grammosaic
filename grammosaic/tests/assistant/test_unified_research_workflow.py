"""Discovery and saved research edits share one native feedback conversation."""

# ruff: noqa: F401,F811
import json
from types import SimpleNamespace

from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.assistant.actions import action_lab, artifact, clients, owned, saved, start
from tests.fixtures.assistant.native import response


def test_discovery_publication_can_continue_to_save_and_read_a_plan(action_lab, monkeypatch):
    o = action_lab
    # Deterministic retrieval preserves installed original cards, without embeddings.
    source = o.service.research.evidence
    card = source.card("grambank:GB028")
    retrieval = SimpleNamespace(
        check=lambda: None,
        lexical=lambda *args, **kwargs: [card],
        semantic=lambda *args, **kwargs: [{"card": card, "score": 1.0}],
    )
    monkeypatch.setattr(ResearchTools, "retrieval_service", lambda self: retrieval)
    row = start(o, "Find clusivity variables, save a draft plan, then read it. Do not run.")
    calls = []
    published_measurement = {}
    registered_material = {}

    def native_tool(name, arguments):
        return response({"step": {"kind": "tool", "name": name, "arguments": arguments}})

    class Client:
        client = None

        async def respond(self, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                return response({"step": {
                    "kind": "tools", "names": ["variables.read", "workspace.bag.add"]
                }}), {}
            turn = len(calls) - 1
            if turn == 1:
                value = response(
                    {
                        "step": {
                            "kind": "search",
                            "question": "Clusivity",
                            "queries": [
                                {
                                    "concept": "Clusivity",
                                    "natural_language": "inclusive exclusive",
                                    "keywords": "clusivity",
                                }
                            ],
                        }
                    }
                )
            elif turn == 2:
                value = native_tool("variables.read", {"ids": ["grambank:GB028"]})
            elif turn == 3:
                feedback = next(
                    json.loads(item["output"])
                    for item in kwargs["input"]
                    if item.get("type") == "function_call_output"
                    and "batch" in json.loads(item["output"])
                )
                value = {
                    "id": "published",
                    "status": "completed",
                    "output": [
                        {
                            "type": "function_call",
                            "call_id": "publish-candidates",
                            "name": "publish_candidates",
                            "arguments": json.dumps(
                                {
                                    "batch": feedback["batch"],
                                    "text": "Original clusivity source card.",
                                    "groups": [
                                        {
                                            "group": 1,
                                            "candidates": [
                                                {"candidate": 1, "correspondence": "direct"}
                                            ],
                                        }
                                    ],
                                }
                            ),
                        }
                    ],
                }
            elif turn == 4:
                output = next(
                    item
                    for item in kwargs["input"]
                    if item.get("call_id") == "publish-candidates"
                    and item.get("type") == "function_call_output"
                )
                publication = json.loads(output["output"])
                assert "candidate_groups" in publication, publication
                published_measurement.update(
                    publication["candidate_groups"][0]["candidates"][0]["measurement"]
                )
                value = native_tool(
                    "workspace.bag.add",
                    {"variables": [published_measurement]},
                )
            elif turn == 5:
                names = {tool["name"] for tool in kwargs["tools"]}
                assert {"workspace__plan__save", "workspace__plan__read"}.isdisjoint(names)
                value = response(
                    {
                        "step": {
                            "kind": "tools",
                            "names": ["workspace.plan.save", "workspace.plan.read"],
                        }
                    }
                )
            elif turn == 6:
                names = {tool["name"] for tool in kwargs["tools"]}
                assert {"workspace__plan__save", "workspace__plan__read"} <= names
                state = o.service.research.get(o.owner, o.research["id"])
                registered_material.update(
                    next(m for m in state["materials"] if m["id"] == state["bag"][0])
                )
                value = native_tool(
                    "workspace.plan.save",
                    {"title": "Clusivity draft", "variables": [registered_material["id"]]},
                )
            elif turn == 7:
                plan = artifact(o, row, "workspace.plan.save")["data"]["value"]
                value = native_tool("workspace.plan.read", {"plan_id": plan["id"]})
            elif turn == 8:
                read = artifact(o, row, "workspace.plan.read")["data"]["value"]
                assert read["variables"] == [registered_material]
                value = response(
                    {
                        "step": {
                            "kind": "answer",
                            "text": "The source card and saved draft are ready.",
                        }
                    }
                )
            else:
                raise AssertionError("Unexpected extra model call")
            return value, {"source": "synthetic_native_response"}

        async def close(self):
            pass

    o.runtime.client_factory = Client
    o.runtime._execute(o.owner, o.research["id"], row)
    final = o.runtime.store.get(o.owner, o.research["id"], row["id"])
    assert final["status"] == "succeeded", json.dumps([
        event
        for event in o.runtime.store.events(o.owner, o.research["id"], row["id"])
        if event["kind"] == "error" or (
            event["kind"] == "tool_completed" and event["data"].get("status") == "error"
        )
    ], ensure_ascii=False)
    assert len(calls) == 9
    definition = artifact(o, row, "variables.read")["data"]["items"][0]["definition"]
    assert (
        final["result"]["candidate_groups"][0]["candidates"][0]["measurement_definition"]
        == definition
    )
    assert final["result"]["search_plan"]["branches"][0]["concept"] == "Clusivity"
    events = o.runtime.store.events(o.owner, o.research["id"], row["id"])
    candidates = [event["data"] for event in events if event["kind"] == "candidate_group"]
    assert candidates[0]["status"] == "available"
    assert candidates[-1]["candidates"][0]["measurement"] == published_measurement
    assert candidates[-1]["candidates"][0]["measurement_definition"] == definition
    current = o.service.research.get(o.owner, o.research["id"])
    assert current["plans"][0]["variables"] == [registered_material]
    assert not o.service.executor.calls
