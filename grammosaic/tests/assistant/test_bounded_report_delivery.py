"""An ordinary writing task can deliver a cited report within its own scope."""

import pytest

from grammosaic.app import reports
from grammosaic.app.relationships.contracts import JobOut
from grammosaic.app.storage import RelationshipJobRow, RelationshipResultRow, ReportRow
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import save_plan, specification
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def writing_task(client, config, research, question="Write a brief report."):
    actions = client.app.state.actions
    tools = ResearchTools(actions.research, config)
    owner = client.get("/api/auth/me").json()["id"]
    ctx = tools.begin(owner, research["id"])
    store = actions.tasks
    task = store.command(
        owner,
        ctx.research_id,
        "start",
        StartTask(**op(expected_version=research["version"], question=question)),
    )
    assert store.write(task["id"], task["generation"], "started", {}, status="running")
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    return tools, ctx, store


def draft(reference):
    return {
        "title": "Evidence brief",
        "answer": {
            "text": "The saved source describes the scope of this study.",
            "basis": "inference",
            "qualification": "The relationship remains open.",
            "evidence_refs": [reference],
        },
    }


def test_report_preserves_real_expert_guidance_and_exact_record_reference(clients):
    from pydantic import ValidationError

    from grammosaic.app.research.user_messages import read_user_message
    from grammosaic.app.storage import TaskRow
    from grammosaic.research.records import read

    client, _, config = clients
    research = create(client)
    original_text = "Keep the original population; save a materials-stage report without fitting."
    tools, ctx, store = writing_task(client, config, research, question=original_text)
    with tools.service.database.session() as session:
        message = read_user_message(session, session.get(TaskRow, ctx.task_id))
    response = tools.call(
        ctx,
        "workspace.requirement.save",
        op(
            text="Retain the population and report only the prepared materials.",
            author="user",
            source_message_event_id=message.event_id,
        ),
    )
    assert response.status == "ok", response.error
    guidance = tools.service.get(ctx.owner, ctx.research_id)["requirements"][0]
    assert guidance["origin"]["actor"] == "user"
    assert guidance["recorder"]["actor"] == "assistant"
    source = tools.call(ctx, "workspace.read", {})
    generated = tools.call(ctx, "workspace.report.generate", {"report": draft(source.result_ref)})
    assert generated.status == "ok", generated.error
    report_id = generated.data["value"]["report_id"]
    report = reports.read_report(tools.service, ctx.owner, ctx.research_id, report_id)
    saved = report.materials.research.requirements[0]
    reference = f"requirement:{guidance['id']}:1"
    assert saved.record_id == reference
    assert saved.model_dump(exclude={"record_id"}) == guidance
    assert saved.source_message == original_text
    assert saved.source_message_event_id == message.event_id
    assert read(tools.service, ctx.owner, ctx.research_id, reference).origin.actor == "user"
    with pytest.raises(ValidationError, match="Extra inputs"):
        reports.ReportRequirement.model_validate({**saved.model_dump(), "unknown_metadata": True})

    revised = tools.call(
        ctx,
        "workspace.requirement.save",
        op(
            requirement_id=guidance["id"],
            expected_version=guidance["version"],
            text="Later interpretation of the reporting boundary.",
            author="user",
            source_message_event_id=message.event_id,
        ),
    )
    assert revised.status == "ok", revised.error
    reread = reports.read_report(tools.service, ctx.owner, ctx.research_id, report_id)
    assert reread.materials.research.requirements[0] == saved
    assert read(tools.service, ctx.owner, ctx.research_id, reference).text == guidance["text"]


