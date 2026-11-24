"""Rechecking a judgment remains discoverable across a scoped continuation."""

from grammosaic.assistant.tasks.memory import directory, select_entries
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.objects import RecordTarget


def test_scoped_memory_keeps_check_and_its_exact_trigger_without_unrelated_findings():
    target = RecordTarget(kind="material", id="measurement")
    finding = MemoryEntry(
        id="finding", kind="evidence", text="A qualified finding", targets=[target]
    )
    guidance = MemoryEntry(id="guidance:1", kind="researcher_note", text="Check meaning")
    review = MemoryEntry(
        id="check",
        kind="suggestion",
        record_type="reason",
        text="Original conclusion remains restricted to the observed sample",
        judgment_review={
            "reviewed_record_id": "finding",
            "trigger_record_ids": ["guidance:1"],
            "outcome": "retain",
            "reason": "The original finding already used the requested meaning.",
        },
    )
    unrelated = MemoryEntry(
        id="unrelated",
        kind="evidence",
        text="Another study component",
        related_record_ids=["guidance:1"],
    )
    selected = select_entries(
        [finding, guidance, review, unrelated], targets=[target], include_global=False
    )
    assert {entry.id for entry in selected} == {"finding", "guidance:1", "check"}
    shown = {entry["id"]: entry for entry in directory(selected)}
    assert shown["check"]["judgment_review"] == review.judgment_review.model_dump(mode="json")
    assert shown["check"]["read"]["arguments"] == {"record_id": "check"}


def test_review_survives_compact_receipt_but_superseded_check_is_not_current_instruction():
    review = MemoryEntry(
        id="check",
        kind="suggestion",
        text="An earlier review",
        content="An earlier review",
        status="superseded",
        judgment_review={
            "reviewed_record_id": "finding",
            "trigger_record_ids": ["guidance:1"],
            "outcome": "pending",
            "reason": "The definition was unavailable at the time.",
        },
    )
    full = review.model_dump(mode="json")
    projected = compact(
        {
            "tool": "research.record.read",
            "status": "ok",
            "result_ref": "synthetic-check",
            "data": {"value": full},
        }
    )
    assert projected["data"]["value"]["judgment_review"] == full["judgment_review"]
    historical = directory([review], include_superseded_content=False)[0]
    assert "judgment_review" not in historical
    assert historical["status"] == "superseded"
    assert historical["read"]["arguments"] == {"record_id": "check"}


def test_directory_distinguishes_closure_from_findings_without_repeating_answer():
    closure = MemoryEntry(
        id="closure", kind="evidence", record_type="reason",
        text="A stopping assessment", summary="The complete scientific answer",
        closure_review={
            "outcome": "evidence_limited", "answer": "The complete scientific answer",
            "stop_reason": "Available evidence has been examined",
            "remaining_uncertainties": ["The mechanism is uncertain"],
        },
    )
    finding = MemoryEntry(
        id="finding", kind="evidence", record_type="finding", text="Original finding",
        status="needs_review",
    )
    shown = {item["id"]: item for item in directory([finding, closure])}
    assert shown["finding"]["reading_role"] == "pending"
    assert shown["finding"]["summary"] == "Original finding"
    assert shown["closure"]["reading_role"] == "closure"
    assert "summary" not in shown["closure"]
    assert shown["closure"]["closure_review"] == {
        "outcome": "evidence_limited", "stop_reason": "Available evidence has been examined",
        "remaining_uncertainties": ["The mechanism is uncertain"],
    }
    assert shown["closure"]["read"]["arguments"] == {"record_id": "closure"}
    assert closure.closure_review.answer == "The complete scientific answer"
