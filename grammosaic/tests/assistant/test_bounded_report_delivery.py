"""An ordinary writing task can deliver a cited report within its own scope."""

import pytest

from grammosaic.app import reports
from grammosaic.app.relationships.contracts import JobOut
from grammosaic.app.report_contracts import ReportRequirement
from grammosaic.app.storage import RelationshipJobRow, RelationshipResultRow, ReportRow
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import save_plan, specification
from tests.fixtures.workspace import clients as clients  # noqa: F401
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


def test_method_citation_is_frozen_at_its_claim_and_survives_revision(clients):
    from research_methods.method_references import method_references

    from grammosaic.assistant.tasks.execution import DurableTools

    client, _, config = clients
    tools, ctx, store = writing_task(client, config, create(client))
    artifact = tools.call(ctx, "workspace.read", {}).result_ref
    report = draft(artifact)
    source, = method_references("sampling-diversity")
    url = source["url"]
    report["process"] = [{
        "text": "We varied the sample by language family.", "basis": "source",
        "method_references": [url], "qualification": "", "evidence_refs": [],
    }]
    report["answer"]["method_references"] = [url]
    result = tools.call(ctx, "workspace.report.generate", {"report": report})
    assert result.status == "ok", result.error
    assert not result.data["value"].get("source_citation_issues")
    report_id = result.data["value"]["report_id"]
    saved = reports.read_report(tools.service, ctx.owner, ctx.research_id, report_id)
    entries = [e for e in saved.materials.evidence if e.tool == "method.reference"]
    assert len(entries) == 1 and entries[0].value["source"]["supports"] == source["supports"]
    assert saved.html.count(f'href="{url}"') == 1
    assert saved.html.count("方法文献 1</a>") == 2
    assert saved.materials.narrative["answer"]["evidence_refs"] == [artifact]

    revision = tools.call(ctx, "workspace.report.generate", {
        "report_id": report_id, "citation_edits": [{
            "claim_path": "process[0]", "method_references": ["https://example.org/unread"],
        }],
    })
    assert revision.status == "ok", revision.error
    issues = revision.data["value"]["source_citation_issues"]
    assert {i["claim_path"] for i in issues} == {"process[0]"}
    assert any(i["reference"] == "https://example.org/unread" for i in issues)
    bad_id = revision.data["value"]["report_id"]
    assert "example.org" not in reports.read_report(tools.service, ctx.owner, ctx.research_id, bad_id).html
    corrected = tools.call(ctx, "workspace.report.generate", {
        "report_id": bad_id, "citation_edits": [{"claim_path": "process[0]", "method_references": [url]}],
    })
    assert corrected.status == "ok" and "source_citation_issues" not in corrected.data["value"]
    final = corrected.data["value"]["report_id"]
    reader = DurableTools(client.app.state.assistant, store.get(ctx.owner, ctx.research_id, ctx.task_id),
                          ctx.task_generation, lambda *_: None)
    try:
        assert reader.call(ctx, "workspace.report.read", {"report_id": final, "reading": "body"}).status == "ok"
    finally:
        reader.close()
    delivery = tools.call(ctx, "workspace.report.generate", {"report_id": final, "complete": True})
    assert delivery.status == "ok", delivery.error
    published = reports.read_report(tools.service, ctx.owner, ctx.research_id, final)
    assert published.html.count(f'href="{url}"') == 1


