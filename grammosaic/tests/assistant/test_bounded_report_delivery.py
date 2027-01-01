"""An ordinary writing task can deliver a cited report within its own scope."""

import pytest

from grammosaic.app import reports
from grammosaic.research.report_content import ReportDraft
from grammosaic.research.report_contracts import ReportRequirement
from grammosaic.storage.workspace import ReportRow
from tests.fixtures.assistant.report_author import draft, writing_task
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_report_and_finding_titles_can_be_addressed_independently_of_evidence():
    from grammosaic.assistant.tools.handlers.workspace import ReportTextEdit, edit_report_text
    from grammosaic.assistant.tools.types import ToolFailure

    document = draft("source")
    document["title"] = "领属标记"
    document["blocks"].extend(
        [{"kind": "heading", "title": "领属标记"}, draft("source")["blocks"][0]]
    )
    document = ReportDraft.model_validate(document).model_dump(mode="json")
    opening, heading, _ = document["blocks"]
    update = dict(before="领属标记", after="南美语言的领属标记")
    with pytest.raises(ToolFailure, match="exactly once"):
        edit_report_text(document, [ReportTextEdit(**update)])
    with pytest.raises(ToolFailure, match="Unknown report text path"):
        edit_report_text(document, [ReportTextEdit(claim_path="p_0000000000000001", **update)])
    edited, caption_change = edit_report_text(
        document,
        [
            ReportTextEdit(claim_path="title", **update),
            ReportTextEdit(claim_path=heading["id"], before="领属标记", after="两端的标记"),
            ReportTextEdit(
                claim_path=opening["claims"][0]["id"], before="saved source", after="table"
            ),
        ],
    )
    assert edited.title == update["after"] and edited.blocks[1].title == "两端的标记"
    assert edited.blocks[0].claims[0].text.startswith("The table") and caption_change is None
    assert (
        edited.blocks[0].claims[0].evidence_refs
        == edited.blocks[2].claims[0].evidence_refs
        == ["source"]
    )
    assert all(not path.endswith("title") for path, _ in edited.located_parts())
    assert document["title"] == "领属标记"


def test_data_upload_can_be_reclassified_in_place_without_dropping_evidence(clients):
    client, _, config = clients
    study = create(client)
    upload = client.post(
        f"/api/researches/{study['id']}/files",
        params={"filename": "rows.csv", "purpose": "data", "operation_id": "attach-data"},
        content=b"id,value\n001,first\n002,second\n",
        headers={"Content-Type": "application/octet-stream"},
    )
    assert upload.status_code == 200, upload.text
    study = client.get(f"/api/researches/{study['id']}").json()
    tools, ctx, _ = writing_task(client, config, study)
    read = tools.call(ctx, "research.files", {"file_id": upload.json()["id"]})
    assert read.status == "ok", read.error
    rows = read.result_ref + "#/data/value/rows"
    report = draft(rows)
    report["blocks"][0]["claims"] += [
        {
            "text": "The uploaded table has two rows.",
            "basis": "source",
            "source_use": "passage",
            "source_refs": [read.result_ref],
            "qualification": "",
            "evidence_refs": [rows],
        }
    ]
    first = tools.call(ctx, "workspace.report.generate", {"report": report})
    assert first.status == "ok", first.error
    value = first.data["value"]
    issue, = value["source_citation_issues"]
    second = tools.call(ctx, "workspace.report.generate", {
        "report_id": value["report_id"],
        "citation_edits": [{
            "claim_path": issue["claim_path"], "basis": "program_fact",
            "source_refs": [], "source_use": None, "evidence_refs": [rows, read.result_ref],
        }],
    })
    assert second.status == "ok", second.error
    assert not second.data["value"].get("source_citation_issues")

    def saved(receipt):
        return reports.read_report(
            tools.service, ctx.owner, ctx.research_id, receipt["report_id"]
        ).materials.narrative

    before, after = saved(value), saved(second.data["value"])
    assert (
        issue["claim_path"] == before["blocks"][0]["claims"][1]["id"]
        and "evidence_refs" in issue["reason"]
    )
    assert before["blocks"][0]["claims"][0] == after["blocks"][0]["claims"][0]
    assert before["blocks"][0]["claims"][1]["basis"] == "source"
    corrected = after["blocks"][0]["claims"][1]
    assert corrected["text"] == report["blocks"][0]["claims"][1]["text"]
    assert corrected["basis"] == "program_fact" and not corrected.get("source_use")
    assert corrected["evidence_refs"] == [rows, read.result_ref]
    assert not corrected["source_refs"]


