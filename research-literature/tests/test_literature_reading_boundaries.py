"""Catalogue, located text and search remain independently usable."""

import json
import sqlite3

import pytest

from research_literature.reading.identity import sha256, text_hash
from research_literature.releases import SCHEMA, reading_path
from research_literature.search.knowledge_base import (
    LiteratureKnowledgeBase,
    catalog_content_sha256,
    material_metadata,
)

READING = {"reading_id": "a" * 64}
TEXT = reading_path(READING) / "content.sqlite"
VERSION = "releases/test/manifest.json"
CATALOG = "releases/test/catalog.sqlite"


@pytest.fixture
def installed(tmp_path):
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"A source PDF fixture")
    shard = tmp_path / TEXT
    shard.parent.mkdir(parents=True)
    (tmp_path / "releases/test").mkdir(parents=True)
    unit = {"id": "unit:1", "page": 1, "text": "Kinship observations", "block_ordinal": 0}
    with sqlite3.connect(shard) as db:
        db.execute("CREATE TABLE units(id TEXT,payload TEXT)")
        db.execute("INSERT INTO units VALUES (?,?)", (unit["id"], json.dumps(unit)))
    with sqlite3.connect(tmp_path / CATALOG) as db:
        db.executescript("""
            CREATE TABLE works(work_id TEXT,payload TEXT);
            CREATE TABLE work_selections(work_id TEXT,canonical_work_id TEXT,
                selected_document_id TEXT,status TEXT);
            CREATE TABLE work_classifications(work_id TEXT,priority TEXT,record TEXT);
            CREATE TABLE documents(document_id TEXT,work_id TEXT,sha256 TEXT,source_path TEXT,
                title TEXT,authors TEXT,year INTEGER,doi TEXT,venue TEXT,status TEXT);
            CREATE TABLE document_state(document_id TEXT,parse_status TEXT,hybrid_indexed INTEGER);
        """)
        for identity in ("paper", "metadata"):
            db.execute(
                "INSERT INTO works VALUES (?,?)", (identity, json.dumps({"title": identity}))
            )
            db.execute(
                "INSERT INTO work_selections VALUES (?,?,?,?)",
                (
                    identity,
                    identity,
                    "document" if identity == "paper" else None,
                    "active" if identity == "paper" else "bibliographic_only",
                ),
            )
        db.execute(
            "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                "document",
                "paper",
                sha256(pdf),
                pdf.name,
                "Paper",
                "[]",
                2025,
                None,
                None,
                "pending_parse",
            ),
        )
        db.execute("INSERT INTO document_state VALUES ('document','unparsed',0)")
    release = tmp_path / VERSION
    release.write_text(
        json.dumps(
            {
                "schema": SCHEMA,
                "status": "locked",
                "id": "test",
                "catalog_content_sha256": catalog_content_sha256(tmp_path / CATALOG),
                "readings": [
                    READING
                    | {
                        "document_id": "document",
                        "file_sha256": sha256(pdf),
                        "sqlite_sha256": sha256(shard),
                        "counts": {"prose_blocks": 1},
                    }
                ],
            }
        )
    )
    version = sha256(release)
    (tmp_path / "current.json").write_text(json.dumps({"release": VERSION, "sha256": version}))
    return tmp_path, version, unit


def test_text_and_material_available_without_parse_or_search_production_files(installed):
    root, version, unit = installed
    with LiteratureKnowledgeBase(root) as library:
        items = {x["work_id"]: x for x in library.catalogue()}
        assert items["paper"]["readable"] is True
        assert items["paper"]["file_available"] is True
        assert items["paper"]["keyword_searchable"] is False
        assert items["paper"]["semantic_searchable"] is False
        assert items["metadata"]["readable"] is False
        assert library.contents("document")["units"] == [unit]
        assert library.read("document", unit["id"], kind="units")["content"] == unit
        assert "index" not in library.__dict__
        with pytest.raises(FileNotFoundError, match="search index is not installed"):
            library.lexical("kinship")
        assert library.contents("document")["units"] == [unit]
    saved = material_metadata(root, "paper", version)
    assert saved["reading_id"] == READING["reading_id"] and saved["canonical_work_id"] == "paper"
    assert saved["file_available"] and saved["readable"]
    assert not saved["keyword_searchable"] and not saved["semantic_searchable"]
    assert material_metadata(root, "metadata", version)["readable"] is False


