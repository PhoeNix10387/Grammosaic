"""Explicit, reversible bibliographic maintenance; readers never migrate or query providers."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from urllib.parse import unquote, urlsplit

from research_literature.catalog.source_store import encoded, identity
from research_literature.releases import catalog_path

FIELDS = frozenset(
    {
        "title",
        "authors",
        "editors",
        "year",
        "published_date",
        "venue",
        "publisher",
        "volume",
        "issue",
        "pages",
        "article_number",
        "doi",
        "isbn",
        "issn",
        "resource_type",
        "bibliographic_url",
        "source_abstract",
        "author_keywords",
        "provider_subjects",
        "language",
    }
)
STATUSES = frozenset({"verified", "partial", "not_found", "conflict", "failed", "pending"})
DDL = (
    "CREATE TABLE metadata_batches (batch_id TEXT PRIMARY KEY, proposal_hash TEXT NOT NULL, "
    "status TEXT NOT NULL, created_at TEXT NOT NULL, applied_at TEXT NOT NULL, "
    "rolled_back_at TEXT, snapshots TEXT NOT NULL)",
    "CREATE TABLE metadata_changes (batch_id TEXT NOT NULL REFERENCES metadata_batches, "
    "work_id TEXT NOT NULL REFERENCES works, field TEXT NOT NULL, before_json TEXT NOT NULL, "
    "after_json TEXT NOT NULL, evidence_json TEXT NOT NULL, "
    "PRIMARY KEY(batch_id,work_id,field))",
    "CREATE TABLE metadata_review (work_id TEXT PRIMARY KEY REFERENCES works, "
    "status TEXT NOT NULL, issues_json TEXT NOT NULL, evidence_json TEXT NOT NULL, "
    "batch_id TEXT NOT NULL REFERENCES metadata_batches, checked_at TEXT NOT NULL)",
)


def _now():
    return datetime.now(UTC).isoformat()


def doi(value):
    """Normalize explicit identifiers and resolver URLs, never a DOI mentioned in prose."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.match(r"^https?://(?:dx\.)?doi\.org/", value, re.I):
        value = unquote(urlsplit(value).path[1:])
    value = re.sub(r"^doi:\s*", "", value, flags=re.I).lower()
    return value if re.fullmatch(r"10\.\d{4,9}/\S+", value) else None