def test_method_citation_is_frozen_at_its_claim_and_survives_revision(clients):
    from research_methods.method_references import method_references

    from grammosaic.assistant.tasks.execution import DurableTools

    client, _, config = clients
    tools, ctx, store = writing_task(client, config, create(client))
    artifact = tools.call(ctx, "workspace.read", {}).result_ref
    report = draft(artifact)
    source, = method_references("sampling-diversity")
    url = source["url"]
    report["blocks"][0]["claims"] += [
        {
            "text": "Sampling by family follows the cited method.",
            "basis": "source",
            "source_use": "method",
            "method_references": [url],
            "qualification": "",
            "evidence_refs": [],
        }
    ]
    report["blocks"][0]["claims"][0]["method_references"] = [url]
    result = tools.call(ctx, "workspace.report.generate", {"report": report})
    assert result.status == "ok", result.error
    assert not result.data["value"].get("source_citation_issues")
    report_id = result.data["value"]["report_id"]
    saved = reports.read_report(tools.service, ctx.owner, ctx.research_id, report_id)
    entries = [e for e in saved.materials.evidence if e.tool == "method.reference"]
    assert len(entries) == 1 and entries[0].value["source"]["supports"] == source["supports"]
    assert saved.html.count(f'href="{url}"') == 1
    assert saved.html.count("方法文献 1</a>") == 2
    assert saved.materials.narrative["blocks"][0]["claims"][0]["evidence_refs"] == [artifact]
    method_path = saved.materials.narrative["blocks"][0]["claims"][1]["id"]
    # Rechecking raw evidence must not erase the separately resolved source.
    wording = tools.call(
        ctx,
        "workspace.report.generate",
        {
            "report_id": report_id,
            "text_edits": [
                {
                    "claim_path": method_path,
                    "before": report["blocks"][0]["claims"][1]["text"],
                    "after": "Families are the sampling units in this study.",
                }
            ],
        },
    )
    assert wording.status == "ok", wording.error
    amended = reports.read_report(
        tools.service, ctx.owner, ctx.research_id, wording.data["value"]["report_id"]
    )
    assert amended.materials.narrative["blocks"][0]["claims"][1]["citation_status"] == "resolved"
    assert amended.materials.narrative["blocks"][0]["claims"][1]["method_references"] == [url]

    revision = tools.call(
        ctx,
        "workspace.report.generate",
        {
            "report_id": report_id,
            "citation_edits": [
                {
                    "claim_path": method_path,
                    "method_references": ["https://example.org/unread"],
                }
            ],
        },
    )
    assert revision.status == "ok", revision.error
    issues = revision.data["value"]["source_citation_issues"]
    assert {i["claim_path"] for i in issues} == {method_path}
    assert any(i["reference"] == "https://example.org/unread" for i in issues)
    bad_id = revision.data["value"]["report_id"]
    assert "example.org" not in reports.read_report(tools.service, ctx.owner, ctx.research_id, bad_id).html
    corrected = tools.call(
        ctx,
        "workspace.report.generate",
        {
            "report_id": bad_id,
            "citation_edits": [{"claim_path": method_path, "method_references": [url]}],
        },
    )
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
        "blocks": [
            {
                "kind": "paragraph",
                "claims": [
                    {
                        "text": "Dunn et al. discuss word order.",
                        "basis": "source",
                        "qualification": "",
                        "evidence_refs": [calculation],
                    }
                ],
            },
            {
                "kind": "paragraph",
                "claims": [
                    {
                        "text": "WALS defines the genitive construction.",
                        "basis": "source",
                        "qualification": "",
                        "evidence_refs": [],
                        "source_refs": ["search"],
                    }
                ],
            },
            {
                "kind": "paragraph",
                "claims": [
                    {
                        "text": "This calculated result motivates comparing Dunn et al. in future.",
                        "basis": "inference",
                        "qualification": "",
                        "evidence_refs": [calculation],
                    }
                ],
            },
        ],
    }
    bad = tools.call(ctx, "workspace.report.generate", {"report": report})
    assert bad.status == "ok", bad.error
    blocked_id = bad.data["value"]["report_id"]
    blocked = reports.read_report(tools.service, ctx.owner, ctx.research_id, blocked_id)
    first, second, _ = [b["claims"][0]["id"] for b in blocked.materials.narrative["blocks"]]
    assert [
        (issue["claim_path"], issue["reference"])
        for issue in bad.data["value"]["source_citation_issues"]
    ] == [
        (first, None),
        (second, "search"),
    ]
    assert blocked.materials.narrative["blocks"][0]["claims"][0]["citation_status"] == "unresolved"
    assert blocked.materials.narrative["blocks"][2]["claims"][0]["citation_status"] == "resolved"
    assert blocked.html.count("来源引用待核对。") == 2
    assert "https://doi.org/" not in blocked.html
    attempt = tools.call(ctx, "workspace.report.generate", {"report_id": blocked_id, "complete": True})
    assert attempt.error.code == "invalid_input"
    assert f"{first}, {second}" in attempt.error.message
    assert "source_refs" in attempt.error.message

    exact = "search#/data/items/0/context"
    reread = tools.call(ctx, "evidence.result", {"result_ref": exact})
    assert reread.status == "ok", reread.error
    correction = tools.call(
        ctx,
        "workspace.report.generate",
        {
            "report_id": blocked_id,
            "citation_edits": [
                {"claim_path": first, "source_refs": [reread.result_ref]},
                {
                    "claim_path": second,
                    "source_refs": ["chapter#/data/items/0/source_details/section"],
                },
            ],
        },
    )
    assert correction.status == "ok", correction.error
    assert "source_citation_issues" not in correction.data["value"]
    corrected = reports.read_report(tools.service, ctx.owner, ctx.research_id, correction.data["value"]["report_id"])
    assert (
        corrected.materials.narrative["blocks"][0]["claims"][0]["text"]
        == report["blocks"][0]["claims"][0]["text"]
    )
    assert (
        corrected.materials.narrative["blocks"][2]["claims"][0]
        == blocked.materials.narrative["blocks"][2]["claims"][0]
    )
    assert corrected.publication == "draft"
    report["blocks"][0]["claims"][0]["source_refs"] = [reread.result_ref]
    report["blocks"][0]["claims"][0]["evidence_refs"].append("search")
    report["blocks"][1]["claims"][0]["source_refs"] = [
        "chapter#/data/items/0/source_details/section"
    ]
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
        assert row.payload["materials"]["narrative"]["blocks"][0]["claims"][0]["source_refs"] == [
            reread.result_ref
        ]


