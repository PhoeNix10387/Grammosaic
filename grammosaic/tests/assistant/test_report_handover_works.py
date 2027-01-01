"""An interruption can confirm a single handover, never a partial writing request."""

import pytest

from grammosaic.app.reports import list_reports, read_report
from grammosaic.assistant.tasks.store import TaskCommand
from grammosaic.research.report_delivery import saved_draft_id
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.assistant.report_author import draft, draft_report, publish_report, writing_task
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def _save(tools, ctx, **arguments):
    result = tools.call(ctx, "workspace.report.generate", arguments)
    assert result.status == "ok", result.error
    return result.data["value"]["report_id"]


def _restart(ctx, store):
    assert store.write(ctx.task_id, ctx.task_generation, "model_started", {"call_id": "lost"})
    store.recover()
    store.recover()
    return store.get(ctx.owner, ctx.research_id, ctx.task_id)


def test_followup_can_cite_the_parent_report_but_does_not_deliver_it_again(clients, monkeypatch):
    from grammosaic.assistant.tasks.execution import DurableTools
    from grammosaic.assistant.tasks.store import StartTask
    from tests.fixtures.assistant.native import response

    client, _, config = clients
    tools, ctx, store, identity = draft_report(client, config)
    runtime = client.app.state.assistant
    parent = store.get(ctx.owner, ctx.research_id, ctx.task_id)
    publisher = DurableTools(runtime, parent, ctx.task_generation, lambda *_: None)
    try:
        read = publisher.call(
            ctx, "workspace.report.read", {"report_id": identity, "reading": "body"}
        )
        assert read.status == "ok"
        published = publisher.call(
            ctx, "workspace.report.generate", {"report_id": identity, "complete": True}
        )
        assert published.status == "ok", published.error
    finally:
        publisher.close()
    assert store.write(
        ctx.task_id, ctx.task_generation, "result", {"text": "已交付。"}, status="succeeded"
    )

    class Comment:
        client = None

        async def respond(self, **kwargs):
            return response({"step": {
                "kind": "finish", "disposition": "answer",
                "text": "可以核实原来的表。我没有修改报告。", "report": None,
            }}), {}

        async def close(self):
            pass

    runtime.client_factory = Comment
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    study = tools.service.get(ctx.owner, ctx.research_id)
    child = store.command(ctx.owner, ctx.research_id, "start", StartTask(**op(
        expected_version=study["version"], parent_id=ctx.task_id, question="只讨论，不改报告。"
    )))
    runtime._work(ctx.owner, ctx.research_id, child)
    events = store.events(ctx.owner, ctx.research_id, child["id"])
    assert any(
        e["kind"] == "evidence_inherited" and published.result_ref in e["data"]["result_refs"]
        for e in events
    )
    saved = store.get(ctx.owner, ctx.research_id, child["id"])
    assert saved["status"] == "succeeded", saved["error"]
    assert not any(i["id"].startswith("report:") for i in saved["result"]["delivery"]["items"])


@pytest.mark.parametrize("remaining", ["other_work", "earlier_attempt", "newer_edition"])
def test_unfinished_work_prevents_confirmation_even_across_attempts(clients, remaining):
    client, _, config = clients
    tools, ctx, store = writing_task(
        client, config, create(client),
        question="请把论文修订好，再把讲义写好。", requested_output="report",
    )
    doc = draft(tools.call(ctx, "workspace.read", {}).result_ref)
    paper = _save(tools, ctx, report=doc)
    if remaining == "earlier_attempt":
        pending = _save(tools, ctx, report=doc)
        store.recover()
        task = store.get(ctx.owner, ctx.research_id, ctx.task_id)
        resumed = store.command(
            ctx.owner, ctx.research_id, "continue",
            TaskCommand(**op(expected_version=task["version"])), ctx.task_id,
        )
        ctx.task_generation = resumed["generation"]
        assert store.write(ctx.task_id, ctx.task_generation, "started", {}, status="running")
    publish_report(client, tools, ctx, store, paper)
    if remaining != "earlier_attempt":
        # Identical titles and text do not establish that the works are the same.
        if remaining == "newer_edition":
            saved = read_report(tools.service, ctx.owner, ctx.research_id, paper)
            pending = _save(tools, ctx, report=saved.materials.narrative, revision_of=paper)
        else:
            pending = _save(tools, ctx, report=doc)
    task = _restart(ctx, store)
    assert task["status"] == "interrupted" and task["result"] is None
    saved = list_reports(tools.service, ctx.owner, ctx.research_id)
    assert {r.id: r.publication for r in saved} == {paper: "published", pending: "draft"}


@pytest.mark.parametrize("another_edition", [False, True])
def test_earlier_drafts_do_not_prevent_confirming_the_delivered_edition(clients, another_edition):
    client, _, config = clients
    tools, ctx, store, initial = draft_report(client, config)
    revised = _save(tools, ctx, report_id=initial, text_edits=[
        dict(claim_path="title", before="Evidence brief", after="The comparison"),
    ])
    with store.database.session() as session:
        assert saved_draft_id(session, session.get(TaskRow, ctx.task_id)) == revised
    publish_report(client, tools, ctx, store, revised)
    with store.database.session() as session:
        assert saved_draft_id(session, session.get(TaskRow, ctx.task_id)) is None
    delivered = revised
    if another_edition:
        delivered = _save(tools, ctx, report_id=revised, text_edits=[
            dict(claim_path="title", before="The comparison", after="A qualified comparison"),
        ])
        publish_report(client, tools, ctx, store, delivered)
    task = _restart(ctx, store)
    assert task["status"] == "succeeded"
    assert [item["id"] for item in task["result"]["delivery"]["items"]] == ["report:" + delivered]
    saved = list_reports(tools.service, ctx.owner, ctx.research_id)
    assert [r.id for r in saved if r.publication == "draft"] == [initial]
    assert len(saved) == 2 + int(another_edition)


@pytest.mark.parametrize("explicit_handover", [False, True])
def test_accepting_a_suggestion_cannot_discharge_a_different_request(clients, explicit_handover):
    client, _, config = clients
    tools, ctx, store, paper = draft_report(client, config)
    publish_report(client, tools, ctx, store, paper)
    url = f"/api/researches/{ctx.research_id}/reports"
    client.put(url + "/primary", json={
        "report_id": paper, "expected": None, "maintain": True,
    }).raise_for_status()
    assert store.write(
        ctx.task_id, ctx.task_generation, "result", {"text": "已交付。"}, status="succeeded"
    )
    tools, ctx, store = writing_task(
        client, config, tools.service.get(ctx.owner, ctx.research_id),
        question="请另写一份讲义，论文只提修改建议。", requested_output="report",
    )
    proposed = _save(
        tools, ctx, report_id=paper, suggestion="The comparison is now narrower.",
        text_edits=[dict(claim_path="title", before="Evidence brief", after="Scope of evidence")],
    )
    client.post(f"{url}/{paper}/decision", json={
        "report_id": proposed, "decision": "accept",
    }).raise_for_status()
    if explicit_handover:
        material = draft(tools.call(ctx, "workspace.read", {}).result_ref)
        handout = _save(tools, ctx, report=material)
        publish_report(client, tools, ctx, store, handout)
    task = _restart(ctx, store)
    if explicit_handover:
        assert task["status"] == "succeeded"
        assert [item["id"] for item in task["result"]["delivery"]["items"]] == ["report:" + handout]
    else:
        assert task["status"] == "interrupted" and task["result"] is None