def test_reports_require_the_exact_source_and_preserve_the_reviewed_edition(clients):
    from grammosaic.assistant.tasks.execution import DurableTools

    client, _, config = clients
    tools, ctx, store = writing_task(client, config, create(client))
    calculation = tools.call(ctx, "workspace.read", {}).result_ref
    ctx.results["search"] = {
        "tool": "literature.keyword",
        "status": "ok",
        "data": {"items": [{
            "source": {"work_id": "dunn", "title": "Original study", "doi": "10.1038/nature09923"},
            "context": {"hit": {"text": "Original passage.", "page": 1}},
        }]},
    }
    ctx.results["chapter"] = {
        "tool": "variables.source",
        "status": "ok",
        "data": {"items": [{"source_details": {
            "section": {"document_id": "wals:document:chapter_texts:86:text", "text": "Definition"},
        }}]},
    }
    report = {
        "title": "Report sources",
        "answer": {
            "text": "Dunn et al. discuss word order.",
            "basis": "source", "qualification": "", "evidence_refs": [calculation],
        },
        "introduction": [{
            "text": "WALS defines the genitive construction.",
            "basis": "source", "qualification": "", "evidence_refs": [],
            "source_refs": ["search"],
        }, {
            "text": "This calculated result motivates comparing Dunn et al. in future.",
            "basis": "inference", "qualification": "", "evidence_refs": [calculation],
        }],
    }
    bad = tools.call(ctx, "workspace.report.generate", {"report": report})
    assert bad.status == "ok", bad.error
    assert [(issue["claim_path"], issue["reference"]) for issue in
            bad.data["value"]["source_citation_issues"]] == [
        ("answer", None), ("introduction[0]", "search"),
    ]
    blocked_id = bad.data["value"]["report_id"]
    blocked = reports.read_report(tools.service, ctx.owner, ctx.research_id, blocked_id)
    assert blocked.materials.narrative["answer"]["citation_status"] == "unresolved"
    assert blocked.materials.narrative["introduction"][1]["citation_status"] == "resolved"
    assert blocked.html.count("来源引用待核对。") == 2
    assert "https://doi.org/" not in blocked.html
    attempt = tools.call(ctx, "workspace.report.generate", {"report_id": blocked_id, "complete": True})
    assert attempt.error.code == "invalid_input"
    assert "answer, introduction[0]" in attempt.error.message
    assert "source_refs" in attempt.error.message

    exact = "search#/data/items/0/context"
    reread = tools.call(ctx, "evidence.result", {"result_ref": exact})
    assert reread.status == "ok", reread.error
    correction = tools.call(ctx, "workspace.report.generate", {
        "report_id": blocked_id, "citation_edits": [
            {"claim_path": "answer", "source_refs": [reread.result_ref]},
            {"claim_path": "introduction[0]", "source_refs": ["chapter#/data/items/0/source_details/section"]},
        ],
    })
    assert correction.status == "ok", correction.error
    assert "source_citation_issues" not in correction.data["value"]
    corrected = reports.read_report(tools.service, ctx.owner, ctx.research_id, correction.data["value"]["report_id"])
    assert corrected.materials.narrative["answer"]["text"] == report["answer"]["text"]
    assert corrected.materials.narrative["introduction"][1] == blocked.materials.narrative["introduction"][1]
    assert corrected.publication == "draft"
    report["answer"]["source_refs"] = [reread.result_ref]
    report["answer"]["evidence_refs"].append("search")
    report["introduction"][0]["source_refs"] = ["chapter#/data/items/0/source_details/section"]
    good = tools.call(ctx, "workspace.report.generate", {"report": report})
    assert good.status == "ok", good.error
    assert "source_citation_issues" not in good.data["value"]
    report_id = good.data["value"]["report_id"]
    saved = reports.read_report(tools.service, ctx.owner, ctx.research_id, report_id)
    assert 'href="https://doi.org/10.1038/nature09923"' in saved.html
    assert 'href="https://wals.info/chapter/86"' in saved.html
    assert saved.html.count('data-report-target="report-source-1"') == 1
    assert saved.html.count('data-report-target="report-source-2"') == 1
    assert "来源引用待核对。" not in saved.html
    assert "Original passage." not in saved.model_dump_json()
    reading = next(item for item in saved.materials.evidence if item.reference == reread.result_ref)
    assert reading.source_reference == exact
    durable = DurableTools(client.app.state.assistant, store.get(ctx.owner, ctx.research_id, ctx.task_id),
                           ctx.task_generation, lambda *_: None)
    try:
        read = durable.call(ctx, "workspace.report.read", {"report_id": report_id, "reading": "body"})
        assert read.status == "ok", read.error
    finally:
        durable.close()
    publication = tools.call(ctx, "workspace.report.generate", {"report_id": report_id, "complete": True})
    assert publication.status == "ok", publication.error
    with tools.service.database.session() as session:
        row = session.get(ReportRow, report_id)
        assert row.payload["publication"] == "published"
        assert row.payload["html"] == saved.html
        assert row.payload["materials"]["narrative"]["answer"]["source_refs"] == [
            reread.result_ref
        ]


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
        ReportRequirement.model_validate({**saved.model_dump(), "unknown_metadata": True})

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
    revised = tools.call(ctx, "workspace.report.generate", {
        "report_id": saved.id,
        "text_edits": [{"before": report["title"], "after": revised_body["title"]}],
    })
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
    missing_input = tools.call(ctx, "workspace.report.generate", {"report": report})
    assert missing_input.error.code == "conflict"
    with tools.service.database.session() as session:
        frozen_input = JobOut(
            id="input-job", research_id=ctx.research_id, plan_id=plan["id"],
            revision=plan["revision"], kind="input", status="ready", generation=1,
            created_at="synthetic", updated_at="synthetic", input_id="input",
        )
        session.add(RelationshipJobRow(
            id=frozen_input.id, research_id=ctx.research_id, plan_id=plan["id"],
            kind=frozen_input.kind, status=frozen_input.status, generation=frozen_input.generation,
            payload=frozen_input.model_dump(mode="json"), binding={"plan": plan},
        ))
        session.commit()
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


