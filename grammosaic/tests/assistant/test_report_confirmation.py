"""A lost CLI confirmation must not hide or republish a checked edition."""

import pytest

from grammosaic.app import reports
from tests.fixtures.assistant.report_author import (
    draft_report,
    publish_report,
    resume_writing,
    writing_task,
)
from tests.fixtures.workspace import clients as clients  # noqa: F401


@pytest.mark.parametrize("loss", ["restart", "transport", "resumed_draft"])
def test_confirm_committed_report_once_without_replaying_or_inventing_usage(clients, loss):
    client, _, config = clients
    tools, ctx, store, identity = draft_report(client, config)
    if loss == "resumed_draft":
        store.recover()
        assert store.get(ctx.owner, ctx.research_id, ctx.task_id)["status"] == "interrupted"
        resume_writing(ctx, store)
    tid, generation = ctx.task_id, ctx.task_generation
    assert store.write(tid, generation, "model_started", {"call_id": "one", "source": "surrogate"})
    publish_report(client, tools, ctx, store, identity)
    if loss == "transport":
        assert store.write(tid, generation, "model_failed", {"call_id": "one"})
        assert store.write(
            tid, generation, "error", {"message": "lost connection"}, status="failed"
        )
    assert store.recover() == []
    assert store.recover() == []
    assert not store.write(tid, generation, "result", {"text": "late"}, status="succeeded")
    task = store.summaries(ctx.owner, ctx.research_id)[0]
    assert task.status == "succeeded"
    assert task.result.delivery.status == "complete"
    assert [item.id for item in task.result.delivery.items] == ["report:" + identity]
    assert [p.target.id for p in task.products if p.target.kind == "report"] == [identity]
    assert any(t.kind == "report" and t.id == identity for t in task.reply_links.values())
    history = client.get(f"/api/researches/{ctx.research_id}/tasks/{tid}/events").json()
    kinds = [e["kind"] for e in history if e["generation"] == generation]
    assert kinds.count("result") == 1
    assert kinds.count("external_call_unknown") == int(loss != "transport")
    assert "model_completed" not in kinds
    assert len(reports.list_reports(tools.service, ctx.owner, ctx.research_id)) == 1


def test_report_in_wider_chat_does_not_close_unconfirmed_work_or_other_request(clients):
    client, _, config = clients
    tools, ctx, store, identity = draft_report(client, config, dedicated=False)
    publish_report(client, tools, ctx, store, identity)
    store.recover()
    task = store.summaries(ctx.owner, ctx.research_id)[0]
    assert task.status == "interrupted" and task.result is None
    assert [p.target.id for p in task.products if p.target.kind == "report"] == [identity]
    _, later, _ = writing_task(
        client, config, tools.service.get(ctx.owner, ctx.research_id), requested_output="report"
    )
    store.recover()
    assert store.get(ctx.owner, ctx.research_id, later.task_id)["status"] == "interrupted"


@pytest.mark.parametrize("state", ["active", "lost_foreground", "lost_background"])
def test_report_does_not_supersede_unfinished_computation(clients, state):
    from grammosaic.storage.workspace import CodeRunRow

    client, _, config = clients
    tools, ctx, store, identity = draft_report(client, config)
    publish_report(client, tools, ctx, store, identity)
    with tools.service.database.session() as session:
        session.add(CodeRunRow(
            id="pending", research_id=ctx.research_id, operation_id="still-running",
            payload={
                "background": state != "lost_foreground",
                "status": "running" if state == "active" else "stopped",
                "interrupted_at": None if state == "active" else "2026-12-23T06:01:02+00:00",
                "task_context": {"task_id": ctx.task_id, "generation": ctx.task_generation},
            },
        ))
        session.commit()
    store.recover()
    outcome = store.get(ctx.owner, ctx.research_id, ctx.task_id)
    assert outcome["status"] == "interrupted"
    if state != "active":
        assert "不会自动重算" in outcome["error"]
