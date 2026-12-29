"""Cross-project metadata is optional at runtime and checked against the native reading."""

import shutil

import numpy as np
import pytest

from research_literature.catalog.concordance import Concordance
from research_literature.commands.empty_library import initialize
from research_literature.commands.import_wals import build_book
from research_literature.preparation.append_assets import append_book
from research_literature.reading.chunks import navigation_kind, unit_source
from research_literature.reading.identity import sha256
from research_literature.search.knowledge_base import LiteratureKnowledgeBase
from tests.fixtures.book_embeddings import embedded_book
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


@pytest.fixture(scope="module")
def published_root(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("published")
    cldf, refs = source(tmp_path)
    original, imported, output = (tmp_path / k for k in ("empty", "worker", "out"))
    initialize(original)
    build_book(cldf, imported, expected_chapters=2, publication=refs)
    embeddings = embedded_book(imported, tmp_path / "embeddings")
    append_book(original, imported, embeddings, output, "unit-test")
    shutil.rmtree(imported)
    shutil.rmtree(cldf)
    return output


@pytest.fixture
def published(published_root):
    with LiteratureKnowledgeBase(published_root) as library:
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


def test_source_scope_follows_exact_unit_on_page_quote_search_and_reopen(published):
    link = published.measurement_source("wals", "1A")
    did, uid = link["document_id"], link["unit_id"]
    direct = published.read(did, uid, kind="units")
    unit, source = direct["content"], direct["source"]
    assert link["reading_id"] == source["reading_id"]
    assert source["publication"]["variable_ids"] == ["1A"]
    assert unit["publication"] == {
        "database": "wals",
        "version": "edition-a",
        "scope": "measurement",
        "variable_ids": ["1A"],
    }
    quote = published.quote(did, uid, 2, 7, unit["text_sha256"])
    assert quote["source"] == source and quote["publication"] == unit["publication"]
    assert quote["unit_id"] == uid and quote["text"] == unit["text"][2:7]
    assert published.concordance.related(did, quote) == source["publication"]
    page = published.contents(did, chapter_id="1")
    assert page["source"]["publication"]["variable_ids"] == []
    selected = next(row for row in page["units"] if row["id"] == uid)
    assert selected == unit
    assert unit_source(page["source"], selected) == source
    assert "chapter_measurements" not in page
    whole = published.contents(did)
    assert set(whole["chapter_measurements"]) == {"1", "s4"}
    assert "chapter" not in whole["source"]
    for row in whole["units"]:
        assert "measurements" not in row["publication"]
        expected = published.read(did, row["id"], kind="units")
        assert row == expected["content"]
        resolved = unit_source(
            whole["source"], row, chapter_measurements=whole["chapter_measurements"]
        )
        assert resolved == expected["source"]
    result = published.lexical("WALS 1A")[0]
    assert result["source"] == source
    assert result["context"] == published.reading_context(did, uid)["content"]
    assert result["context"]["hit"] == unit
    assert navigation_kind(result["hit"]) is None and result["hit"]["kind"] == "table"
    assert result["hit"]["publication"] == unit["publication"]
    for neighbor in result["context"]["adjacent_blocks"]:
        assert (
            unit_source(source, neighbor)
            == published.read(did, neighbor["id"], kind="units")["source"]
        )
    prose = published.lexical("IPA /tʃ/", literal=True)[0]
    related = next(row for row in prose["context"]["related_units"] if row["id"] == uid)
    assert unit_source(prose["source"], related) == source
    assert prose["source"]["publication"]["scope"] == "chapter"


def test_individual_maps_in_a_shared_section_keep_their_own_scope():
    variables = [f"90{letter}" for letter in "BCDEFG"]
    chapter = {
        "source": "wals",
        "version": "fixture",
        "sections": [
            dict(unit_id="title", section_key="shared", scope="group", variable_ids=variables),
            *(dict(unit_id=v, scope="measurement", variable_ids=[v]) for v in variables),
        ],
    }
    group = Concordance.scope(chapter, {"id": "paragraph", "section": "shared"})
    assert group["scope"] == "group" and group["variable_ids"] == variables
    for key in ("90B", "90C"):
        for identity in ({"id": key}, {"unit_id": key}, {"spans": [{"unit_id": key}]}):
            location = {**identity, "section": "shared"}
            scope = Concordance.scope(chapter, location)
            assert scope["scope"] == "measurement" and scope["variable_ids"] == [key]


def test_book_and_opening_chapter_share_an_address_but_not_an_attribution(published):
    title = "The World Atlas of Language Structures Online"
    book = published.lexical(title)[0]
    chapter = published.lexical("WALS chapter 1")[0]
    opening = book["context"]["hit"]
    assert book["hit"]["unit_id"] == opening["id"] == chapter["hit"]["unit_id"]
    assert book["hit"]["text"] == title == book["source"]["title"]
    assert opening["text"] == "Consonant Inventories"
    assert book["hit"]["navigation"] == opening["navigation"] == "work"
    assert "chapter" not in book["source"] and "publication" not in book["source"]
    assert unit_source(chapter["source"], opening) == book["source"]
    assert chapter["source"]["chapter"]["id"] == "1"
    assert chapter["hit"]["navigation"] == chapter["context"]["hit"]["navigation"] == "chapter"
    did = book["source"]["document_id"]
    assert published.reading_context(did, opening["id"])["source"] == chapter["source"]
    assert published.read(did, opening["id"], kind="units")["content"]["navigation"] == "chapter"
    heading = published.lexical("WALS 1B")[0]
    assert heading["hit"]["navigation"] == heading["context"]["hit"]["navigation"] == "heading"
    section = heading["context"]["hit"]
    quote = published.quote(did, section["id"], 0, 3, section["text_sha256"])
    assert quote["navigation"] == "heading"
    assert quote["source"] == heading["source"]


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


@pytest.mark.parametrize(
    "query, kind, key",
    [
        ("WALS第81章", "chapter", "81"),
        ("WALS81章", "chapter", "81"),
        ("WALS第 ８１ 章", "chapter", "81"),
        ("https://www.wals.info/chapter/81#2", "chapter", "81"),
        ("https://wals.info/feature/81B#2/18.0/149.0", "measurement", "81B"),
    ],
)
def test_standalone_wals_addresses_ignore_only_the_fragment(query, kind, key):
    from research_literature.search.structure import source_address

    assert source_address(query) == (kind, "wals", key)
    for other in (
        query + " 是什么意思？",
        "https://elsewhere.info/feature/81B#2",
        "https://wals.info/chapter/81B#2",
        "https://wals.info/feature/81#2",
    ):
        assert source_address(other) is None


def test_addresses_and_ambiguous_lookups_expose_the_channels_used(published):
    trace = {}
    calls = []

    def encoder():
        calls.append(1)
        return np.eye(1, 2560)[0]

    for query in ("WALS第1章", "https://wals.info/feature/1A#2/18.0/149.0"):
        assert published.hybrid(query, encoder, trace=trace, force_semantic=True)
        assert trace == {"channels": ["address"], "status": "matches"}
    assert not published.hybrid("WALS 999Z", encoder, trace=trace)
    assert trace == {"channels": ["address"], "status": "no_matches"}
    assert published.hybrid("Consonant Inventories", encoder, trace=trace)
    assert trace["semantic_skipped"] == "bibliographic_match"
    assert not calls
    assert published.hybrid("Consonant Inventories", encoder, trace=trace, force_semantic=True)
    assert trace == {"channels": ["fields", "lexical", "semantic"], "status": "matches"}
    assert published.hybrid("Maddieson", encoder, trace=trace)
    assert trace["channels"] == ["fields", "lexical", "semantic"]
    assert len(calls) == 2
    assert not published.lexical("WALS第1章", literal=True, trace=trace)
    assert trace == {"channels": ["literal"], "status": "no_matches"}
    assert not published.hybrid("test", encoder, trace=trace, work_ids=[])
    assert trace == {"channels": [], "status": "not_run"}


def test_cached_chapter_matches_are_independent_of_page_mutations(published):
    page = published.catalogue_page("WALS第1章")
    page["items"][0]["matched_chapters"].clear()
    assert published.catalogue_page("WALS第1章")["items"][0]["matched_chapters"]


@pytest.mark.parametrize("field,value", [("pages", [999]), ("section_path", ["Other section"])])
def test_same_text_in_wrong_index_location_is_rejected(published, monkeypatch, field, value):
    original = published.index.get

    def misplaced(ordinal):
        return {**original(ordinal), field: value}

    monkeypatch.setattr(published.index, "get", misplaced)
    with pytest.raises(ValueError, match="Search hit and source chunk differ"):
        published.lexical("IPA /tʃ/", literal=True)


def test_indexed_chapter_and_work_must_match_opened_source(published):
    from research_literature.search.retrieval import materialize

    passage = next(published.index.literal_matches("IPA /tʃ/"))
    with pytest.raises(ValueError, match="another chapter"):
        materialize(published, {**passage, "chapter_id": "s4"})
    book = published.lexical("The World Atlas of Language Structures Online")[0]
    with pytest.raises(ValueError, match="another work"):
        materialize(
            published,
            {
                **book["hit"],
                "work_id": "other",
                "chapter_id": None,
                "ranking": book["ranking"],
            },
        )