def test_inline_final_is_saved_privately_and_offers_exact_review_read(clients):
    from grammosaic.assistant.workflows.delivery import TaskRequirements
    from grammosaic.assistant.workflows.runner import Decision, ResearchAgent

    client, _, config = clients
    tools, ctx, _ = writing_task(client, config, create(client))
    source = tools.call(ctx, "workspace.read", {})
    generate = "workspace.report.generate"
    read = "workspace.report.read"
    agent = ResearchAgent(tools, ctx, TaskRequirements(
        allowed_tools=[generate], discoverable_tools=[generate, read],
    ))

    def invoke(arguments):
        return agent.apply(Decision.model_validate(
            {"step": {"kind": "tool", "name": generate, "arguments": arguments}}
        ))

    written = invoke({"report": draft(source.result_ref), "complete": True})
    assert written["status"] == "ok", written
    assert "input" not in written
    report = written["data"]["value"]
    assert report["publication"] == "draft"
    publish = written["publish_after_check"]["arguments"]
    assert publish["report_id"] == report["report_id"]
    assert written["body_read"] == {
        "tool": read,
        "arguments": {"report_id": report["report_id"], "reading": "body"},
    }
    assert read in agent.requirements.allowed_tools
    early = invoke(publish)
    assert early["error"]["code"] == "review_pending"
    assert early["body_read"] == written["body_read"]


def test_report_action_requires_its_own_published_document_and_chat_does_not(clients):
    from grammosaic.assistant.workflows.delivery import Report, TaskRequirements
    from grammosaic.assistant.workflows.runner import ResearchAgent

    client, _, config = clients
    tools, ctx, store = writing_task(client, config, create(client), requested_output="report")
    assert store.get(ctx.owner, ctx.research_id, ctx.task_id)["requested_output"] == "report"
    assert store.summaries(ctx.owner, ctx.research_id, workbench=True)[0].requested_output == "report"
    chat = ResearchAgent(tools, ctx, TaskRequirements())
    reply = Report(text="The two cases have different readings.")
    assert chat.finish_turn(reply, "answer")["delivery"] == {"status": "complete", "items": []}
    report = ResearchAgent(tools, ctx, TaskRequirements(requested_output="report"))
    for ref, state in (("prior-turn", "published"), ("this-draft", "draft")):
        ctx.results[ref] = {"tool": "workspace.report.generate", "status": "ok",
                            "data": {"value": {"publication": state, "report_id": ref}}}
    ctx.loaded_evidence_refs.add("prior-turn")
    with pytest.raises(ValueError, match="published workbench document"):
        report.finish_turn(reply, "deliver")
    assert report.finish_turn(Report(text="Source unavailable."), "blocked")["delivery"]["status"] == "blocked"
    ctx.results["current"] = {"tool": "workspace.report.generate", "status": "ok",
        "data": {"value": {"publication": "published", "report_id": "current-report"}}}
    delivered = report.finish_turn(reply, "deliver")["delivery"]
    assert [(i["id"], i["evidence_refs"]) for i in delivered["items"]] == [("report:current-report", ["current"])]


def test_caption_only_patch_requires_previous_verifiable_body_read(clients, monkeypatch):
    from grammosaic import assistant
    from grammosaic.assistant.tasks.execution import DurableTools

    monkeypatch.setattr(assistant, "MULTI_AGENT_ENABLED", False)
    client, _, config = clients
    tools, ctx, store = writing_task(client, config, create(client))
    source = tools.call(ctx, "workspace.read", {})
    run = tools.call(ctx, "code.execute", {
        "title": "Saved figure",
        "language": "python",
        "code": "from pathlib import Path\n"
                "Path('outputs/figure.svg').write_text("
                "'<svg xmlns=\"http://www.w3.org/2000/svg\"><text>Original plot</text></svg>')",
    })
    assert run.status == "ok", run.error
    report = draft(source.result_ref)
    report["findings"] = [{
        "title": "A finding with a figure",
        "claim": report["answer"],
        "artifacts": [{
            "run_id": run.data["value"]["id"], "name": "figure.svg", "caption": "Original caption",
        }],
    }]
    generate = "workspace.report.generate"
    base = tools.call(ctx, generate, {"report": report})
    assert base.status == "ok", base.error
    base_id = base.data["value"]["report_id"]
    patch = {"report_id": base_id, "text_edits": [
        {"before": "Original caption", "after": "Revised caption"},
    ]}
    unread = tools.call(ctx, generate, patch)
    assert unread.status == "ok", unread.error
    unread_id = unread.data["value"]["report_id"]
    assert "checked_caption_changes" not in unread.data["value"]
    still_pending = tools.call(ctx, generate, {"report_id": unread_id, "complete": True})
    assert still_pending.error.code == "review_pending"

    durable = DurableTools(
        client.app.state.assistant,
        store.get(ctx.owner, ctx.research_id, ctx.task_id),
        ctx.task_generation,
        lambda *_: None,
    )
    try:
        restored = durable.call(
            ctx, "workspace.report.read", {"report_id": base_id, "reading": "body"}
        )
        assert restored.status == "ok", restored.error
    finally:
        durable.close()
    # Save a different actual change so this is a new revision request.
    patch["text_edits"][0]["after"] = "Shorter caption"
    amended = tools.call(ctx, generate, patch)
    assert amended.status == "ok", amended.error
    assert amended.data["value"]["checked_caption_changes"] == {
        "base_report_id": base_id,
        "rendered_before": "Original caption",
        "rendered_after": "Shorter caption",
    }
    published = tools.call(ctx, generate, {
        "report_id": amended.data["value"]["report_id"], "complete": True,
    })
    assert published.status == "ok", published.error
    assert published.data["value"]["publication"] == "published"
