"""Review checkpointing must not read scientific source bodies to compare stamps."""
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks import reviewers
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.types import Invocation
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.storage.workspace import MemoryRow, ReportRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


@pytest.fixture
def case(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *a: None)
    owner = client.get("/api/auth/me").json()["id"]
    task = runtime.store.command(owner, research["id"], "start", StartTask(
        operation_id=uuid4().hex, expected_version=research["version"], question="Check the report."
    ))
    ctx = Invocation(owner, research["id"], task["input"], task_id=task["id"],
                     task_generation=task["generation"])
    with runtime.store.database.session() as session:
        for revision, identity in enumerate(("first", "second"), 1):
            record = MemoryEntry(id=identity, kind="evidence", record_type="finding",
                                judgment_kind="interpretation", text="A bounded finding.",
                                basis="inference", evidence_refs=["source#/data/value/content"])
            session.add(MemoryRow(id=identity, research_id=research["id"], revision=revision,
                                  payload=record.model_dump(mode="json")))
        session.add(ReportRow(id="report", research_id=research["id"], payload={
            "id": "report", "html": "<p>Actual report</p>", "created_at": "today",
            "materials": {"narrative": {"title": "Report"}, "evidence": [
                {"reference": "source#/data/value/content"}
            ]},
        }))
        session.commit()
    calls = []

    def read(service, owner, research_id, ref):
        calls.append(ref)
        assert ref == "source"
        return {"tool": "literature.contents", "status": "ok", "result_ref": ref,
                "input": {"document_id": "paper", "view": "units"},
                "data": {"value": {"content": "Complete original scientific passage"}}}

    monkeypatch.setattr("grammosaic.research.evidence_readings.read_saved_evidence", read)
    return runtime, ctx, calls


def test_checkpoint_preserves_science_without_source_reads(case):
    runtime, ctx, calls = case
    checkpoint = reviewers.snapshot(runtime, ctx, include_evidence=False)
    assert not calls
    full = reviewers.snapshot(runtime, ctx)
    assert calls == ["source"]
    assert full["nodes"] == checkpoint["nodes"]
    assert full["reasoning"] == checkpoint["reasoning"]
    assert {k: v for k, v in full["facts"].items() if k != "nodes"} == {
        k: v for k, v in checkpoint["facts"].items() if k != "nodes"
    }
    for key, node in full["facts"]["nodes"].items():
        actual = {k: v for k, v in node.items() if k != "evidence"}
        assert actual == checkpoint["facts"]["nodes"][key]
        arguments = node["evidence"][0]["read"]["arguments"]
        assert arguments["result_ref"] == "source#/data/value/content"
    calls.clear()
    assert not reviewers.refresh(
        runtime, ctx, saved=checkpoint, stage_baseline=checkpoint["nodes"]
    )
    assert not calls
    with runtime.store.database.session() as session:
        row = session.get(MemoryRow, "first")
        row.payload = {**row.payload, "text": "The interpretation changed."}
        session.commit()
    updated = reviewers.snapshot(runtime, ctx, include_evidence=False)
    assert updated["nodes"]["finding:first"] != checkpoint["nodes"]["finding:first"]
    assert not calls


def test_actual_review_loads_shared_source_once_and_keeps_all_edges(case):
    runtime, ctx, calls = case
    checkpoint = reviewers.snapshot(runtime, ctx, include_evidence=False)
    child = reviewers.refresh(runtime, ctx, saved=checkpoint)[0]
    saved = runtime.store.get(ctx.owner, ctx.research_id, child["id"])["worker"]["review"]
    assert calls == ["source"]
    assert set(saved["facts"]["nodes"]) == set(checkpoint["facts"]["nodes"])
    assert all(node["evidence"][0]["reference"] == "source#/data/value/content"
               for node in saved["facts"]["nodes"].values())
    calls.clear()
    assert reviewers.refresh(runtime, ctx, saved=checkpoint)[0]["id"] == child["id"]
    assert not calls


def test_informed_report_lookup_and_directory_reuse_same_receipt(case):
    runtime, ctx, calls = case
    review = reviewers.snapshot(runtime, ctx, report_id="report", include_evidence=False)
    assert not calls
    context = reviewers.author_context(runtime, ctx, review)
    assert calls == ["source"]
    assert context["evidence"][0]["read"]["arguments"]["result_ref"] == "source#/data/value/content"
