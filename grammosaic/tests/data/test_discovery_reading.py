"""Exact discovery reads keep directory delivery free of document bodies."""

from pathlib import Path

import pytest

from grammosaic.data.sources.foundation import FoundationData
from grammosaic.errors import NotFoundError


def foundation_root():
    root = Path(__file__).resolve().parents[3] / "research-data"
    if not (root / "databases/grambank/prepared/discovery.sqlite").exists():
        pytest.skip("Prepared discovery fixture unavailable")
    pytest.importorskip("research_data.discovery")
    return root


def test_real_directory_and_exact_sections(monkeypatch):
    data = FoundationData(foundation_root())
    from research_data.discovery import DiscoveryReader

    original = DiscoveryReader.document

    def no_body(*args, **kwargs):
        raise AssertionError("directory must not read document text")

    monkeypatch.setattr(DiscoveryReader, "document", no_body)
    details = data.source_details("grambank:GB059")
    assert details["documents"] and details["sections"]
    assert "description" not in details["variable"]
    assert "codes" not in details
    assert all("text" not in item for item in details["documents"] + details["sections"])
    monkeypatch.setattr(DiscoveryReader, "document", original)
    procedure = next(s for s in details["sections"] if s["heading_path"][-1:] == ["Procedure"])
    read = data.source_details("grambank:GB059", section_id=procedure["section_id"])
    assert set(read) == {"source", "variable", "section", "links", "bibliography"}
    assert read["bibliography"]["url"] == "https://grambank.clld.org/parameters/GB059"
    assert read["section"]["content_role"] == "coding"
    assert all(link["scope"] == "measurement" for link in read["links"])
    assert read["section"]["text"]
    document = data.source_details("grambank:GB059", document_id=procedure["document_id"])
    assert read["section"]["text"] in document["document"]["text"]
    assert all(link["document_id"] == procedure["document_id"] for link in document["links"])
    with pytest.raises(NotFoundError):
        data.source_details("grambank:GB001", section_id=procedure["section_id"])
    with pytest.raises(NotFoundError):
        data.source_details("grambank:GB001", document_id=procedure["document_id"])
    with pytest.raises(ValueError):
        data.source_details("grambank:GB059", section_id="a", document_id="b")


def test_full_codebook_is_explicit():
    data = FoundationData(foundation_root())
    details = data.source_details("dplace:EcoRegion", include_codes=True)
    assert len(details["codes"]) == 828
    assert all("text" not in row for row in details["documents"])


def test_shared_chapter_keeps_target_section_scope_and_full_document_read():
    data = FoundationData(foundation_root())
    first = data.source_details("wals:58A")
    second = data.source_details("wals:58B")
    first_ids = {section["section_id"] for section in first["sections"]}
    second_ids = {section["section_id"] for section in second["sections"]}
    target = next(
        section
        for section in first["sections"]
        if section["content_role"] == "coding" and section["section_id"] not in second_ids
    )
    assert first_ids != second_ids
    read = data.source_details("wals:58A", section_id=target["section_id"])
    assert read["section"]["text"]
    assert read["links"][0]["scope"] == "measurement"
    assert read["links"][0]["scope_basis"]["kind"] == "values_caption"
    with pytest.raises(NotFoundError):
        data.source_details("wals:58B", section_id=target["section_id"])
    # The same original chapter remains available for comparing its definitions.
    complete = data.source_details("wals:58B", document_id=target["document_id"])
    assert read["section"]["text"] in complete["document"]["text"]
    assert {section["section_id"] for section in complete["sections"]} == second_ids
    assert target["section_id"] not in {s["section_id"] for s in complete["sections"]}