def test_catalogue_pages_report_registered_file_identity_without_exposing_paths(installed):
    root, _, _ = installed
    original = root / "paper.pdf"
    digest = sha256(original)
    with LiteratureKnowledgeBase(root) as library:
        rows = library.catalogue()
        assert rows == [
            library.catalogue_page(offset=i, limit=1)["items"][0] for i in range(len(rows))
        ]
        works = {row["work_id"]: row for row in rows}
        assert works["paper"]["file_sha256"] == digest
        assert works["paper"]["source_format"] == "pdf"
        assert "source_path" not in works["paper"] and "pdf_path" not in works["paper"]
        assert {"file_sha256", "source_format"}.isdisjoint(works["metadata"])
        original.unlink()
        paper, = library.catalogue(work_ids=["paper"])
        assert paper["file_available"] is False
        assert paper["file_sha256"] == digest and paper["source_format"] == "pdf"


def test_pdf_and_catalogue_remain_available_without_text(installed):
    root, version, _ = installed
    (root / TEXT).unlink()
    with LiteratureKnowledgeBase(root) as library:
        paper = library.catalogue(work_ids=["paper"])[0]
        assert paper["readable"] is False
        assert paper["file_available"] is True
        assert library.document_source("document")["pdf_path"] == str(root / "paper.pdf")
        with pytest.raises(FileNotFoundError, match="text is not installed"):
            library.contents("document")
    saved = material_metadata(root, "paper", version)
    assert saved["file_available"] and not saved["readable"]
    assert not saved["keyword_searchable"] and not saved["semantic_searchable"]


def test_catalogue_identifies_a_doi_without_collapsing_same_title_or_citing_works(installed):
    root, _, _ = installed
    title = "Language Contact"
    with sqlite3.connect(root / CATALOG) as db:
        db.execute(
            "UPDATE works SET payload=? WHERE work_id='paper'",
            (json.dumps({"title": title, "year": 2001, "doi": "10.1234/abc",
                          "edition": "first", "isbn": ["123"]}),),
        )
        db.execute(
            "UPDATE works SET payload=? WHERE work_id='metadata'",
            (json.dumps({
                "title": title, "year": 2009, "doi": "10.1234/abcd",
                "source_abstract": {"text": "Reconsiders Jones, 10.1234/abc."},
            }),),
        )
    release = json.loads((root / VERSION).read_text())
    release["catalog_content_sha256"] = catalog_content_sha256(root / CATALOG)
    (root / VERSION).write_text(json.dumps(release))
    (root / "current.json").write_text(
        json.dumps({"release": VERSION, "sha256": sha256(root / VERSION)})
    )
    with LiteratureKnowledgeBase(root) as library:
        source = library.contents("document")["source"]
        assert source["edition"] == "first" and source["isbn"] == ["123"]
        assert "volume" not in source
        matches = library.catalogue(title)
        assert {row["metadata"]["year"]: row["readable"] for row in matches} == {
            2001: True, 2009: False,
        }
        assert all(row["matched_by"] == ["title"] for row in matches)
        assert library.catalogue("Jones")[0]["matched_by"] == ["source_abstract"]
        for query in ("10.1234/ABC", "https://doi.org/10.1234%2Fabc", "DOI: 10.1234/abc"):
            hit, = library.catalogue(query)
            assert hit["work_id"] == "paper" and hit["matched_by"] == ["doi"]
            assert library.catalogue(query, work_ids=["metadata"]) == []
        assert library.catalogue("10.1234/ab") == []


def test_native_book_uses_same_reader_with_chapter_source(installed):
    root, _, unit = installed
    original = root / "book.html"
    original.write_text("<h1>Reference book</h1><p>Kinship observations</p>")
    chapter = {"id": "31", "title": "Gender systems", "anchor": "chapter-31"}
    unit["chapter"] = chapter
    unit.update(
        document_id="document",
        file_sha256=sha256(original),
        representation_sha256="native-text-fixture",
        text_sha256=text_hash(unit["text"]),
        bbox=None,
        anchor="chapter-31-p1",
        limitations=[],
        segments=[{"path": "p1", "start": 0, "end": len(unit["text"])}],
    )
    with sqlite3.connect(root / TEXT) as db:
        db.execute("UPDATE units SET payload=?", (json.dumps(unit),))
    with sqlite3.connect(root / CATALOG) as db:
        db.execute("UPDATE documents SET source_path=?,sha256=?", (original.name, sha256(original)))
    release_path = root / VERSION
    release = json.loads(release_path.read_text())
    release["catalog_content_sha256"] = catalog_content_sha256(root / CATALOG)
    release["readings"][0].update(file_sha256=sha256(original), sqlite_sha256=sha256(root / TEXT))
    release_path.write_text(json.dumps(release))
    (root / "current.json").write_text(
        json.dumps({"release": VERSION, "sha256": sha256(release_path)})
    )
    with LiteratureKnowledgeBase(root) as library:
        read = library.read("document", unit["id"], kind="units")
        assert read["source"]["source_format"] == "html"
        assert read["source"]["chapter"] == chapter
        assert read["source"]["location_kind"] == "chapter"
        assert read["source"]["source_path"] == str(original)
        assert "pdf_path" not in read["source"]
        listed = library.contents("document")["units"]
        assert listed == [read["content"]]
        assert "page" not in listed[0] and listed[0]["text"] == unit["text"]
        quote = library.quote("document", unit["id"], 0, 7, unit["text_sha256"])
        assert quote["text"] == "Kinship"
        assert quote["chapter"] == chapter
        assert "page" not in quote


