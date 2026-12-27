"""Reading entries resolve to original text, including after rowid gaps."""

import json
import sqlite3
from unittest.mock import patch

from research_literature.reading.chunks import ChunkReader, located_block, navigation_kind
from research_literature.reading.overview import _entries


def make_reader(tmp_path, units):
    path = tmp_path / "overview.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE units(id TEXT PRIMARY KEY,payload TEXT)")
        for i, unit in enumerate(units):
            unit.update(id=f"unit:{i}")
            db.execute("INSERT INTO units VALUES (?,?)", (unit["id"], json.dumps(unit)))
    return ChunkReader(path)


def test_pdf_observed_titles_page_and_locate_text_without_inventing_hierarchy(tmp_path):
    reader = make_reader(
        tmp_path,
        [
            {"kind": "text", "text": "Publisher"},
            {
                "kind": "paragraph_title",
                "text": "Methods",
                "page": 2,
                "raw": {"level": 2},
                "section_evidence": "local_heading_only",
            },
            {"kind": "text", "text": "Full methods including qualifications."},
            {"kind": "table", "text": "Full table"},
            {"kind": "paragraph_title", "text": "Results", "page": 4},
        ],
    )
    try:
        with sqlite3.connect(reader.path) as db:
            db.execute("DELETE FROM units WHERE id='unit:0'")
        first = reader.overview(limit=1)
        assert first["structure"] == "source_headings"
        assert first["total_units"] == 4 and first["total"] == 2
        entry = first["entries"][0]
        assert entry["offset"] == 0 and entry["unit_id"] == "unit:1"
        assert entry["level"] == 2 and entry["section_evidence"] == "local_heading_only"
        page = reader.contents(offset=entry["offset"], limit=3)
        assert [u["id"] for u in page["units"]] == ["unit:1", "unit:2", "unit:3"]
        with patch("research_literature.reading.overview.sqlite3.connect") as connect:
            second = reader.overview(offset=first["next_offset"], limit=1)
            connect.assert_not_called()
        assert second["entries"][0]["offset"] == 3
        first["entries"][0]["title"] = "caller changed title"
        assert reader.overview()["entries"][0]["title"] == "Methods"
    finally:
        reader.close()


def test_native_book_entries_are_chapters_not_every_subheading(tmp_path):
    a = {"anchor": "chapter-a", "title": "Chapter A"}
    b = {"anchor": "chapter-b", "title": "Chapter B"}
    reader = make_reader(
        tmp_path,
        [
            {"kind": "paragraph_title", "text": "A", "chapter": a},
            {"kind": "text", "text": "Full text", "chapter": a},
            {"kind": "paragraph_title", "text": "Subsection", "chapter": a},
            {"kind": "text", "text": "No heading in B", "chapter": b},
        ],
    )
    try:
        value = reader.overview()
        assert value["structure"] == "chapters"
        assert [e["title"] for e in value["entries"]] == ["Chapter A", "Chapter B"]
        assert [e["offset"] for e in value["entries"]] == [0, 3]
        with sqlite3.connect(reader.path) as db:
            db.execute(
                "INSERT INTO units VALUES ('unit:new',?)",
                (
                    json.dumps(
                        {
                            "kind": "doc_title",
                            "text": "C",
                            "chapter": {"anchor": "chapter-c", "title": "Chapter C"},
                        }
                    ),
                ),
            )
        assert reader.overview()["total"] == 3
    finally:
        reader.close()


def test_no_headings_does_not_fabricate_a_summary(tmp_path):
    reader = make_reader(tmp_path, [{"kind": "text", "text": "Original abstract and body."}])
    try:
        assert reader.overview()["structure"] == "unavailable"
        assert reader.overview()["entries"] == []
        assert reader.contents()["units"][0]["text"] == "Original abstract and body."
    finally:
        reader.close()
        _entries.cache_clear()


def test_chapter_location_keeps_original_text_without_the_storage_page_number():
    from research_literature.reading.chunks import located_content

    chapter = {"id": "34", "title": "Chapter", "anchor": "chapter-34", "page_idx": 34}
    block = {"chapter": chapter, "pages": [35], "text": "Original", "section_path": ["Examples"]}
    adjacent = {"chapter": chapter, "page": 35, "text": "Related"}
    raw = {"hit": block, "related_units": [adjacent]}
    value = located_content(raw)
    assert value["hit"]["section_path"] == ["Examples"] and value["hit"]["text"] == "Original"
    assert "pages" not in value["hit"] and "page" not in value["related_units"][0]
    assert value["hit"]["chapter"] == {"id": "34", "title": "Chapter", "anchor": "chapter-34"}
    assert raw["hit"]["pages"] == [35]


def test_navigation_retains_recorded_heading_decisions_and_native_contents():
    unit = {"kind": "paragraph_title", "role": "body", "anchor": "p1:b0", "section": "p1:b0"}
    assert located_block(unit)["navigation"] == "heading"
    assert navigation_kind({**unit, "section": "preamble"}) is None
    assert navigation_kind({**unit, "navigation": "work"}) == "work"
    assert navigation_kind({"kind": "doc_title", "role": "body"}) is None
    legacy = {"kind": "paragraph_title", "section_path": ["Book", "Chapter"], "text": "Chapter"}
    assert navigation_kind(legacy) == "heading"
    assert navigation_kind({**legacy, "text": "Chapter opening argument"}) is None
    assert navigation_kind({**legacy, "anchor": "p2:b3", "section": "p2:b1"}) is None
    assert navigation_kind({"role": "marginal"}) == "marginal"
    assert navigation_kind({"role": "navigation"}) == "heading"
    contents = {"kind": "list", "role": "body", "section_path": ["Book", "Table of contents."]}
    assert located_block(contents)["navigation"] == "heading"
    assert navigation_kind({**contents, "section_path": ["Book", "1. Methods"]}) is None
