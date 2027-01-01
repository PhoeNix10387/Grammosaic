"""Data can supply a primary language example without becoming a publication."""

import pytest

from grammosaic.app.report_narrative import (
    literature_sources,
    report_evidence,
    report_source_issues,
)
from grammosaic.research.report_content import ReportDraft
from tests.fixtures.assistant.source_receipts import upload_receipt as receipt


def example(ref, use="passage"):
    return ReportDraft(title="Possession", blocks=[{
        "kind": "example", "language": "Sample", "text": "li ta mus.",
        "locator": "p. 3 (7)", "translation": "My axe.", "basis": "source",
        "evidence_refs": [ref], "source_use": use,
    }])


@pytest.mark.parametrize("kind,source,allowed", [
    ("message", "user_request", True), ("message", "initial_question", True),
    ("result", "user_request", False), ("message", "host_continuation", False),
])
def test_original_statement_can_be_attributed_without_becoming_a_publication(kind, source, allowed):
    message = {"kind": kind, "source": source, "event_id": 7, "text": "li ta mus."}
    raw = {"tool": "research.history", "status": "ok", "research_id": "study-a",
           "result_ref": "saved", "data": {"value": {"items": [message]}}}
    ref = "saved#/data/value/items/0/text"
    evidence = report_evidence(ref, raw, message["text"])
    assert (evidence.reading_scope == "researcher_statement") == allowed
    assert not literature_sources([evidence])
    assert bool(report_source_issues(example(ref), [evidence])) != allowed
    for use in ("author_view", "method", "empirical", "bibliography"):
        assert report_source_issues(example(ref, use), [evidence])
    assert report_evidence(ref, raw, "imputed").reading_scope is None
    assert report_evidence(ref.removesuffix("/text"), raw, message).reading_scope is None


@pytest.mark.parametrize("pointer", ["", "#/data/value", "#/data/value/text"])
def test_primary_text_does_not_imply_author_view_result_or_method(pointer):
    raw = receipt(purpose="data")
    raw["data"]["value"]["text"] = "li ta mus."
    ref = "saved" + pointer
    evidence = report_evidence(ref, raw, "li ta mus.")
    assert evidence.reading_scope == "data_passage"
    assert evidence.access == "owner_upload"
    assert evidence.value["location"]["page_start"] == 3
    assert "li ta mus." not in str(evidence.value)
    assert literature_sources([evidence]) == []
    for use in [None, "passage", "lead", "bibliography", "author_view", "empirical", "method"]:
        errors = report_source_issues(example(ref, use), [evidence])
        assert bool(errors) == (use not in {None, "passage"})
    wrong = example(ref)
    wrong.blocks[0].source_refs = [ref]
    assert report_source_issues(wrong, [evidence])[0]["reference"] == ref


@pytest.mark.parametrize("pointer", ["/source/title", "/page", "/file", "/rows/0", "/text"])
def test_data_file_metadata_and_empty_readings_do_not_establish_wording(pointer):
    raw = receipt(purpose="data")
    raw["data"]["value"]["rows"] = [["data"]]
    if pointer == "/text":
        raw["data"]["value"]["text"] = "  "
    ref = "saved#/data/value" + pointer
    evidence = report_evidence(ref, raw, "data")
    assert evidence.reading_scope is None
    assert report_source_issues(example(ref), [evidence])