def test_actual_missing_file_or_shard_overrides_old_status(installed):
    root, _, _ = installed
    (root / "paper.pdf").unlink()
    with LiteratureKnowledgeBase(root) as library:
        item = library.catalogue(work_ids=["paper"])[0]
        assert item["file_available"] is False
        assert item["readable"] is True
    (root / TEXT).unlink()
    with LiteratureKnowledgeBase(root) as library:
        assert library.catalogue(work_ids=["paper"])[0]["readable"] is False


def test_catalogue_distinguishes_keyword_and_semantic_installation(installed):
    root, _, _ = installed
    release_path = root / VERSION
    search = release_path.parent
    release = json.loads(release_path.read_text())
    release["search"] = {"profile": "stub"}
    release_path.write_text(json.dumps(release))
    (root / "current.json").write_text(
        json.dumps(
            {
                "release": VERSION,
                "sha256": sha256(release_path),
            }
        )
    )
    # Availability reports installation; opening the capability validates its contents.
    (search / "search.sqlite").touch()
    with LiteratureKnowledgeBase(root) as library:
        item = library.catalogue(work_ids=["paper"])[0]
        assert item["readable"] and item["keyword_searchable"]
        assert not item["semantic_searchable"]
        assert "index" not in library.__dict__
    (search / "vectors.npy").touch()
    with LiteratureKnowledgeBase(root) as library:
        assert library.catalogue(work_ids=["paper"])[0]["semantic_searchable"]
        assert "index" not in library.__dict__


def test_missing_assets_are_distinct_from_changed_sources(installed):
    root, _, _ = installed
    (root / TEXT).write_bytes(b"changed text")
    with (
        LiteratureKnowledgeBase(root) as library,
        pytest.raises(ValueError, match="chunk shard changed"),
    ):
        library.contents("document")
    with sqlite3.connect(root / CATALOG) as db:
        db.execute("UPDATE works SET payload=?", (json.dumps({"title": "changed"}),))
    with pytest.raises(ValueError, match="catalogue changed"):
        LiteratureKnowledgeBase(root)


def test_unselected_document_cannot_be_opened_as_current_source(installed):
    from research_literature.errors import LiteratureDocumentNotFound

    root, _, _ = installed
    with (
        LiteratureKnowledgeBase(root) as library,
        pytest.raises(LiteratureDocumentNotFound, match="not selected"),
    ):
        library.document_source("other-document")


def test_catalogue_paging_reads_only_requested_file_states_and_reuses_order(installed, monkeypatch):
    from research_literature.search.catalogue import catalogue_keys

    root, _, _ = installed
    calls = []
    original = LiteratureKnowledgeBase.availability

    def counted(library, did, **options):
        calls.append(did)
        return original(library, did, **options)

    monkeypatch.setattr(LiteratureKnowledgeBase, "availability", counted)
    with LiteratureKnowledgeBase(root) as library:
        assert not library.catalogue("title")
        assert not library.hybrid("test", None, work_ids=["metadata"], trace=(trace := {}))
        assert trace == {"channels": [], "status": "no_selected_text"}
        page = library.catalogue_page(query="a", limit=1)
        assert page["total"] == 2 and page["items"][0]["work_id"] == "metadata"
        hits = catalogue_keys.cache_info().hits
    with LiteratureKnowledgeBase(root) as library:
        page = library.catalogue_page(query="a", limit=1, offset=1)
        assert page["total"] == 2 and page["items"][0]["work_id"] == "paper"
        assert calls == [None, "document"]
        assert catalogue_keys.cache_info().hits == hits + 1
        assert library.holdings()["availability_counts"]["readable"] == 1
        assert library.holdings()["work_count"] == 2


def test_selected_coverage_uses_installed_paths_without_claiming_verification(installed):
    from research_literature.catalog.source_store import SourceStore, build_lexical

    root, _, _ = installed
    store = SourceStore(root)
    coverage = store.coverage()
    assert coverage["readable_documents"] == 1
    assert not coverage["hybrid_artifacts_present"] and coverage["lexical_documents"] == 0
    assert not coverage["index_verified"] and not coverage["hybrid_runtime_checked"]
    with pytest.raises(ValueError, match="selected release"):
        store.lexical("kinship")
    with pytest.raises(ValueError, match="published library"):
        build_lexical(root)
    assert not (root / "search").exists()
