import json
import sqlite3

import pytest

from research_literature.catalog.bibliography import (
    apply_batch,
    audit,
    rollback_batch,
)
from research_literature.catalog.source_store import SourceStore
from research_literature.commands.empty_library import initialize
from tests.fixtures.sources import fixture

EVIDENCE = [
    {
        "url": "https://doi.org/10.1/example",
        "fetched_at": "2026-09-26",
        "reason": "Matching title and authors in official publication record",
    }
]


def proposal(**fields):
    return {
        "work_id": "work",
        "fields": fields,
        "evidence": EVIDENCE,
        "status": "verified",
        "issues": [],
    }


def snapshot(root):
    with sqlite3.connect(root / "catalog.sqlite") as db:
        return {
            table: db.execute(f"SELECT * FROM {table}").fetchall()
            for table in (
                "works",
                "documents",
                "representations",
                "source_passages",
                "document_state",
            )
        }


def test_empty_publication_is_ready_for_audit_and_rejects_direct_edits(tmp_path):
    root = tmp_path / "published"
    initialize(root)
    catalog = root / "releases/empty/catalog.sqlite"
    before = catalog.read_bytes()
    assert audit(root)["works"] == 0
    with pytest.raises(ValueError, match="Stage catalogue"):
        apply_batch(root, "batch", [proposal(title="Updated")])
    assert catalog.read_bytes() == before


def test_read_only_audit(tmp_path):
    fixture(tmp_path)
    catalog = tmp_path / "catalog.sqlite"
    before = catalog.read_bytes()
    assert audit(tmp_path)["statuses"]["pending"] == 1
    assert catalog.read_bytes() == before


@pytest.mark.parametrize("version", ["4", "5", "6", "8"])
def test_unsupported_catalogue_is_never_upgraded(tmp_path, version):
    fixture(tmp_path)
    catalog = tmp_path / "catalog.sqlite"
    with sqlite3.connect(catalog) as db:
        db.execute("UPDATE metadata SET value=? WHERE key='schema_version'", (version,))
    before = catalog.read_bytes()
    with pytest.raises(ValueError, match="schema 7"):
        audit(tmp_path)
    with pytest.raises(ValueError, match="schema 7"):
        apply_batch(tmp_path, "batch", [proposal(title="Updated")])
    assert catalog.read_bytes() == before


def test_batch_evidence_identity_preservation_and_exact_rollback(tmp_path):
    fixture(tmp_path)
    before = snapshot(tmp_path)
    ref = SourceStore(tmp_path).reference("old-parent")
    update = proposal(
        title="Correct title",
        authors=["First", "Second"],
        year=2020,
        source_abstract={"text": "Publisher supplied text", "source_url": EVIDENCE[0]["url"]},
        provider_subjects=["Published subject"],
    )
    result = apply_batch(tmp_path, "one", [update])
    assert result["fields"] == 5
    assert not apply_batch(tmp_path, "one", [update])["changed"]
    after = snapshot(tmp_path)
    for table in (
        "representations",
        "source_passages",
        "document_state",
    ):
        assert before[table] == after[table]
    assert SourceStore(tmp_path).validate(ref)["position"]
    assert audit(tmp_path)["statuses"]["verified"] == 1
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        title, authors = db.execute("SELECT title,authors FROM documents").fetchone()
        assert title == "Correct title"
        assert json.loads(authors) == ["First", "Second"]
        assert db.execute("SELECT count(*) FROM work_topics").fetchone()[0] == 0
        assert db.execute("SELECT evidence_json FROM metadata_changes LIMIT 1").fetchone()[0]
    assert rollback_batch(tmp_path, "one")["changed"]
    assert snapshot(tmp_path) == before
    assert not rollback_batch(tmp_path, "one")["changed"]


def test_transaction_rolls_back_if_any_proposal_is_invalid(tmp_path):
    fixture(tmp_path)
    before = snapshot(tmp_path)
    bad = {**proposal(title="Unsupported"), "work_id": "unknown"}
    with pytest.raises(ValueError, match="Unknown work"):
        apply_batch(tmp_path, "bad", [proposal(title="Valid"), bad])
    assert snapshot(tmp_path) == before
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        assert db.execute("SELECT count(*) FROM metadata_batches").fetchone()[0] == 0
    with pytest.raises(ValueError, match="evidence"):
        apply_batch(tmp_path, "bad", [{**proposal(title="Valid"), "evidence": []}])


