"""A located contribution has one address across measurement, research and reading surfaces."""

from urllib.parse import quote

import pytest
from pydantic import ValidationError

from grammosaic.app.research.discussion_contracts import LiteratureReference
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.errors import ConflictError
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