def test_report_preserves_real_expert_guidance_and_exact_record_reference(clients):
    from pydantic import ValidationError

    from grammosaic.research.records import read
    from grammosaic.research.user_messages import read_user_message
    from grammosaic.storage.workspace import TaskRow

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
    assert report["blocks"][0]["claims"][0]["text"] in saved.html
    assert report["blocks"][0]["claims"][0]["qualification"] in saved.html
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
    assert store.summaries(ctx.owner, ctx.research_id)[0].requested_output == "report"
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


@pytest.fixture
def figure_draft(clients):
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
    report["blocks"].extend(
        [
            {"kind": "heading", "title": "A finding with a figure"},
            draft(source.result_ref)["blocks"][0],
            {
                "kind": "artifact",
                "run_id": run.data["value"]["id"],
                "name": "figure.svg",
                "caption": "Original caption",
            },
        ]
    )
    return tools, ctx, store, report


def test_unknown_report_location_offers_only_a_unique_exact_match(figure_draft):
    from grammosaic.assistant.tools.handlers.workspace import ReportTextEdit, edit_report_text
    from grammosaic.assistant.tools.types import ToolFailure

    _, _, _, report = figure_draft
    report = ReportDraft.model_validate(report).model_dump(mode="json")
    path = report["blocks"][3]["id"]
    edit = ReportTextEdit(claim_path=path + ".caption", before="Original caption", after="New")
    with pytest.raises(ToolFailure, match=f"only at claim_path='{path}'"):
        edit_report_text(report, [edit])
    assert report["blocks"][3]["caption"] == "Original caption"
    fixed = edit.model_copy(update={"claim_path": path})
    _, change = edit_report_text(report, [fixed])
    assert change == (edit.before, edit.after)
    report["title"] = edit.before
    with pytest.raises(ToolFailure, match="Read revision"):
        edit_report_text(report, [edit])


