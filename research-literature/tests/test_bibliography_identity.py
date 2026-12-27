"""Cross-work DOI conflicts are review signals, with explicit version decisions preserved."""

import json
import sqlite3

from research_literature.catalog.bibliography import (
    apply_batch,
    audit,
    doi_conflicts,
    initialize_bibliography,
)
from research_literature.commands.metadata_batch import validate_batch
from tests.fixtures.sources import fixture


def test_doi_audit_preserves_review_and_respects_confirmed_versions(tmp_path):
    fixture(tmp_path)
    initialize_bibliography(tmp_path)
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        db.executemany(
            "INSERT INTO works VALUES (?,?)",
            [
                ("supplement", json.dumps({"doi": "https://doi.org/10.1234/A%2FB"})),
                ("version", json.dumps({"doi": "DOI: 10.1234/A/B"})),
                ("other", json.dumps({"doi": "Cites 10.1234/A/B"})),
            ],
        )
    apply_batch(
        tmp_path,
        "verified",
        [
            {
                "work_id": "work",
                "fields": {"doi": "10.1234/a/b"},
                "evidence": {
                    "url": "https://example.org/paper",
                    "fetched_at": "2026-12-01",
                    "reason": "Publisher record",
                },
            }
        ],
    )
    ids = ["supplement", "version", "work"]
    assert audit(tmp_path)["doi_conflicts"] == [
        {"doi": "10.1234/a/b", "work_ids": ids, "canonical_work_ids": ids}
    ]
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        db.execute("CREATE TABLE work_selections(work_id TEXT PRIMARY KEY, canonical_work_id TEXT)")
        db.execute("INSERT INTO work_selections VALUES ('version', 'work')")
    before = (tmp_path / "catalog.sqlite").read_bytes()
    result = audit(tmp_path)
    assert (tmp_path / "catalog.sqlite").read_bytes() == before
    assert result["doi_conflicts"] == [
        {"doi": "10.1234/a/b", "work_ids": ids, "canonical_work_ids": ["supplement", "work"]}
    ]
    records = {row["work_id"]: row for row in result["records"]}
    assert records["work"]["status"] == "verified"
    assert all("doi_conflict" in records[key]["issues"] for key in ids)
    assert "doi_conflict" not in records["other"]["issues"]
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        db.execute("UPDATE works SET payload='{}' WHERE work_id='supplement'")
    result = audit(tmp_path)
    assert result["doi_conflicts"] == []
    assert all("doi_conflict" not in row["issues"] for row in result["records"])


def test_conflict_checks_the_doi_on_the_copy_even_when_work_metadata_is_missing():
    with sqlite3.connect(":memory:") as db:
        db.executescript("""
            CREATE TABLE works(work_id TEXT, payload TEXT);
            INSERT INTO works VALUES ('paper', '{"doi":"10.1234/ARTICLE"}'), ('appendix', '{}');
            CREATE TABLE documents(work_id TEXT, doi TEXT);
            INSERT INTO documents VALUES ('paper', '10.1234/article'), ('paper', '10.1234/ARTICLE');
        """)
        assert doi_conflicts(db) == []
        db.execute("INSERT INTO documents VALUES ('appendix', 'doi: 10.1234/Article')")
        assert doi_conflicts(db) == [
            {
                "doi": "10.1234/article",
                "work_ids": ["appendix", "paper"],
                "canonical_work_ids": ["appendix", "paper"],
            }
        ]


def test_preview_reports_a_new_collision_before_apply(tmp_path):
    fixture(tmp_path)
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        db.execute("INSERT INTO works VALUES ('other', ?)", (json.dumps({"doi": "10.9999/id"}),))
    proposed = {
        "work_id": "work",
        "fields": {"doi": "10.9999/ID"},
        "evidence": {
            "url": "https://example.org/candidate",
            "fetched_at": "2026-12-01",
            "reason": "Candidate identifier",
        },
    }
    preview = validate_batch(tmp_path, "candidate", [proposed])
    assert not preview["applied_to_source"]
    assert preview["doi_conflicts"][0]["work_ids"] == ["other", "work"]
    assert not audit(tmp_path)["doi_conflicts"]
