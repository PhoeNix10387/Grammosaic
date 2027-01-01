"""The writing index may find objections, but it is neither a citation nor a body read."""

from types import SimpleNamespace
from uuid import uuid4

from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tools.native_bindings import direct_readers
from grammosaic.research import inquiry
from grammosaic.research.code import CodeRun
from grammosaic.research.report_audit import _discussions
from grammosaic.storage.workspace import CodeRunRow, EventRow, TaskRow
from tests.fixtures.assistant.report_author import draft, publish_report, writing_task
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools
from tests.fixtures.inquiry import seed
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op

READ = "workspace.report.read"
WRITE = "workspace.report.generate"


def test_discussion_answer_link_observes_the_same_cutoff_as_the_question(clients):
    client, _, config = clients
    tools, ctx, _ = writing_task(client, config, create(client))
    with tools.service.database.session() as session:
        study = tools.service.owned(session, ctx.owner, ctx.research_id)
        task = session.get(TaskRow, ctx.task_id)
        answer = EventRow(
            task_id=task.id, generation=task.generation, payload={"kind": "result", "data": {}},
        )
        session.add(answer)
        session.flush()

        def seen(at):
            later = SimpleNamespace(payload={"session_context": {"through_event": at}})
            return list(_discussions(session, study, later, None))

        assert not seen(0)
        question = task.payload["user_message_event_id"]
        assert "reply_read" not in seen(question)[0]
        assert seen(answer.id)[0]["reply_read"]["arguments"]["after"] == answer.id - 1
        task.payload = {**task.payload, "withdrawn_from_generation": task.generation}
        session.flush()
        assert not seen(answer.id)


def test_study_audit_pages_include_unattached_records_and_unestimated_cases(tools):
    context = begin(tools)

    def save(**content):
        return inquiry.save(tools.service, context.owner, context.research_id,
                            inquiry.SaveInquiry(**op(content=content)))

    q = save(kind="question", text="Is the pattern widespread?")
    seed(tools.service, context.research_id, "one place only", [])
    run = CodeRun(
        id="failed", operation_id=str(uuid4()), research_id=context.research_id, title="Holdout",
        language="python", code="print(2)", status="failed", created_at="2026-01-01T00:00:00Z",
        stderr="private log" * 300,
    )
    with tools.service.database.session() as session:
        session.add(CodeRunRow(
            id=run.id, research_id=run.research_id, operation_id=run.operation_id,
            payload=run.model_dump(mode="json"),
        ))
        session.commit()
    save(
        kind="comparison", question_id=q["id"], name="Different units",
        reason="Composition", target="Language proportion",
        selection={"focus": "languages", "unselected": "unidentified authors"},
        baseline={"label": "pooled"},
        alternatives=[{
            "label": "by family", "limitation": "No replicates",
            "sources": [{"kind": "code", "id": "failed"}],
        }],
    )
    other = begin(tools)
    seed(tools.service, other.research_id, "unrelated material", [])
    args = {"reading": "audit", "limit": 1}
    found = {}
    while True:
        receipt = call(tools, context, READ, **args)
        page = receipt.data["value"]
        assert "unrelated material" not in str(page) and "private log" not in str(page)
        assert page["before_drafting"] and page["total"] == 4
        (entry,) = page["items"]
        reader = entry["read"]
        assert reader["tool"] in direct_readers(
            [reader["tool"]], receipt.model_dump(mode="json")
        )
        original = call(tools, context, reader["tool"], **reader["arguments"]).data
        found[entry["kind"]] = entry, original
        if "next_read" not in page:
            break
        args = page["next_read"]["arguments"]
    assert set(found) == {"question", "finding", "comparison", "run"}
    assert found["finding"][1]["value"]["text"] == "one place only"
    comparison = found["comparison"][0]
    assert comparison["selection"]["unselected"] == "unidentified authors"
    assert comparison["run_status"] == {"failed": "failed"}
    assert comparison["cases"][1]["limitation"] == "No replicates"
    assert found["run"][1]["value"]["status"] == "failed"


def test_can_trace_a_frozen_claim_and_discover_an_unlinked_finding_before_signoff(clients):
    client, _, config = clients
    tools, ctx, store = writing_task(client, config, create(client), requested_output="report")
    source = call(tools, ctx, "workspace.read").result_ref
    saved = call(tools, ctx, WRITE, report=draft(source)).data["value"]["report_id"]
    seed(tools.service, ctx.research_id, "missing side note", [])
    durable = DurableTools(
        client.app.state.assistant, store.get(ctx.owner, ctx.research_id, ctx.task_id),
        ctx.task_generation, lambda *_: None,
    )
    try:
        def read(**kwargs):
            return call(durable, ctx, READ, report_id=saved, **kwargs).data["value"]

        page = read(reading="audit")
        assert "compute" in page["current_scope"]["unavailable"]
        assert page["current_request"]["request"] == "Write a brief report."
        assert page["edition_request_read"] == page["current_request"]["read"]
        assert page["totals"]["discussions"] == 0
        reader = page["edition_request_read"]
        history = call(durable, ctx, reader["tool"], **reader["arguments"])
        assert "Write a brief report." in str(history.data)
        (entry,) = [e for e in page["items"] if e["kind"] == "finding"]
        assert entry["id"] == "missing side note"
        assert not entry.get("uses_in_text")
        (path,) = page["outline"]["first_and_last"]
        traced = read(reading="trace", claim_path=path)
        assert traced["evidence"][0]["reference"] == source
        assert traced["part"]["text"] == draft(source)["blocks"][0]["claims"][0]["text"]
        assert "missing side note" not in str(traced)
        assert "body" not in page
    finally:
        durable.close()
    assert tools.call(ctx, WRITE, {"report_id": saved, "complete": True}).status == "error"
    publish_report(client, tools, ctx, store, saved)
    assert tools.call(ctx, READ, {"reading": "trace", "report_id": saved,
                                  "claim_path": "unrelated"}).status == "error"
    assert tools.call(ctx, READ, {"reading": "audit", "claim_path": path}).status == "error"
    assert tools.call(ctx, READ, {"reading": "body"}).status == "error"
    ctx.owner = "someone-else"
    assert tools.call(ctx, READ, {"reading": "audit", "report_id": saved}).status == "error"