@contextmanager
def _connect(root, *, write=False):
    path = catalog_path(root, write=write).as_uri()
    db = sqlite3.connect(path + ("?mode=rw" if write else "?mode=ro"), uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        if write:
            db.commit()
    except BaseException:
        if write:
            db.rollback()
        raise
    finally:
        db.close()


def initialize_bibliography(root):
    """Atomically upgrade schema 4 to 5; a repeated call validates installation."""
    with _connect(root, write=True) as db:
        version = db.execute("SELECT value FROM metadata WHERE key='schema_version'").fetchone()
        if version and version[0] in {"5", "6", "7"}:
            for name in ("metadata_batches", "metadata_changes", "metadata_review"):
                db.execute(f"SELECT 1 FROM {name} LIMIT 0")
            return {"schema_version": int(version[0]), "changed": False}
        if not version or version[0] != "4":
            raise ValueError("Bibliography migration requires source schema 4")
        for statement in DDL:
            db.execute(statement)
        db.execute("UPDATE metadata SET value='5' WHERE key='schema_version'")
    return {"schema_version": 5, "changed": True}


def _evidence(proposal, field=None, db=None):
    evidence = proposal.get("evidence", [])
    if isinstance(evidence, dict) and "url" not in evidence and "kind" not in evidence:
        evidence = evidence.get(field, evidence.get("default", []))
    if isinstance(evidence, dict):
        evidence = [evidence]
    if not isinstance(evidence, list):
        raise ValueError("Evidence must be a list or a field-keyed mapping")
    for item in evidence:
        if isinstance(item, dict) and item.get("kind") == "local-pdf":
            pages = item.get("pages")
            if (
                not item.get("checked_at")
                or not item.get("reason")
                or not (
                    isinstance(pages, list)
                    and pages
                    and all(type(page) is int and page > 0 for page in pages)
                    and len(set(pages)) == len(pages)
                )
            ):
                raise ValueError("Local evidence requires checked_at, reason and physical pages")
            row = (
                db.execute(
                    "SELECT work_id,sha256 FROM documents WHERE document_id=?",
                    (item.get("document_id"),),
                ).fetchone()
                if db is not None
                else None
            )
            if not row or row[0] != proposal["work_id"] or row[1] != item.get("sha256"):
                raise ValueError("Local evidence document ownership/hash mismatch")
            continue
        if not isinstance(item, dict) or not all(
            item.get(k) for k in ("url", "fetched_at", "reason")
        ):
            raise ValueError("Evidence requires source url, fetched_at and matching reason")
        if not isinstance(item["url"], str) or not item["url"].startswith(("https://", "http://")):
            raise ValueError("Evidence must identify a public source URL")
    return evidence


def _document_snapshot(db, work_id):
    return [
        dict(row)
        for row in db.execute(
            "SELECT * FROM documents WHERE work_id=? ORDER BY document_id", (work_id,)
        )
    ]


def _review_snapshot(db, work_id):
    row = db.execute("SELECT * FROM metadata_review WHERE work_id=?", (work_id,)).fetchone()
    return dict(row) if row else None


def _check_fields(fields):
    if not isinstance(fields, dict):
        raise ValueError("Bibliography fields must be a mapping")
    if set(fields) - FIELDS:
        raise ValueError(f"Unsupported bibliography fields: {set(fields) - FIELDS}")
    for name in ("authors", "editors", "author_keywords", "provider_subjects"):
        if name in fields and not isinstance(fields[name], list):
            raise ValueError(f"{name} must be a list")
    if "source_abstract" in fields:
        abstract = fields["source_abstract"]
        if not isinstance(abstract, dict) or not isinstance(abstract.get("text"), str):
            raise ValueError("Source abstract requires a text-bearing source object")
        if not abstract["text"].strip():
            raise ValueError("Source abstract text must be nonempty")
        url = abstract.get("source_url")
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            raise ValueError("Source abstract requires a public source_url")
    if "title" in fields and (not isinstance(fields["title"], str) or not fields["title"].strip()):
        raise ValueError("Title must be nonempty")
    if (
        "year" in fields
        and fields["year"] is not None
        and (isinstance(fields["year"], bool) or not isinstance(fields["year"], int))
    ):
        raise ValueError("Year must be an integer or null")


def apply_batch(root, batch_id, proposals):
    """Apply confirmed facts with evidence; ambiguous candidates must use empty fields.

    Proposals: work_id, fields, evidence, status, issues; optional expected_fields protects
    against a stale audit. No document/version identities or frozen source bytes are updated.
    """
    if not batch_id or not isinstance(proposals, list):
        raise ValueError("Batch ID and a proposal list are required")
    digest = identity(proposals)
    with _connect(root, write=True) as db:
        existing = db.execute(
            "SELECT * FROM metadata_batches WHERE batch_id=?", (batch_id,)
        ).fetchone()
        if existing:
            if existing["proposal_hash"] != digest or existing["status"] != "applied":
                raise ValueError("Batch ID already exists with different content or rollback state")
            return {"batch_id": batch_id, "changed": False, "works": len(proposals)}
        stamp = _now()
        db.execute(
            "INSERT INTO metadata_batches VALUES (?,?,?,?,?,?,?)",
            (
                batch_id,
                digest,
                "applied",
                stamp,
                stamp,
                None,
                "[]",
            ),
        )
        snapshots, seen, count = [], set(), 0
        for proposal in proposals:
            work_id = proposal["work_id"]
            if work_id in seen:
                raise ValueError("Each work must occur once per batch")
            seen.add(work_id)
            fields = proposal.get("fields", {})
            _check_fields(fields)
            removed = proposal.get("remove_fields", [])
            if (
                not isinstance(removed, list)
                or any(not isinstance(k, str) for k in removed)
                or len(set(removed)) != len(removed)
                or set(removed) - FIELDS
                or set(removed) & set(fields)
                or "title" in removed
            ):
                raise ValueError("Invalid bibliography field removal")
            status = proposal.get("status", "verified")
            if status not in STATUSES:
                raise ValueError("Unknown metadata review status")
            if status in {"conflict", "failed", "not_found", "pending"} and (fields or removed):
                raise ValueError("Unconfirmed review statuses cannot change bibliographic facts")
            row = db.execute("SELECT payload FROM works WHERE work_id=?", (work_id,)).fetchone()
            if not row:
                raise ValueError(f"Unknown work: {work_id}")
            before = json.loads(row[0])
            for key, value in proposal.get("expected_fields", {}).items():
                if before.get(key) != value:
                    raise ValueError(f"Stale proposal for {work_id}: {key}")
            after = {k: v for k, v in {**before, **fields}.items() if k not in removed}
            docs_before = _document_snapshot(db, work_id)
            review_before = _review_snapshot(db, work_id)
            for key in [*fields, *removed]:
                if (key not in before and key not in after) or (
                    key in before and key in after and before[key] == after[key]
                ):
                    continue
                evidence = _evidence(proposal, key, db)
                if not evidence:
                    raise ValueError(f"Changed field requires evidence: {work_id}/{key}")
                db.execute(
                    "INSERT INTO metadata_changes VALUES (?,?,?,?,?,?)",
                    (
                        batch_id,
                        work_id,
                        key,
                        encoded({"present": key in before, "value": before.get(key)}),
                        encoded({"present": key in after, "value": after.get(key)}),
                        encoded(evidence),
                    ),
                )
                count += 1
            db.execute("UPDATE works SET payload=? WHERE work_id=?", (encoded(after), work_id))
            if after != before:
                for document in docs_before:
                    # The shared catalogue mirrors display fields only. Original parser bundles,
                    # file versions and passage identities stay frozen.
                    metadata = json.loads(document["metadata_json"])
                    metadata["bibliography"] = {k: after[k] for k in FIELDS if k in after}
                    values = {
                        k: (None if k in removed else after.get(k, document[k]))
                        for k in ("title", "year", "doi", "venue")
                    }
                    authors = (
                        []
                        if "authors" in removed
                        else after.get("authors", json.loads(document["authors"]))
                    )
                    db.execute(
                        "UPDATE documents SET title=?,authors=?,year=?,doi=?,venue=?,"
                        "metadata_json=?,updated_at=? WHERE document_id=?",
                        (
                            values["title"],
                            encoded(authors),
                            values["year"],
                            values["doi"],
                            values["venue"],
                            encoded(metadata),
                            stamp,
                            document["document_id"],
                        ),
                    )
            review = (
                work_id,
                status,
                encoded(proposal.get("issues", [])),
                encoded(proposal.get("evidence", [])),
                batch_id,
                stamp,
            )
            db.execute("INSERT OR REPLACE INTO metadata_review VALUES (?,?,?,?,?,?)", review)
            snapshots.append(
                {
                    "work_id": work_id,
                    "before": before,
                    "after": after,
                    "documents_before": docs_before,
                    "documents_after": _document_snapshot(db, work_id),
                    "review_before": review_before,
                    "review_after": _review_snapshot(db, work_id),
                }
            )
        db.execute(
            "UPDATE metadata_batches SET snapshots=? WHERE batch_id=?",
            (encoded(snapshots), batch_id),
        )
    return {"batch_id": batch_id, "changed": True, "works": len(proposals), "fields": count}


def rollback_batch(root, batch_id):
    """Restore exact previous state, refusing to overwrite any subsequent modification."""
    with _connect(root, write=True) as db:
        batch = db.execute(
            "SELECT * FROM metadata_batches WHERE batch_id=?", (batch_id,)
        ).fetchone()
        if not batch:
            raise ValueError("Unknown batch")
        if batch["status"] == "rolled_back":
            return {"batch_id": batch_id, "changed": False}
        snapshots = json.loads(batch["snapshots"])
        for snapshot in snapshots:
            work_id = snapshot["work_id"]
            current = db.execute("SELECT payload FROM works WHERE work_id=?", (work_id,)).fetchone()
            if (
                not current
                or json.loads(current[0]) != snapshot["after"]
                or (
                    _document_snapshot(db, work_id) != snapshot["documents_after"]
                    or _review_snapshot(db, work_id) != snapshot["review_after"]
                )
            ):
                raise ValueError(f"Cannot roll back over subsequent changes: {work_id}")
        for snapshot in snapshots:
            work_id = snapshot["work_id"]
            db.execute(
                "UPDATE works SET payload=? WHERE work_id=?", (encoded(snapshot["before"]), work_id)
            )
            for document in snapshot["documents_before"]:
                columns = [k for k in document if k != "document_id"]
                assignments = ",".join(f"{name}=?" for name in columns)
                db.execute(
                    f"UPDATE documents SET {assignments} WHERE document_id=?",
                    (*(document[k] for k in columns), document["document_id"]),
                )
            db.execute("DELETE FROM metadata_review WHERE work_id=?", (work_id,))
            if snapshot["review_before"]:
                previous = snapshot["review_before"]
                db.execute(
                    "INSERT INTO metadata_review VALUES (?,?,?,?,?,?)",
                    tuple(
                        previous[k]
                        for k in (
                            "work_id",
                            "status",
                            "issues_json",
                            "evidence_json",
                            "batch_id",
                            "checked_at",
                        )
                    ),
                )
        db.execute(
            "UPDATE metadata_batches SET status='rolled_back',rolled_back_at=? WHERE batch_id=?",
            (_now(), batch_id),
        )
    return {"batch_id": batch_id, "changed": True, "works": len(snapshots)}


def doi_conflicts(db: sqlite3.Connection) -> list[dict]:
    """A version decision can group several records. A shared DOI cannot make that decision."""
    columns = {row[1] for row in db.execute("PRAGMA table_info(work_selections)")}
    canonical = (
        dict(db.execute("SELECT work_id,canonical_work_id FROM work_selections"))
        if "canonical_work_id" in columns
        else {}
    )
    # Check both catalogue claims and the fields displayed on individual copies.
    query = "SELECT work_id,json_extract(payload,'$.doi') FROM works"
    if any(row[1] == "doi" for row in db.execute("PRAGMA table_info(documents)")):
        query += " UNION ALL SELECT work_id,doi FROM documents WHERE doi IS NOT NULL"
    groups = {}
    for work_id, raw in db.execute(query):
        if code := doi(raw):
            groups.setdefault(code, set()).add(work_id)
    conflicts = []
    for code, group in sorted(groups.items()):
        works = {canonical.get(key) or key for key in group}
        if len(works) > 1:
            conflicts.append(
                {"doi": code, "work_ids": sorted(group), "canonical_work_ids": sorted(works)}
            )
    return conflicts


def audit(root):
    """Read-only catalogue audit, also usable before the explicit schema upgrade."""
    with _connect(root) as db:
        installed = bool(
            db.execute("SELECT 1 FROM sqlite_master WHERE name='metadata_review'").fetchone()
        )
        reviews = (
            {row["work_id"]: dict(row) for row in db.execute("SELECT * FROM metadata_review")}
            if installed
            else {}
        )
        conflicts = doi_conflicts(db)
        affected = {work_id for item in conflicts for work_id in item["work_ids"]}
        results = []
        for row in db.execute("SELECT * FROM works ORDER BY work_id"):
            payload = json.loads(row["payload"])
            title = payload.get("title", "") or ""
            gaps = [
                name
                for name in ("title", "authors", "year", "venue", "resource_type")
                if not payload.get(name)
            ]
            issues = []
            if row["work_id"] in affected:
                issues.append("doi_conflict")
            if "\ufffd" in title or any(ord(char) < 32 for char in title):
                issues.append("damaged_title")
            if title.lower().endswith(".pdf") or title.startswith(("/", "file:")):
                issues.append("filename_title")
            if any("et al" in str(author).lower() for author in payload.get("authors", [])):
                issues.append("incomplete_authors")
            review = reviews.get(row["work_id"])
            results.append(
                {
                    "work_id": row["work_id"],
                    "metadata": payload,
                    "missing": gaps,
                    "issues": issues,
                    "review": review,
                    "status": review["status"] if review else "pending",
                }
            )
        counts = {status: sum(row["status"] == status for row in results) for status in STATUSES}
        documents = db.execute("SELECT count(*) FROM documents").fetchone()[0]
    return {
        "works": len(results),
        "documents": documents,
        "statuses": counts,
        "doi_conflicts": conflicts,
        "records": results,
    }
