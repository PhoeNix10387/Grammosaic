"""Scientific review receives relevant knowledge with staged source boundaries."""

import pytest
from sqlalchemy import func, select

from grammosaic.assistant.tasks import reviewers
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.tools.types import Invocation, ToolFailure
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.storage.workspace import MemoryRow, ReportRow, ResearchRecord
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


@pytest.fixture
def case(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    owner = client.get("/api/auth/me").json()["id"]
    ctx = Invocation(owner, research["id"], research)
    receipts = {
        "paper": {
            "tool": "literature.read",
            "status": "ok",
            "result_ref": "paper",
            "input": {"work_id": "work"},
            "data": {
                "value": {
                    "source": {"title": "Actual source", "work_id": "work"},
                    "reading": {"scope": "section", "full_text_available": False},
                    "content": {"section": "Meaning", "text": "Original source passage"},
                }
            },
        },
        "author": {
            "tool": "research.record.read",
            "status": "ok",
            "result_ref": "author",
            "input": {"record_id": "support"},
            "data": {"value": {"text": "Author inference"}},
        },
    }
    monkeypatch.setattr(
        "grammosaic.research.evidence_readings.read_saved_evidence",
        lambda service, owner, research_id, ref: receipts[ref],
    )
    return runtime, ctx, receipts


def save_record(runtime, ctx, identity, **values):
    record = MemoryEntry.model_validate(
        {
            "id": identity,
            "kind": "evidence",
            "record_type": "reason",
            "text": "Private author judgment: " + identity,
            "title": identity,
            "summary": "Private interpretation",
            "basis": "inference",
            **values,
        }
    )
    with runtime.store.database.session() as session:
        revision = (
            session.scalar(
                select(func.max(MemoryRow.revision)).where(MemoryRow.research_id == ctx.research_id)
            )
            or 0
        ) + 1
        session.add(
            MemoryRow(
                id=identity,
                research_id=ctx.research_id,
                revision=revision,
                payload=record.model_dump(mode="json"),
            )
        )
        session.commit()
    return record


def test_independent_support_refs_keep_exact_location_and_hide_author_prose(case):
    runtime, ctx, _ = case
    narrow = "paper#/data/value/content"
    save_record(runtime, ctx, "support", evidence_refs=[narrow, "author"])
    save_record(runtime, ctx, "unrelated", evidence_refs=["paper"])
    save_record(
        runtime,
        ctx,
        "finding",
        record_type="finding",
        judgment_kind="interpretation",
        related_record_ids=["support"],
    )
    saved = reviewers.snapshot(runtime, ctx)
    facts = saved["facts"]["nodes"]["finding:finding"]
    assert facts["evidence_refs"] == [narrow, "author"]
    assert "Private" not in str(saved["facts"])
    directory = facts["evidence"][0]
    assert directory["source"]["title"] == "Actual source"
    assert directory["reading"]["scope"] == "section"
    assert directory["reading"]["location"]["section"] == "Meaning"
    assert directory["read"]["arguments"]["result_ref"] == narrow
    assert "Original source passage" not in str(directory)
    assert facts["evidence"][1]["availability"] == "available_in_informed_review"

    ctx.worker_scope = {"review": saved, "review_stage": "independent"}
    reader = EvidenceTools()
    reader.service = runtime.store.service
    assert reader._resolve_reference(ctx, narrow)["text"] == "Original source passage"
    with pytest.raises(ToolFailure, match="outside scope"):
        reader._resolve_reference(ctx, "paper")
    with pytest.raises(ToolFailure, match="outside the current scientific review"):
        reader._resolve_reference(ctx, "author")
    ctx.worker_scope = {**ctx.worker_scope, "review_stage": "informed"}
    assert reader._resolve_reference(ctx, "author")["data"]["value"]["text"] == "Author inference"


@pytest.mark.parametrize("cite_record", [False, True])
def test_report_only_informed_context_selects_report_and_saved_cited_records(case, cite_record):
    runtime, ctx, receipts = case
    receipts["author"]["input"]["record_id"] = "cited"
    receipts["record-wrapper"] = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "record-wrapper",
        "input": {"result_ref": "author#/data/value"},
        "data": {"value": receipts["author"]["data"]["value"]},
    }
    save_record(
        runtime,
        ctx,
        "cited",
        evidence_refs=["paper#/data/value/content"],
        targets=[{"kind": "analysis", "id": "analysis"}],
    )
    save_record(
        runtime,
        ctx,
        "targeted",
        targets=[{"kind": "report", "id": "report"}],
    )
    save_record(runtime, ctx, "unrelated")
    with runtime.store.database.session() as session:
        research = session.get(ResearchRecord, ctx.research_id)
        research.payload = {
            **research.payload,
            "requirements": [
                {
                    "id": "relevant",
                    "origin": {"actor": "user"},
                    "version": 1,
                    "text": "Interpret this report carefully.",
                    "targets": [{"kind": "analysis", "id": "analysis"}],
                },
                {
                    "id": "unrelated",
                    "origin": {"actor": "user"},
                    "version": 1,
                    "text": "Unrelated instruction.",
                    "targets": [{"kind": "analysis", "id": "other"}],
                },
            ],
        }
        session.add(
            ReportRow(
                id="report",
                research_id=ctx.research_id,
                payload={
                    "id": "report",
                    "html": "<p>Actual saved report</p>",
                    "materials": {"records": [{"id": "cited"}, {"id": "unrelated"}]},
                },
            )
        )
        session.commit()
    review = {
        "nodes": {"report:report": "stamp"},
        "facts": {
            "nodes": {
                "report:report": {
                    "report_id": "report",
                    "evidence_refs": ["record-wrapper#/data/value"] if cite_record else [],
                },
            }
        },
        "reasoning": {},
    }
    informed = reviewers.author_context(runtime, ctx, review)
    assert {record["id"] for record in informed["related_records"]} == (
        {"cited", "targeted"} if cite_record else {"targeted"}
    )
    assert [item["text"] for item in informed["expert_guidance"]] == (
        ["Interpret this report carefully."] if cite_record else []
    )
    if cite_record:
        assert (
            informed["evidence"][0]["read"]["arguments"]["result_ref"]
            == "paper#/data/value/content"
        )
    else:
        assert informed["evidence"] == []
    assert informed["documents"][0]["read"]["arguments"]["report_id"] == "report"
