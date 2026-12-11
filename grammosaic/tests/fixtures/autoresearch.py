"""Synthetic persisted research work shared by delegation and automatic research tests."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.storage import PreparationRow, ResearchRecord, TaskRow
from grammosaic.research import delegations as d
from grammosaic.research.objects import SaveWorkspacePlan
from tests.fixtures.assistant.frozen_reviews import specification
from tests.fixtures.assistant.native import current_frame, response, tool_receipts
from tests.fixtures.measurements import bind_frozen_preparation
from tests.fixtures.requested_analysis import design_from_specification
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
            assert (("research", "entry") in active) is bool(automatic or frame.get("autoresearch"))
            if automatic:
                automatic_frame = frame["autoresearch"]
                assert automatic_frame["delegation_id"] == row["delegation_id"]
                delegation = next(
                    item
                    for item in f.service.research.get(f.owner, f.research["id"])["delegations"]
                    if item["id"] == row["delegation_id"]
                )
                current_plan = frame["delegation"]["plan"]
                saved_plan = delegation["plan"]
                if saved_plan is None:
                    assert current_plan is None
                else:
                    assert {key: current_plan[key] for key in ("id", "version")} == {
                        key: saved_plan[key] for key in ("id", "version")
                    }

                # References on the model surface use evidence handles.
                def choices(plan):
                    return [
                        {
                            **{key: value for key, value in item.items() if key != "evidence_refs"},
                            "evidence_count": len(item["evidence_refs"]),
                        }
                        for item in plan["choice_reasons"]
                    ]

                if saved_plan is not None:
                    assert choices(current_plan) == choices(saved_plan)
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
def outstanding(frozen, monkeypatch):
    f = frozen
    actions = f.a.app.state.actions
    monkeypatch.setattr(actions.research.evidence, "measurements", lambda values: None)
    monkeypatch.setattr(
        actions.research.evidence,
        "cards",
        {v: {"sha256": "synthetic"} for v in ("grambank:Y", "dplace:X")},
    )
    definition = design_from_specification(specification())
    definition.pop("scope")
    from grammosaic.research.materials import material_for

    materials = [
        material_for(
            {
                "name": v,
                "measurement": {"id": v, "sha256": "synthetic"},
                "scope": {"kind": f.reader.header.measurements[v].object_kind},
            }
        )
        for v in f.payload["input"]["variables"]
    ]
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        record.payload = {
            **record.payload,
            "materials": materials,
            "bag": [item["id"] for item in materials],
        }
        f.payload = bind_frozen_preparation(
            session,
            record,
            session.get(PreparationRow, f.payload["id"]),
            materials,
            f.reader.header.measurements,
            f.reader.header.interpretations,
        )
        session.commit()
    plan = actions.research.save_plan(
        f.owner,
        f.research["id"],
        SaveWorkspacePlan(
            **op(
                title="Original",
                variables=materials,
                definition=definition,
            )
        ),
    )
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        row = session.get(PreparationRow, f.payload["id"])
        value = d.begin(
            session,
            record,
            plan,
            row,
            "preparation",
            message=SimpleNamespace(text="Prepare and describe original coverage", event_id=123),
            deliverable="preparation_overview",
        )
        session.commit()
    submitted = []

    def submit(owner, research_id, task):
        # Submission must observe the committed delivery, from a separate session.
        with actions.database.session() as session:
            current = d.find(session.get(ResearchRecord, research_id), value["id"])
            assert current["task_id"] == task["id"]
            assert current["status"] == "delivering"
        submitted.append(task)

    monkeypatch.setattr(actions.runtime, "submit", submit)
    return f, actions, plan, value, submitted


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
        d.StartResearchDelegation(**op(request="Explore available materials.")),
    )
    value = state["delegations"][0]
    with actions.database.session() as session:
        session.get(TaskRow, value["task_id"]).status = "running"
        session.commit()
    return SimpleNamespace(owner=owner, research=research), actions.research, value
