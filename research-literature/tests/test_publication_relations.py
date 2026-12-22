"""Cross-project metadata is optional at runtime and checked against the native reading."""

import shutil

import numpy as np
import pytest

from research_literature.commands.empty_library import initialize
from research_literature.commands.import_wals import build_book
from research_literature.preparation.append_assets import append_book
from research_literature.reading.identity import sha256
from research_literature.search.knowledge_base import LiteratureKnowledgeBase
from tests.test_wals_import import csv_file, fixture_cldf


def source(tmp_path):
    cldf = fixture_cldf(tmp_path)
    csv_file(
        cldf / "parameters.csv",
        ["ID", "Name", "Chapter_ID"],
        [
            {"ID": "1A", "Name": "Inventory size", "Chapter_ID": "1"},
            {"ID": "1B", "Name": "Inventory grouping", "Chapter_ID": "1"},
        ],
    )
    raw = cldf / "docs/chapter_1.html"
    raw.write_text(
        raw.read_text()
        .replace("Inventory sizes", "Values of Map 1A.")
        .replace("</div>", "<p>(55) Test form: gel-miş.</p></div>")
        .replace("<figure>", "<h2>Map 1B: Inventory grouping</h2><figure>")
    )
    refs = {
        "source": "wals",
        "version": "edition-a",
        "inputs": {p.name: sha256(p) for p in cldf.glob("*.csv")},
        "chapters": [],
    }
    for ch, title, heads, path in [
        (
            "1",
            "Consonant Inventories",
            ["1. Introduction", "Map 1B: Inventory grouping"],
            "docs/chapter_1.html",
        ),
        ("s4", "Genealogical Language List", ["Families"], "docs/chapter_s4.md"),
    ]:
        sections = [
            dict(
                section_id=f"{ch}.{i}",
                heading_path=[name],
                scope="measurement" if i else "chapter",
                variable_ids=["1B"] if i else [],
                content_role="explanation",
            )
            for i, name in enumerate(heads)
        ]
        refs["chapters"].append(
            dict(
                chapter_id=ch,
                title=title,
                document_id=f"doc:{ch}",
                source_path=path,
                sha256=sha256(cldf / path),
                sections=sections,
                measurements=[
                    dict(
                        variable_id="1" + letter,
                        measurement_id="wals:variable:1" + letter,
                        name=name,
                    )
                    for letter, name in [("A", "Inventory size"), ("B", "Inventory grouping")]
                ]
                if ch == "1"
                else [],
            )
        )
    return cldf, refs


@pytest.fixture
def published(tmp_path):
    cldf, refs = source(tmp_path)
    original, imported, output = (tmp_path / k for k in ("empty", "worker", "out"))
    initialize(original)
    info = build_book(cldf, imported, expected_chapters=2, publication=refs)
    v = np.zeros((info["counts"]["prose_blocks"], 2560), dtype=np.float32)
    v[:, 0] = 1
    np.save(tmp_path / "in.npy", v)
    append_book(original, imported, tmp_path / "in.npy", output, "unit-test")
    shutil.rmtree(imported)
    shutil.rmtree(cldf)
    with LiteratureKnowledgeBase(output) as library:
        yield library


def test_native_links_use_source_scope_and_version(published):
    library = published
    a = library.measurement_source("wals", "1A", version="edition-a")
    b = library.measurement_source("wals", "1B")
    assert a["chapter"]["id"] == b["chapter"]["id"] == "1"
    assert a["unit_id"] != b["unit_id"] and a["kind"] == "table" and b["kind"] == "section"
    for key, link in [("1A", a), ("1B", b)]:
        result = library.reading_context(link["document_id"], link["unit_id"])
        publication = result["source"]["publication"]
        assert publication["variable_ids"] == [key]
        assert {m["variable_id"] for m in publication["measurements"]} == {"1A", "1B"}
        assert result["source"]["chapter"]["authors"] == "Ian Maddieson"
    assert library.measurement_source("wals", "1A", version="another-edition") is None
    assert library.measurement_source("wals", "1A", section_id="1.1") is None
    assert library.measurement_source("wals", "1A", section_id="1.0")["scope"] == "chapter"
    assert library.measurement_source("other", "1A") is None
    assert library.measurement_source("wals", "9A") is None


def test_chapter_paging_and_adjacent_content_do_not_cross_authors(published):
    did = published.measurement_source("wals", "1A")["document_id"]
    page = published.contents(did, chapter_id="s4", limit=1)
    assert page["next_offset"] == 1 and page["units"][0]["chapter"]["id"] == "s4"
    assert not page["source"]["publication"]["measurements"]
    hit = published.reading_context(did, page["units"][0]["id"])
    assert all(u["chapter"]["id"] == "s4" for u in hit["content"]["adjacent_blocks"])
    overview = published.contents(did, chapter_id="s4", view="overview")
    for entry in overview["entries"]:
        assert (
            published.contents(did, chapter_id="s4", offset=entry["offset"], limit=1)["units"][0][
                "id"
            ]
            == entry["unit_id"]
        )
    assert not published.contents(did, chapter_id="1", offset=200)["units"]
    with pytest.raises(KeyError):
        published.contents(did, chapter_id="17")


