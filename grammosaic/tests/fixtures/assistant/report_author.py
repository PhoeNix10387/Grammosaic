"""Start a durable writing task and construct a minimal cited report."""

from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tasks.store import StartTask, TaskCommand
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.research.report_content import ReportDraft
from tests.fixtures.workspace import create, op


def writing_task(client, config, research, question="Write a brief report.", **options):
    actions = client.app.state.actions
    tools = ResearchTools(actions.research, config)
    owner = client.get("/api/auth/me").json()["id"]
    ctx = tools.begin(owner, research["id"])
    store = actions.tasks
    task = store.command(
        owner,
        ctx.research_id,
        "start",
        StartTask(**op(expected_version=research["version"], question=question, **options)),
    )
    assert store.write(task["id"], task["generation"], "started", {}, status="running")
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    return tools, ctx, store


def resume_writing(ctx, store):
    task = store.get(ctx.owner, ctx.research_id, ctx.task_id)
    resumed = store.command(
        ctx.owner, ctx.research_id, "continue", TaskCommand(**op(expected_version=task["version"])),
        ctx.task_id,
    )
    ctx.task_generation = resumed["generation"]
    assert store.write(ctx.task_id, ctx.task_generation, "started", {}, status="running")


def draft(reference):
    return {
        "title": "Evidence brief",
        "blocks": [
            {
                "kind": "paragraph",
                "claims": [
                    {
                        "text": "The saved source describes the scope of this study.",
                        "basis": "inference",
                        "qualification": "The relationship remains open.",
                        "evidence_refs": [reference],
                    }
                ],
            }
        ],
    }


def frozen_narrative(text):
    """Provide a stored draft with host-assigned IDs for read-only tool tests."""
    claim = {"text": text, "basis": "inference"}
    document = ReportDraft(title="Findings", blocks=[{"kind": "paragraph", "claims": [claim]}])
    return document.model_dump(mode="json")


def draft_report(client, config, *, dedicated=True):
    tools, ctx, store = writing_task(
        client, config, create(client), requested_output="report" if dedicated else None
    )
    source = tools.call(ctx, "workspace.read", {})
    result = tools.call(ctx, "workspace.report.generate", {"report": draft(source.result_ref)})
    assert result.status == "ok", result.error
    return tools, ctx, store, result.data["value"]["report_id"]


def publish_report(client, tools, ctx, store, identity):
    durable = DurableTools(
        client.app.state.assistant, store.get(ctx.owner, ctx.research_id, ctx.task_id),
        ctx.task_generation, lambda *_: None,
    )
    try:
        body = durable.call(
            ctx, "workspace.report.read", {"report_id": identity, "reading": "body"}
        )
        assert body.status == "ok"
    finally:
        durable.close()
    result = tools.call(
        ctx, "workspace.report.generate", {"report_id": identity, "complete": True}
    )
    assert result.status == "ok", result.error
    assert result.data["value"]["publication"] == "published"
