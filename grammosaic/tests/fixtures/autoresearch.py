"""Synthetic persisted research work shared by delegation and automatic research tests."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.research import delegations as d
from grammosaic.storage.workspace import ResearchRecord, TaskRow
from tests.fixtures.assistant.native import current_frame, response, tool_receipts
from tests.fixtures.workspace import op


def read_reviewed_report(runtime, ctx, report_id, workers):
    """Perform the author reads required to publish a report in a synthetic study."""
    from grammosaic.assistant.tasks.execution import DurableTools

    task = runtime.store.get(ctx.owner, ctx.research_id, ctx.task_id)
    tools = DurableTools(runtime, task, task["generation"], lambda *_: None)
    result = tools.call(ctx, "workspace.report.read", {"report_id": report_id})
    assert result.status == "ok", result.error
    for worker in workers:
        result = tools.call(ctx, "research.worker.read", {"worker_id": worker["id"]})
        assert result.status == "ok", result.error


def run_observed(f, row, decisions, *, automatic, before_response=None):
    """Execute the maintained worker and inspect every actual provider input."""
    frames = []
    requests = []

    class Client:
        client = None
        discovered = False
        browsed = False

        async def respond(self, **args):
            requests.append(deepcopy(args["input"]))
            frame = current_frame(args["input"])
            frames.append({
                **frame,
                "native_functions": {
                    tool["name"] for tool in args["tools"] if tool.get("type") == "function"
                },
            })
            if before_response is not None:
                await before_response(frame)
            active = {(item["id"], item["part"]) for item in frame["active_skills"]}
            delegated = bool(automatic or frame.get("autoresearch"))
            assert (("research", "delegation") in active) is delegated
            if automatic:
                automatic_frame = frame["autoresearch"]
                assert automatic_frame["delegation_id"] == row["delegation_id"]
                delegation = next(
                    item
                    for item in f.service.get(f.owner, f.research["id"])["delegations"]
                    if item["id"] == row["delegation_id"]
                )
                assert automatic_frame["runs"]["tool"] == "code.list"
                assert frame["delegation"]["status"] == delegation["status"]
            if not self.browsed:
                self.browsed = True
                return response({"step": {"kind": "tools", "names": ["discover:functions"]}}), {}
            if not self.discovered:
                self.discovered = True
                replies = list(tool_receipts(args["input"]))
                directories = [
                    item["catalogue"]["results"][0]["tools"]
                    for item in replies if "catalogue" in item
                ]
                assert directories, replies
                names = [item["name"] for item in directories[0]]
                return response({"step": {"kind": "tools", "names": names}}), {}
            decision = decisions.pop(0)
            return response(decision()), {"source": "synthetic_strategy_decision"}

        async def close(self):
            pass

    f.runtime.client_factory = Client
    f.runtime._execute(f.owner, f.research["id"], row)
    result = f.runtime.store.get(f.owner, f.research["id"], row["id"])
    assert result["status"] == "succeeded", [
        event["data"]
        for event in f.runtime.store.events(f.owner, f.research["id"], row["id"])
        if event["kind"] == "error"
    ]
    assert not decisions
    assert frames
    return result, frames, requests


@pytest.fixture
def ordinary(clients, monkeypatch):
    from tests.fixtures.workspace import create

    client, _, _ = clients
    research = create(client)
    actions = client.app.state.actions
    monkeypatch.setattr(actions.runtime, "submit", lambda *args: None)
    with actions.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
    state = d.start_research(
        actions.research,
        owner,
        research["id"],
        d.StartResearchDelegation(**op(
            request="Explore available materials and write a formal report.",
            requested_outputs=["report"],
        )),
    )
    value = state["delegations"][0]
    with actions.database.session() as session:
        session.get(TaskRow, value["task_id"]).status = "running"
        session.commit()
    return SimpleNamespace(owner=owner, research=research), actions.research, value
