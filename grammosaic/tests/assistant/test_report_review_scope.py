"""Report consultations keep their exact document and a shared source directory."""

from copy import deepcopy
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks import reviewers
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.handlers.workers import ReviewRequest
from grammosaic.assistant.tools.types import Invocation
from grammosaic.errors import ConflictError
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.storage.workspace import MemoryRow, ReportRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


def test_shared_directory_preserves_edges_and_informed_access():
    original_source = {"reference": "paper#/section", "read": {"tool": "evidence.result"}}
    withheld = {"reference": "author", "availability": "available_in_informed_review"}
    informed = {"reference": "author", "read": {"tool": "evidence.result"}}
    frame = {
        "scientific_facts": {"nodes": {
            name: {"evidence_refs": ["paper#/section", "author"],
                   "evidence": [original_source, withheld], "targets": [name]}
            for name in ("report:one", "finding:one")
        }},
        "current_author_basis": {"evidence": [original_source, informed]},
    }
    saved = deepcopy(frame)
    result = reviewers.compact_evidence(frame)
    assert result["evidence_directory"] == [original_source, informed]
    assert result["current_author_basis"]["evidence_refs"] == ["paper#/section", "author"]
    for name, node in result["scientific_facts"]["nodes"].items():
        assert node == {"evidence_refs": ["paper#/section", "author"], "targets": [name]}
    assert frame == saved
    assert reviewers.compact_evidence(result) == result


def test_report_consultation_selects_exact_document_not_latest_or_whole_study(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    owner = client.get("/api/auth/me").json()["id"]
    task = runtime.store.command(owner, research["id"], "start", StartTask(
        operation_id=uuid4().hex, expected_version=research["version"], question="Review my report."
    ))
    ctx = Invocation(owner, research["id"], task["input"],
                     task_id=task["id"], task_generation=task["generation"])
    with runtime.store.database.session() as session:
        for identity, time in (("requested", "01"), ("latest", "02")):
            session.add(ReportRow(id=identity, research_id=research["id"], payload={
                "id": identity, "html": "<p>Actual report " + identity + "</p>",
                "created_at": "2026-11-15T" + time + ":00:00Z",
                "materials": {"narrative": {"title": identity}, "evidence": []},
            }))
        session.add(MemoryRow(id="unrelated", research_id=research["id"], revision=1,
                             payload=MemoryEntry(id="unrelated", kind="evidence",
                                 record_type="finding", judgment_kind="interpretation",
                                 text="Unrelated scientific claim", basis="inference"
                             ).model_dump(mode="json")))
        session.commit()
    all_facts = reviewers.snapshot(runtime, ctx, consultation=True)
    assert "finding:unrelated" in all_facts["nodes"]
    request = ReviewRequest(operation_id=uuid4().hex, report_id="requested",
                            question="Does this report's argument hold?", rationale="Check claims.")
    child = reviewers.refresh(runtime, ctx, request=request)[0]
    row = runtime.store.get(owner, research["id"], child["id"])
    review = row["worker"]["review"]
    assert review["subject"] == "report"
    assert set(review["facts"]["nodes"]) == {"report:requested"}
    assert "materials" not in review["facts"]
    assert "unresolved_questions" not in review["facts"]
    assert "finding:unrelated" not in review["nodes"]
    author = reviewers.author_context(runtime, ctx, review)
    assert [item["report_id"] for item in author["documents"]] == ["requested"]
    assert not author["related_records"]
    assert reviewers.refresh(runtime, ctx, request=request)[0]["id"] == child["id"]
    with pytest.raises(ConflictError, match="existing authored report"):
        reviewers.snapshot(runtime, ctx, report_id="absent")