def test_publication_assignments_checked_before_installation(tmp_path):
    cldf, refs = source(tmp_path)
    refs["chapters"][0]["measurements"][0]["name"] = "different"
    with pytest.raises(ValueError, match="assignments"):
        build_book(cldf, tmp_path / "mismatch", expected_chapters=2, publication=refs)
    refs["inputs"]["parameters.csv"] = "0" * 64
    with pytest.raises(ValueError, match="snapshots"):
        build_book(cldf, tmp_path / "wrong-edition", expected_chapters=2, publication=refs)


def _no_encoder():
    pytest.fail("Address or title lookup started semantic inference")


@pytest.mark.parametrize(
    "query", ["WALS 1A", "wals:variable:1A", "https://wals.info/feature/1A", "Map 1A"]
)
def test_exact_lookup_resolves_the_original_map_even_without_dense_search(published, query):
    entry = published.measurement_source("wals", "1A")
    matches = published.hybrid(query, _no_encoder)
    assert matches[0]["ranking"]["match"] == "measurement"
    assert matches[0]["context"]["hit"]["id"] == entry["unit_id"]
    assert matches[0]["source"]["publication"]["variable_ids"] == ["1A"]
    assert all("1B" not in m["source"]["publication"]["variable_ids"] for m in matches)
    assert not published.hybrid(query, _no_encoder, chapter_id="s4")
    assert not published.hybrid(query, _no_encoder, work_ids=["different"])
    assert not published.hybrid("WALS 999Z", _no_encoder)


@pytest.mark.parametrize(
    "query,ch",
    [
        ("WALS chapter 1", "1"),
        ("WALS 第 1 章", "1"),
        ("Consonant Inventories", "1"),
        ("Ian Maddieson", "1"),
        ("Maddieson 2013", "1"),
        ("https://wals.info/chapter/s4", "s4"),
        ("Inventory grouping", "1"),
        ("Genealogical Language List", "s4"),
    ],
)
def test_chapter_addresses_titles_and_authors_are_offline(published, query, ch):
    matches = published.hybrid(query, _no_encoder, group_by="chapter")
    first = matches[0]
    assert first["source"]["chapter"]["id"] == ch
    assert first["group"]["chapter_id"] == ch
    catalogue = published.catalogue(query)
    top = catalogue[0]["matched_chapters"][0]
    assert top["chapter_id"] == ch
    assert (
        published.reading_context(first["source"]["document_id"], top["unit_id"])["source"][
            "chapter"
        ]["id"]
        == ch
    )


def test_open_question_is_not_silently_limited_to_a_map(published):
    calls = []

    def encoder():
        calls.append(1)
        return np.eye(1, 2560)[0]

    query = "How are the inventories of WALS 1A classified by families?"
    rows = published.hybrid(query, encoder, group_by="chapter")
    assert calls == [1]
    assert {item["group"]["chapter_id"] for item in rows} == {"1", "s4"}
    assert len(published.hybrid(query, encoder, group_by="work")) == 1
    assert len(published.hybrid(query, encoder, group_by="passage")) > 1
    hits = published.hybrid(query, encoder, chapter_id="s4")
    assert hits and all(r["source"]["chapter"]["id"] == "s4" for r in hits)
    with pytest.raises(ValueError, match="grouping"):
        published.hybrid(query, encoder, group_by="arbitrary")


def test_audit_reconstructs_field_values_and_locations(published):
    from research_literature.commands.verify_knowledge_base import verify

    report = verify(published.root)
    assert (
        report["indexed_fields"] > 0
        and report["chapter_prose_rows"] == report["indexed_prose_rows"]
    )
    assert report["publication_chapters"] == 2 and report["publication_measurements"] == 2


def test_literal_prose_does_not_expand_map_addresses_or_rank_book_titles(published):
    hits = published.lexical("IPA /tʃ/", literal=True, chapter_id="1")
    assert hits
    assert all("IPA /tʃ/" in hit["hit"]["text"] for hit in hits)
    assert hits[0]["ranking"] == {"match": "literal", "field": "passage", "exact": True}
    assert not published.lexical("IPA /tʃ/", literal=True, chapter_id="s4")
    assert not published.lexical("WALS 1B", literal=True)
    assert not published.lexical("IPA /Tʃ/", literal=True)
    packed = published.lexical("/tʃ/", literal=True, group_by="work")
    assert len(packed) == 1
    assert packed[0]["hit"]["chunk_id"] == hits[0]["hit"]["chunk_id"]


def test_literal_form_finds_numbered_examples_outside_prose(published):
    (result,) = published.lexical("-miş", literal=True)
    assert result["ranking"]["field"] == "example"
    assert result["hit"]["text"] == "(55) Test form: gel-miş."
    assert result["hit"]["unit_id"] == result["context"]["hit"]["id"]
    assert result["source"]["chapter"]["id"] == "1"
    assert not published.lexical("-mis", literal=True)
    assert not published.lexical("-miş", literal=True, work_ids=[])
    assert not published.lexical("-miş", literal=True, chapter_id="s4")