def test_conflicts_stale_proposals_and_batch_id_reuse_are_rejected(tmp_path):
    fixture(tmp_path)
    with pytest.raises(ValueError, match="Unconfirmed"):
        apply_batch(tmp_path, "conflict", [{**proposal(title="Wrong"), "status": "conflict"}])
    with pytest.raises(ValueError, match="Stale"):
        apply_batch(
            tmp_path,
            "stale",
            [{**proposal(title="Wrong"), "expected_fields": {"title": "Old expectation"}}],
        )
    apply_batch(tmp_path, "one", [proposal(title="First title")])
    with pytest.raises(ValueError, match="different content"):
        apply_batch(tmp_path, "one", [proposal(title="Second title")])
    apply_batch(tmp_path, "two", [proposal(title="Second title")])
    with pytest.raises(ValueError, match="subsequent"):
        rollback_batch(tmp_path, "one")
    rollback_batch(tmp_path, "two")
    rollback_batch(tmp_path, "one")


def test_unresolved_records_keep_original_values_and_state(tmp_path):
    fixture(tmp_path)
    original = snapshot(tmp_path)
    apply_batch(
        tmp_path,
        "review",
        [
            {
                "work_id": "work",
                "fields": {},
                "evidence": [],
                "status": "not_found",
                "issues": ["No reliable match"],
            }
        ],
    )
    assert snapshot(tmp_path) == original
    assert audit(tmp_path)["statuses"]["not_found"] == 1
    rollback_batch(tmp_path, "review")
    assert audit(tmp_path)["statuses"]["pending"] == 1


def test_field_evidence_map_and_source_abstract_keep_provider_rights(tmp_path):
    fixture(tmp_path)
    abstract = {
        "text": "Public provider abstract",
        "source_url": EVIDENCE[0]["url"],
        "provider": "Crossref",
        "licenses": [{"URL": "https://example.org/license"}],
        "rights": "As supplied",
    }
    item = proposal(
        source_abstract=abstract,
        author_keywords=["Sampling"],
        published_date="2020-01-01",
        bibliographic_url=EVIDENCE[0]["url"],
    )
    item["evidence"] = {"default": EVIDENCE[0], "source_abstract": EVIDENCE}
    assert apply_batch(tmp_path, "sources", [item])["fields"] == 4
    assert audit(tmp_path)["records"][0]["metadata"]["source_abstract"] == abstract


def test_source_abstract_requires_source_and_legacy_spellings_are_rejected(tmp_path):
    fixture(tmp_path)
    for fields in (
        {"abstract": "Wrong field"},
        {"version": "File version"},
        {"source_abstract": "Unattributed text"},
        {"source_abstract": {"text": "Missing source"}},
    ):
        with pytest.raises(ValueError):
            apply_batch(tmp_path, "invalid", [proposal(**fields)])
    assert audit(tmp_path)["records"][0]["metadata"] == {}


def test_physical_evidence_and_wrong_work_fields_can_be_withdrawn(tmp_path):
    fixture(tmp_path)
    apply_batch(
        tmp_path,
        "seed",
        [
            proposal(
                doi="10.1/wrong",
                source_abstract={"text": "Wrong work", "source_url": EVIDENCE[0]["url"]},
            )
        ],
    )
    before = snapshot(tmp_path)
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        did, digest = db.execute("SELECT document_id,sha256 FROM documents").fetchone()
    evidence = {
        "kind": "local-pdf",
        "document_id": did,
        "sha256": digest,
        "pages": [1],
        "checked_at": "2026-09-26",
        "reason": "Physical title identifies another work",
    }
    change = {
        **proposal(title="Physical title"),
        "remove_fields": ["doi", "source_abstract"],
        "evidence": evidence,
    }
    assert apply_batch(tmp_path, "physical", [change])["fields"] == 3
    after = snapshot(tmp_path)
    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        work = json.loads(db.execute("SELECT payload FROM works").fetchone()[0])
        assert "doi" not in work and "source_abstract" not in work
        assert db.execute("SELECT doi FROM documents").fetchone()[0] is None
        assert (
            json.loads(
                db.execute(
                    "SELECT after_json FROM metadata_changes "
                    "WHERE batch_id='physical' AND field='doi'"
                ).fetchone()[0]
            )["present"]
            is False
        )
    for table in (
        "representations",
        "source_passages",
        "document_state",
    ):
        assert before[table] == after[table]
    rollback_batch(tmp_path, "physical")
    assert snapshot(tmp_path) == before
    for invalid in (
        {**evidence, "sha256": "wrong"},
        {**evidence, "document_id": "other"},
        {**evidence, "pages": [0]},
    ):
        with pytest.raises(ValueError):
            apply_batch(tmp_path, "invalid", [{**change, "evidence": invalid}])
        assert snapshot(tmp_path) == before
    with pytest.raises(ValueError):
        apply_batch(tmp_path, "invalid", [{**change, "status": "conflict"}])
