import json
import sqlite3

from research_literature.catalog.bibliography import apply_batch
from research_literature.catalog.source_store import SourceStore
from research_literature.commands.manage import project_snapshot
from tests.fixtures.sources import fixture


def test_portable_export_retains_metadata_and_canonical_identity_without_writing(tmp_path):
    fixture(tmp_path)
    payload = {
        "id": "REF-001",
        "title": "Sampling",
        "citation": "Author. Sampling.",
        "reading": "Inspect observation units.",
        "files": [{"document_id": "doc", "version_note": "Existing copy"}],
    }
    stored = json.dumps(payload)
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        db.execute("INSERT INTO aliases VALUES (?,?,?)", ("project:REF-001", "work", stored))
        db.execute(
            "INSERT INTO metadata VALUES (?,?)", ("project_catalog_meta", '{"edition":"fixture"}')
        )
    apply_batch(
        tmp_path,
        "edition-review",
        [
            {
                "work_id": "work",
                "fields": {"edition": "Second"},
                "status": "verified",
                "evidence": [
                    {
                        "url": "https://publisher.example/second",
                        "fetched_at": "2026-09-26",
                        "reason": "Edition statement",
                    }
                ],
            }
        ],
    )
    store = SourceStore(tmp_path)
    exported = project_snapshot(tmp_path)
    assert exported["edition"] == "fixture"
    assert exported["records"] == [
        {
            **payload,
            "alias": "project:REF-001",
            "work_id": "work",
            "source": {"work_id": "work"},
            "handbook_citation": payload["citation"],
            "edition": "Second",
            "bibliography": {"edition": "Second"},
        }
    ]
    assert exported == store.export_references()
    with store.connect() as db:
        assert db.execute("SELECT payload FROM aliases").fetchone()[0] == stored
