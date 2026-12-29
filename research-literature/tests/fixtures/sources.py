"""Synthetic PDF and source catalogue for literature contract tests."""

import hashlib
import json
import sqlite3

import pymupdf

from research_literature.catalog.source_store import register_representation
from research_literature.commands.empty_library import create_catalog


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
        create_catalog(db)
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
        db.execute("INSERT INTO works VALUES (?,?)", ("work", "{}"))
        db.execute("INSERT INTO version_selection_batches VALUES ('selection','{}','{}')")
        db.execute("INSERT INTO work_selections VALUES ('work','work','doc','active','selection')")
        rep = register_representation(db, doc, bundle, "parsed/source.json", "test-v1")
        db.execute(
            "INSERT INTO document_state VALUES (?,?,?,?,?,?,?)",
            ("doc", 1, "complete", 1, 0, rep, "unreviewed"),
        )
    return doc, bundle
