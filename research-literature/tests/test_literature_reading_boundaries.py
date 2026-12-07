"""Catalogue, located text and search remain independently usable."""

import json
import sqlite3

import pytest

from research_literature.reading.identity import sha256, text_hash
from research_literature.search.knowledge_base import (
    LiteratureKnowledgeBase,
    catalog_content_sha256,
    material_metadata,
)


@pytest.fixture
def installed(tmp_path):
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"A source PDF fixture")
    shard = tmp_path / "text.sqlite"
    unit = {"id": "unit:1", "page": 1, "text": "Kinship observations", "block_ordinal": 0}
    with sqlite3.connect(shard) as db:
        db.execute("CREATE TABLE units(id TEXT,payload TEXT)")
        db.execute("INSERT INTO units VALUES (?,?)", (unit["id"], json.dumps(unit)))
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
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
    chunks = tmp_path / "chunks.json"
    chunks.write_text(
        json.dumps(
            {
                "documents": [
                    {
                        "document_id": "document",
                        "file_sha256": sha256(pdf),
                        "relative_path": shard.name,
                        "sqlite_sha256": sha256(shard),
                        "counts": {"prose_blocks": 1},
                    }
                ]
            }
        )
    )
    release = tmp_path / "release.json"
    release.write_text(
        json.dumps(
            {
                "schema": "literature-knowledge-base-v1",
                "status": "locked",
                "catalog_content_sha256": catalog_content_sha256(tmp_path / "catalog.sqlite"),
                "chunks": {"manifest": chunks.name, "sha256": sha256(chunks)},
                "search": {"manifest": "search/manifest.json", "sha256": "missing-index"},
                "parsed": {"manifest": "absent-parse.json", "sha256": "missing-parse"},
                "embeddings": {"manifest": "absent-embedding.json", "sha256": "missing-embedding"},
            }
        )
    )
    version = sha256(release)
    (tmp_path / "current.json").write_text(json.dumps({"release": release.name, "sha256": version}))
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
    assert material_metadata(root, "paper", version)["readable"] is True
    assert material_metadata(root, "metadata", version)["readable"] is False


def test_pdf_and_catalogue_remain_available_without_text(installed):
    root, version, _ = installed
    (root / "chunks.json").unlink()
    with LiteratureKnowledgeBase(root) as library:
        paper = library.catalogue(work_ids=["paper"])[0]
        assert paper["readable"] is False
        assert paper["file_available"] is True
        assert library.document_source("document")["pdf_path"] == str(root / "paper.pdf")
        with pytest.raises(FileNotFoundError, match="text is not installed"):
            library.contents("document")
    assert material_metadata(root, "paper", version)["readable"] is False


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
    with sqlite3.connect(root / "text.sqlite") as db:
        db.execute("UPDATE units SET payload=?", (json.dumps(unit),))
    chunks_path = root / "chunks.json"
    chunks = json.loads(chunks_path.read_text())
    chunks["documents"][0].update(
        file_sha256=sha256(original), sqlite_sha256=sha256(root / "text.sqlite")
    )
    chunks_path.write_text(json.dumps(chunks))
    with sqlite3.connect(root / "catalog.sqlite") as db:
        db.execute("UPDATE documents SET source_path=?,sha256=?", (original.name, sha256(original)))
    release_path = root / "release.json"
    release = json.loads(release_path.read_text())
    release["catalog_content_sha256"] = catalog_content_sha256(root / "catalog.sqlite")
    release["chunks"]["sha256"] = sha256(chunks_path)
    release_path.write_text(json.dumps(release))
    (root / "current.json").write_text(
        json.dumps({"release": release_path.name, "sha256": sha256(release_path)})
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
    (root / "text.sqlite").unlink()
    with LiteratureKnowledgeBase(root) as library:
        assert library.catalogue(work_ids=["paper"])[0]["readable"] is False


def test_catalogue_distinguishes_keyword_and_semantic_installation(installed):
    root, _, _ = installed
    search = root / "search"
    search.mkdir()
    release_path = root / "release.json"
    release = json.loads(release_path.read_text())
    manifest = search / "manifest.json"
    manifest.write_text(json.dumps({"chunk_manifest_sha256": release["chunks"]["sha256"]}))
    release["search"] = {"manifest": "search/manifest.json", "sha256": sha256(manifest)}
    release_path.write_text(json.dumps(release))
    (root / "current.json").write_text(
        json.dumps(
            {
                "release": release_path.name,
                "sha256": sha256(release_path),
            }
        )
    )
    # Availability reports installation; opening the capability validates its contents.
    (search / "index.sqlite").touch()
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
    (root / "text.sqlite").write_bytes(b"changed text")
    with (
        LiteratureKnowledgeBase(root) as library,
        pytest.raises(ValueError, match="chunk shard changed"),
    ):
        library.contents("document")
    with sqlite3.connect(root / "catalog.sqlite") as db:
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
