import json
import sqlite3

from research_literature.commands.metadata_batch import main, validate_batch
from tests.fixtures.sources import fixture


def test_validation_and_cli_audit_leave_source_schema_and_metadata_unchanged(tmp_path):
    root = tmp_path / "literature"
    fixture(root)
    proposal = {
        "work_id": "work",
        "fields": {"title": "Confirmed bibliographic title"},
        "evidence": [
            {
                "url": "https://example.org/source",
                "fetched_at": "2026-09-26",
                "reason": "Exact publication match",
            }
        ],
        "status": "verified",
        "issues": [],
    }
    # Only SQLite is needed; parsed files, models and original PDFs are not accessed by validation.
    (root / "documents/source.pdf").unlink()
    result = validate_batch(root, "validation-only", [proposal])
    assert result["validated"] and not result["applied_to_source"]
    assert result["candidate_result"]["fields"] == 1
    with sqlite3.connect(root / "catalog.sqlite") as db:
        assert (
            db.execute("SELECT value FROM metadata WHERE key='schema_version'").fetchone()[0] == "4"
        )
        assert json.loads(db.execute("SELECT payload FROM works").fetchone()[0]) == {}
    output = tmp_path / "audit.json"
    main(["audit", str(root), "--output", str(output)])
    assert json.loads(output.read_text())["statuses"]["pending"] == 1
