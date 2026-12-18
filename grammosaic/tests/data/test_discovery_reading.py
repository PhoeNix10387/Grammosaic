"""Exact discovery reads keep directory delivery free of document bodies."""

import pytest

from grammosaic.data.sources.foundation import FoundationData
from grammosaic.errors import NotFoundError


@pytest.fixture
def data(public_data_root):
    root = public_data_root
    if not (root / "databases/grambank/prepared/discovery.sqlite").exists():
        pytest.skip("Prepared discovery fixture unavailable")
    pytest.importorskip("research_data.discovery")
    return FoundationData(root)


def test_definition_counts_original_objects_and_preserves_society_collections(data):
    assert data.source_details("dplace:SCCS234")["coding_reference"] == {
        "variable_id": "EA030", "source_note": "[Note, identical to EA030]"
    }
    assert "coding_reference" not in data.source_details("dplace:EA030")
    assert data.source_details("wals:81A")["source_coverage"] == [
        dict(total=2662, with_value=1376, only_missing=0, unrecorded=1286)
    ]
    assert data.source_details("grambank:GB020")["source_coverage"] == [
        dict(total=2467, with_value=2198, only_missing=205, unrecorded=64)
    ]
    assert data.source_details("dplace:EA012")["source_coverage"] == [
        dict(collection="dplace-dataset-ea", total=1291, with_value=1267,
             only_missing=24, unrecorded=0)
    ]
    rows = data.source_details("dplace:EcoRegion")["source_coverage"]
    assert len({row["collection"] for row in rows}) == len(rows) > 1
    assert all(row["with_value"] + row["only_missing"] + row["unrecorded"] == row["total"]
               for row in rows)


def test_real_directory_and_exact_sections(data, monkeypatch):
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


def test_full_codebook_is_explicit(data):
    details = data.source_details("dplace:EcoRegion", include_codes=True)
    assert len(details["codes"]) == 828
    assert all("text" not in row for row in details["documents"])


def test_shared_chapter_keeps_target_section_scope_and_full_document_read(data):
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
