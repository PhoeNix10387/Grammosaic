"""A located contribution has one address across measurement, research and reading surfaces."""

from urllib.parse import quote

import pytest
from pydantic import ValidationError

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.errors import ConflictError
from grammosaic.research.discussion_contracts import LiteratureReference
from grammosaic.research.publication import native_table, pinned_passage, publication_preview
from grammosaic.research.source_locations import located_source
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study


def test_scope_is_explicit_in_the_question_and_cannot_mix_addresses():
    base = {"work_id": "book", "release": "snapshot"}
    assert LiteratureReference(**base).identity is None
    assert LiteratureReference(**base, document_id="doc", identity="unit:a").identity == "unit:a"
    for fields in [
        {**base, "identity": "unit:a"},
        {**base, "document_id": "doc"},
        {"source_ref": "saved", "identity": "unit:a", "document_id": "doc"},
    ]:
        with pytest.raises(ValidationError):
            LiteratureReference(**fields)


def test_safe_original_table_keeps_cell_values_and_complex_tables_keep_text():
    raw = (
        '<table id="map"><caption>Table</caption><tr><th>Category</th><th>N</th></tr>'
        '<tr><td><a href="#">No dominant order</a></td><td>189</td></tr></table>'
    )
    unit = {"kind": "table", "raw": {"source_html": raw}, "text": "Preserved text"}
    cells = {
        "caption": "Table",
        "columns": ["Category", "N"],
        "rows": [["No dominant order", "189"]],
    }
    assert native_table(unit) == {"table": cells, "native_anchor": "map"}
    assert publication_preview({"context": {"hit": unit}, "other": "unrelated"}) == [
        {"table": cells}
    ]
    unit["raw"]["source_html"] = raw.replace("<td>", '<td colspan="2">')
    assert publication_preview({"units": [unit]}) == [{"text": "Preserved text"}]
    assert publication_preview({"units": [], "other": "not an original"}) == []


def test_publication_scope_follows_the_actual_text_not_a_directory_or_another_item():
    chapter = {"id": "81", "title": "Title", "authors": "Contributor"}
    link = dict(
        release="release",
        work_id="book",
        document_id="doc",
        file_sha256="a" * 64,
        chapter=chapter,
        title="Book",
        year=2013,
        unit_id="unit:section",
        chapter_unit_id="unit:chapter",
    )
    details = {"publication": link}
    data = {"items": [{"source_details": details}]}
    receipt = {"tool": "variables.source", "status": "ok", "data": data, "result_ref": "saved"}
    assert located_source(receipt) is None
    details["section"] = {"text": "Original.", "heading_path": ["Title", "Definition"]}
    section = located_source(receipt, "saved#/data/items/0/source_details/section/text")
    assert section["identity"] == "unit:section" and section["section"] == "Definition"
    assert section["page"] is None and section["chapter"] == chapter
    assert located_source(receipt, "saved#/data/items/0/source_details/publication") is None
    assert located_source(receipt, "saved#/data/items/0/source_details/document") is None
    del details["section"]
    details["document"] = {"text": "Full chapter."}
    assert located_source(receipt)["identity"] == "unit:chapter"
    data["items"].append({"source_details": {}})
    assert located_source(receipt) is None
    assert located_source(receipt, "saved#/data/items/1") is None


