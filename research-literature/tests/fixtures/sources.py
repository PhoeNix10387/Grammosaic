"""Synthetic PDF and source catalogue for literature contract tests."""

import hashlib
import json
import sqlite3

import pymupdf

from research_literature.catalog.source_store import initialize_sources, register_representation


def fixture(root):
    root.mkdir(exist_ok=True)
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((40, 40), "Sampling preserves the observation unit.")
    path = root / "documents/source.pdf"
    path.parent.mkdir()
    pdf.save(path)
    pdf.close()

    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    doc = {
        "sha256": digest,
        "document_id": "doc",
        "work_id": "work",
        "canonical_document_id": "doc",
        "status": "indexed",
        "title": "Sampling",
        "authors": ["Author"],
        "source_path": "documents/source.pdf",
        "metadata": {},
    }
    bundle = {
        "parents": [
            {
                "id": "old-parent",
                "document_id": "doc",
                "work_id": "work",
                "text": "Sampling preserves the observation unit.",
                "start_page": 1,
                "end_page": 1,
                "section_path": [],
            }
        ]
    }
    with sqlite3.connect(root / "catalog.sqlite") as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(
            """
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO metadata VALUES ('schema_version', '4');
            CREATE TABLE documents (
                sha256 TEXT PRIMARY KEY, document_id TEXT NOT NULL UNIQUE,
                work_id TEXT NOT NULL, canonical_document_id TEXT NOT NULL,
                status TEXT NOT NULL, title TEXT NOT NULL, authors TEXT NOT NULL,
                year INTEGER, doi TEXT, venue TEXT, document_type TEXT NOT NULL,
                page_count INTEGER, source_path TEXT NOT NULL, parsed_path TEXT,
                metadata_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            """
        )
        db.execute(
            "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                digest,
                "doc",
                "work",
                "doc",
                "indexed",
                "Sampling",
                json.dumps(["Author"]),
                None,
                None,
                None,
                "pdf",
                1,
                doc["source_path"],
                None,
                "{}",
                "2026-01-01",
                "2026-01-01",
            ),
        )
        initialize_sources(db)
        db.execute("INSERT INTO works VALUES (?,?)", ("work", "{}"))
        rep = register_representation(db, doc, bundle, "parsed/source.json", "test-v1")
        db.execute(
            "INSERT INTO document_state VALUES (?,?,?,?,?,?,?)",
            ("doc", 1, "complete", 1, 0, rep, "unreviewed"),
        )
    return doc, bundle
