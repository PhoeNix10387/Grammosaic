"""Continue after an operation committed, with or without its tool receipt."""

import pytest
from sqlalchemy import select

from grammosaic.app.research.action_contracts import PublishQuestion
from grammosaic.assistant.tasks.store import TaskCommand
from grammosaic.research.choices import ProposeMeasurements, ResolveProposal, SaveRequirement
from grammosaic.research.objects import SaveResearchGoal
from grammosaic.storage.workspace import EventRow, TaskRow
from tests.fixtures.assistant.actions import action_lab, call, clients, start  # noqa: F401
from tests.fixtures.workspace import op

PROPOSE = "workspace.proposal.create"


@pytest.fixture
def lab(action_lab):  # noqa: F811
    return action_lab


def resume(lab, task, monkeypatch, name=PROPOSE):
    store = lab.runtime.store
    rid = lab.research["id"]
    for action in ("stop", "continue"):
        version = store.get(lab.owner, rid, task)["version"]
        next_turn = store.command(
            lab.owner,
            rid,
            action,
            TaskCommand(**op(expected_version=version)),
            task,
        )
    observed = []

    async def capture(tools, ctx, row, emit):
        observed.extend(x for x in ctx.results.values() if x["tool"] == name)

    monkeypatch.setattr(lab.runtime, "_assist", capture)
    lab.runtime._work(lab.owner, rid, next_turn)
    return observed


@pytest.mark.parametrize("saved", [True, False])
def test_continued_offer_keeps_one_receipt_then_respects_dismissal(lab, monkeypatch, saved):
    store = lab.runtime.store
    monkeypatch.setattr(lab.service.evidence, "measurements", lambda values: None)
    row = start(lab, "Suggest a measurement without adopting it.")
    rid, task = lab.research["id"], row["id"]
    assert store.write(task, 1, "progress", {}, status="running")
    args = op(measurements=[{"id": "grambank:GB059", "sha256": "synthetic"}], rationale="test")
    if saved:
        reply = call(lab, row, PROPOSE, **args)
        assert reply.status == "ok", reply.error
        offered = reply.data["value"]
    else:
        # A rejected attempt with the same ID must not borrow the valid receipt.
        assert store.write(
            task,
            1,
            "tool_started",
            {
                "tool": PROPOSE,
                "arguments": {**args, "rationale": "different request"},
            },
        )
        assert store.write(task, 1, "tool_started", {"tool": PROPOSE, "arguments": args})
        offered = lab.service.propose_measurements(
            lab.owner,
            rid,
            ProposeMeasurements(**args),
            task_context={"task_id": task, "generation": 1},
        )

    (first,) = resume(lab, task, monkeypatch)
    assert first["data"]["value"] == offered
    assert first["input"] == args
    (second,) = resume(lab, task, monkeypatch)
    assert second == first
    lab.service.resolve_proposal(
        lab.owner, rid, offered["id"], ResolveProposal(**op(outcome="dismiss"))
    )
    assert resume(lab, task, monkeypatch) == []
    assert lab.service.proposal(lab.owner, rid, offered["id"])["status"] == "dismissed"
    with store.database.session() as session:
        assert "committed_proposals" not in session.get(TaskRow, task).payload
        recovered = session.scalars(
            select(EventRow).where(
                EventRow.task_id == task,
                EventRow.payload["kind"].as_string() == "receipt_recovered",
            )
        ).all()
    assert len(recovered) == (0 if saved else 1)
    assert len(store.artifacts(lab.owner, rid, task)) == 1


@pytest.mark.parametrize("saved", [True, False])
def test_resume_preserves_the_question_and_its_original_reference(lab, monkeypatch, saved):
    row = start(lab)
    task, rid = row["id"], lab.research["id"]
    store = lab.runtime.store
    assert store.write(task, 1, "progress", {}, status="running")
    args = op(question="Which regions?", rationale="The target regions determine the denominator.")
    if saved:
        reply = call(lab, row, "research.ask", **args)
        assert reply.status == "ok", reply.error
        question = reply.data["value"]
    else:
        assert store.write(task, 1, "tool_started", {"tool": "research.ask", "arguments": args})
        command = PublishQuestion(**args, context={"task_id": task, "generation": 1})
        question = lab.actions.publish(lab.owner, rid, command)

    (result,) = resume(lab, task, monkeypatch, "research.ask")
    assert result["data"]["value"] == question
    if saved:
        assert result["result_ref"] == reply.result_ref
    assert resume(lab, task, monkeypatch, "research.ask") == [result]
    assert list(store.artifacts(lab.owner, rid, task)) == [result["result_ref"]]
    with store.database.session() as session:
        recovered = session.scalars(
            select(EventRow.id).where(
                EventRow.task_id == task,
                EventRow.payload["kind"].as_string() == "receipt_recovered",
            )
        ).all()
    assert len(recovered) == (0 if saved else 1)


def test_dispatch_reads_live_direction_without_loading_the_browser(lab, monkeypatch):
    row = start(lab)
    owner, rid = lab.owner, lab.research["id"]
    state = lab.service.get(owner, rid)
    lab.service.save_goal(
        owner,
        rid,
        SaveResearchGoal(
            **op(
                expected_version=state["version"],
                text="Compare languages within each family",
            )
        ),
    )
    lab.service.save_requirement(
        owner, rid, SaveRequirement(**op(text="Keep missing cases visible"))
    )
    updated = lab.service.get(owner, rid)
    observed = {}

    async def capture(tools, ctx, row, emit):
        observed.update(ctx.research)

    monkeypatch.setattr(lab.runtime, "_assist", capture)
    monkeypatch.setattr(lab.service, "get", lambda *_: pytest.fail("full browser read"))
    lab.runtime._work(owner, rid, row)
    for key in ("version", "question", "goal_origin", "requirements", "delegations"):
        assert observed[key] == updated[key]
    assert observed["updated_at"] == row["input"]["updated_at"]
    assert observed["requirements"] and observed["version"] > row["input"]["version"]