def test_installed_measurement_adoption_reading_and_followup_agree(foundation_app):
    client, service = foundation_app
    identity = "wals:81A"
    reading = service.source_measurement_reading(identity)
    if not reading.publication:
        pytest.skip("Full publication and the matching public snapshot required")
    link = reading.publication.model_dump(mode="json")
    assert link["chapter"]["id"] == "81" and link["kind"] == "table"
    study, root, owner, by_variable = setup_study(client, service, [identity])
    material = by_variable[identity]["id"]
    response = client.get(f"{root}/materials/{quote(material, safe='')}/interpretation")
    response.raise_for_status()
    assert response.json()["publication"] == link
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, study)
        adopted = tools.call(ctx, "measurement.read", {"material_id": material})
        assert adopted.status == "ok", adopted.error
        assert adopted.data["value"]["publication"] == link
        candidate = tools.call(ctx, "variables.read", {"ids": [identity]})
        assert candidate.status == "ok", candidate.error
        assert candidate.data["items"][0]["publication"] == link
        assert tools.saved_read(ctx, "variables.read", candidate.input) is not None
        tools._literature_pointer = b'{"sha256": "another-edition"}'
        assert tools.saved_read(ctx, "variables.read", candidate.input) is None
    finally:
        tools.close()
    original = {k: link[k] for k in ("work_id", "document_id", "release")}
    original["identity"] = link["unit_id"]
    focus = pinned_passage(service.config, original)
    assert focus["publication"]["applies_to"] == ["81A"]
    assert sorted(focus["publication"]["chapter_measurements"]) == ["81A", "81B"]
    assert "189" in focus["text"] and focus["read"]["arguments"]["identity"] == link["unit_id"]
    with pytest.raises(ConflictError):
        pinned_passage(service.config, {**original, "work_id": "another-book"})
    with pytest.raises(ConflictError):
        pinned_passage(service.config, {**original, "release": "unverified-edition"})


def test_section_excerpt_opens_only_a_unique_unit_in_the_same_saved_edition(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import Mock

    from grammosaic.research.evidence_trace import read_original
    from grammosaic.research.objects import RecordTarget

    section = dict(
        title="Definition", section_id="s", scope="measurement", variable_ids=["87A"],
        unit_id="heading", offset=35, end_offset=38,
    )
    publication = dict(
        database="wals", version="v", variable_id="87A", release="release",
        work_id="book", document_id="doc", reading_id="edition", file_sha256="a" * 64,
        chapter={"id": "87", "title": "Order"}, title="Atlas", year=2013,
        chapter_unit_id="chapter", unit_id="heading", scope="measurement",
        kind="section", sections=[section],
    )
    passage = "[Name](https://example.org) **both** orders\nno dominant order"
    details = {
        "publication": publication,
        "section": {"section_id": "s", "text": passage, "heading_path": ["Definition"]},
        "source": {"database": "wals", "version": "v"},
        "variable": {"variable_id": "87A", "name": "Order"},
    }
    saved = {
        "tool": "variables.source", "research_id": "rid", "result_ref": "result:original",
        "status": "ok", "data": {"items": [{"source_details": details}]},
    }
    monkeypatch.setattr(
        "grammosaic.research.evidence_readings.read_saved_evidence", lambda *_: saved
    )
    library = Mock()
    current = dict(publication, locations=[section])
    library.measurement_source.return_value = current
    units = [
        {"id": "heading", "text": "Definition"},
        {"id": "first", "text": "Name both\u00a0orders"},
        {"id": "second", "text": "no dominant order"},
    ]
    library.contents.return_value = {"units": units}
    monkeypatch.setattr(
        "research_literature.search.knowledge_base.LiteratureKnowledgeBase",
        lambda _: nullcontext(library),
    )
    service = SimpleNamespace(config=SimpleNamespace(literature_root="test"))

    def open_span(start, end):
        pointer = f"/data/items/0/source_details/section/text/@{start}:{end}"
        target = RecordTarget(kind="measurement", id="result:original", pointer=pointer)
        trace = read_original(service, "owner", "rid", target)
        assert trace.publication.result_ref == "result:original#" + pointer
        assert trace.original["text"] == passage[start:end]
        if trace.publication.identity == "heading":
            assert trace.original["publication_location"] == "section"
        return trace.publication.identity

    assert open_span(0, len(passage)) == "first"
    library.contents.assert_called_once_with("doc", offset=35, limit=3)
    assert open_span(passage.index("no dominant"), len(passage)) == "second"
    assert open_span(passage.index("orders"), passage.index("orders") + 5) == "heading"
    assert open_span(0, 9) == "heading"
    for key in ("release", "work_id", "file_sha256", "reading_id", "document_id", "unit_id"):
        library.measurement_source.return_value = {**current, key: "different"}
        assert open_span(0, len(passage)) == "heading"
    library.measurement_source.return_value = current
    units.pop()
    assert open_span(0, passage.index("orders") + 6) == "heading"