def test_agent_edits_caption_citations_without_changing_prose_source_use(figure_draft):
    from research_methods.method_references import method_references

    from grammosaic.assistant.workflows.runner import Decision, ResearchAgent

    tools, ctx, _, report = figure_draft
    agent = ResearchAgent(tools, ctx)
    method, = method_references("sampling-diversity")
    report["blocks"][0]["claims"] += [
        {
            "text": "Each family has equal weight.",
            "basis": "source",
            "qualification": "",
            "evidence_refs": [],
            "source_use": "method",
            "method_references": [method["url"]],
        }
    ]

    def invoke(**arguments):
        return agent.apply(Decision.model_validate({"step": {
            "kind": "tool", "name": "workspace.report.generate", "arguments": arguments,
        }}))

    def saved(receipt):
        assert receipt["status"] == "ok", receipt
        rid = receipt["data"]["value"]["report_id"]
        saved_report = reports.read_report(tools.service, ctx.owner, ctx.research_id, rid)
        return rid, saved_report.materials.narrative

    rid, before = saved(invoke(report=report))
    path = before["blocks"][3]["id"]
    method_path = before["blocks"][0]["claims"][1]["id"]
    revised, after = saved(
        invoke(
            report_id=rid,
            text_edits=[{"before": "Original caption", "after": "Updated caption"}],
            citation_edits=[
                {"claim_path": path, "comparison_refs": []},
                {"claim_path": method_path, "method_references": [method["url"]]},
            ],
        )
    )
    assert after["blocks"][3]["caption"] == "Updated caption"
    assert after["blocks"][0]["claims"][1] == before["blocks"][0]["claims"][1]
    assert after["blocks"][0]["claims"][1]["source_use"] == "method"
    invalid = invoke(
        report_id=revised, citation_edits=[{"claim_path": path, "source_use": "method"}]
    )
    assert invalid["error"]["code"] == "invalid_input"
    _, cleared = saved(
        invoke(
            report_id=revised,
            citation_edits=[
                {
                    "claim_path": method_path,
                    "source_use": None,
                    "method_references": [],
                    "basis": "inference",
                    "evidence_refs": report["blocks"][0]["claims"][0]["evidence_refs"],
                }
            ],
        )
    )
    assert not cleared["blocks"][0]["claims"][1].get("source_use")
    assert cleared["blocks"][0]["claims"][1]["method_references"] == []


def test_caption_only_patch_requires_previous_verifiable_body_read(clients, figure_draft):
    from grammosaic.assistant.tasks.execution import DurableTools

    client, _, _ = clients
    tools, ctx, store, report = figure_draft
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