@pytest.mark.parametrize("other_mandate", [False, True])
def test_standalone_report_is_saved_without_completing_research(
    clients, monkeypatch, other_mandate
):
    a, _, config = clients
    research = create(a)
    if other_mandate:
        monkeypatch.setattr(a.app.state.assistant, "submit", lambda *args: None)
        started = a.post(
            f"/api/researches/{research['id']}/delegations",
            json=op(request="Carry out and deliver this study autonomously.", targets=[]),
        )
        assert started.status_code == 200, started.text
        research = started.json()
    tools, ctx, store = writing_task(a, config, research)
    assert not any(name.startswith(("research.worker.", "research.review.")) for name in tools.tools)
    from grammosaic.assistant.tasks.workers import start
    from grammosaic.errors import ConflictError

    with pytest.raises(ConflictError, match="disabled"):
        start(a.app.state.assistant, ctx, None)
    before = tools.service.get(ctx.owner, ctx.research_id)["delegations"]
    source = tools.call(ctx, "workspace.read", {})
    report = draft(source.result_ref)

    final = tools.call(ctx, "workspace.report.generate", {"report": report, "complete": True})
    assert final.error.code == "invalid_input"
    assert reports.list_reports(tools.service, ctx.owner, ctx.research_id) == []

    receipt = tools.call(ctx, "workspace.report.generate", {"report": report})
    assert receipt.status == "ok", receipt.error
    value = receipt.data["value"]
    assert value["complete"] is False
    assert value["publication"] == "draft"
    assert value["request_id"] is not None
    saved = reports.read_report(tools.service, ctx.owner, ctx.research_id, value["report_id"])
    root = f"/api/researches/{ctx.research_id}"
    assert a.get(root + "/reports").json() == []
    assert a.get(root + "/reports/" + saved.id).status_code == 404
    assert saved.id not in a.get(root + "/activities").text
    assert a.get(root + "/activities/sources/report/" + saved.id).status_code == 404
    assert saved.id not in a.get(root + "/path").text
    assert saved.materials.delegations == []
    assert saved.materials.evidence[0].reference == source.result_ref
    assert report["answer"]["text"] in saved.html
    assert report["answer"]["qualification"] in saved.html
    assert "这是部分进度报告" not in saved.html
    assert tools.service.get(ctx.owner, ctx.research_id)["delegations"] == before
    assert store.get(ctx.owner, ctx.research_id, ctx.task_id).get("delegation_id") is None
    with tools.service.database.session() as session:
        assert "final_for_delegation_id" not in session.get(ReportRow, saved.id).payload

    revised_body = {**report, "title": "Revised evidence brief"}
    revised = tools.call(ctx, "workspace.report.generate", {"report": revised_body})
    assert revised.status == "ok", revised.error
    revision = revised.data["value"]
    assert revision["report_id"] != saved.id
    assert revision["request_id"] == saved.request_id
    pending = tools.call(
        ctx, "workspace.report.generate", {"report_id": revision["id"], "complete": True}
    )
    assert pending.error.code == "review_pending"
    old = tools.call(
        ctx, "workspace.report.generate", {"report_id": saved.id, "complete": True}
    )
    assert "latest saved revision" in old.error.message
    assert a.get(root + "/reports").json() == []

    # Read the latest edition through the durable interface used by the main assistant.
    from grammosaic.assistant.tasks.execution import DurableTools

    durable = DurableTools(a.app.state.assistant, store.get(ctx.owner, ctx.research_id, ctx.task_id),
                           ctx.task_generation, lambda *_: None)
    try:
        checked = durable.call(ctx, "workspace.report.read", {"report_id": revision["id"], "reading": "body"})
        assert checked.status == "ok"
    finally:
        durable.close()
    published = tools.call(
        ctx, "workspace.report.generate", {"report_id": revision["id"], "complete": True}
    )
    assert published.status == "ok", published.error
    assert published.data["value"]["publication"] == "published"
    assert [item["id"] for item in a.get(root + "/reports").json()] == [revision["id"]]
    preview = a.get(root + "/reports/" + revision["id"]).json()
    assert revised_body["title"] in preview["html"]
    assert a.get(root + "/reports/" + saved.id).status_code == 404
    assert a.get(root + "/activities/sources/report/" + revision["id"]).status_code == 200


def test_stop_during_render_cannot_save_bounded_report(clients, monkeypatch):
    a, _, config = clients
    tools, ctx, store = writing_task(a, config, create(a))
    source = tools.call(ctx, "workspace.read", {})
    original_render = reports.render_report

    def stop_after_render(*args, **kwargs):
        report = original_render(*args, **kwargs)
        assert store.write(ctx.task_id, ctx.task_generation, "stopped", {}, status="stopped")
        return report

    monkeypatch.setattr(reports, "render_report", stop_after_render)
    receipt = tools.call(ctx, "workspace.report.generate", {"report": draft(source.result_ref)})
    assert receipt.error.code == "stale_version"
    assert reports.list_reports(tools.service, ctx.owner, ctx.research_id) == []


def test_bounded_report_preserves_exact_cited_result_without_unrelated_runs(frozen, monkeypatch):
    f = frozen
    tools, ctx, _ = writing_task(f.a, f.config, f.research)
    plan = save_plan(f, specification())
    with tools.service.database.session() as session:
        for identity in ("cited", "unrelated"):
            original = dict(input_job_id="input-job", input_id="input", content_result_id=identity)
            job = JobOut(
                id=identity + "-run",
                research_id=ctx.research_id,
                plan_id=plan["id"],
                revision=plan["revision"],
                kind="run",
                status="succeeded",
                generation=1,
                created_at="synthetic",
                updated_at="synthetic",
                result_handle=identity,
                **original,
            )
            session.add(
                RelationshipJobRow(
                    id=job.id,
                    research_id=job.research_id,
                    plan_id=job.plan_id,
                    kind=job.kind,
                    status=job.status,
                    generation=job.generation,
                    payload=job.model_dump(mode="json"),
                    binding={"plan": plan},
                )
            )
            session.flush()
            session.add(
                RelationshipResultRow(
                    id=identity, run_id=job.id, payload={**original, "generation": job.generation}
                )
            )
        session.commit()

    # Check the persisted original identities without requiring a numerical artifact.
    def render(materials, relationships, owner, *, plan_id, report_id):
        assert [job.result_handle for analysis in materials.analyses for job in analysis.jobs] == [
            "cited"
        ]
        return reports.ProgressReport(
            id=report_id,
            research_id=ctx.research_id,
            plan_id=plan_id,
            title="Evidence brief",
            html="synthetic",
            created_at="synthetic",
            materials=materials,
        )

    monkeypatch.setattr(reports, "render_report", render)
    binding = dict(
        analysis_contract=plan["specification"]["version"],
        analysis_plan=plan["id"],
        analysis_revision=plan["revision"],
        analysis_input_job="input-job",
        analysis_input_id="input",
        analysis_result="cited",
        analysis_content_result_id="cited",
    )
    ctx.results["saved-result"] = {
        "status": "ok",
        "tool": "analysis.result",
        "data": {"binding": binding},
    }
    report = draft("saved-result#/data/binding")
    receipt = tools.call(ctx, "workspace.report.generate", {"report": report})
    assert receipt.status == "ok", receipt.error
    assert receipt.data["value"]["fulfilled_result_ids"] == ["cited"]
    saved = reports.read_report(
        tools.service, ctx.owner, ctx.research_id, receipt.data["value"]["report_id"]
    )
    assert saved.materials.evidence[0].binding == binding
    binding["analysis_content_result_id"] = "unrelated"
    rejected = tools.call(ctx, "workspace.report.generate", {"report": report})
    assert rejected.error.code == "conflict"
