"""Explicit catalogue curation: work classifications and file-level parsing eligibility."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from research_literature.catalog.bibliography import _connect
from research_literature.catalog.source_store import encoded, identity

VERSION = "0.4.1"
CATEGORIES = {
    "linguistic-concepts",
    "social-environmental-context",
    "cross-domain-relationships",
    "data-resources",
    "sampling-data-preparation",
    "statistical-analysis",
    "retrieval-knowledge",
    "agents-collaboration",
    "visual-analysis-interaction",
}
PRIORITIES = {"P1", "P2", "P3", "U"}
DDL = (
    "CREATE TABLE curation_batches (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, "
    "created_at TEXT NOT NULL, payload TEXT NOT NULL)",
    "CREATE TABLE work_classifications (work_id TEXT PRIMARY KEY REFERENCES works, "
    "batch_id TEXT NOT NULL REFERENCES curation_batches, priority TEXT NOT NULL "
    "CHECK(priority IN ('P1','P2','P3','U')), record TEXT NOT NULL)",
    "CREATE TABLE work_classification_categories (work_id TEXT NOT NULL REFERENCES "
    "work_classifications ON DELETE CASCADE, category TEXT NOT NULL, "
    "PRIMARY KEY(work_id,category))",
    "CREATE INDEX classification_category ON work_classification_categories(category,work_id)",
    "CREATE INDEX classification_priority ON work_classifications(priority,work_id)",
    "CREATE TABLE document_parsing_plans (document_id TEXT PRIMARY KEY "
    "REFERENCES documents(document_id), "
    "batch_id TEXT NOT NULL REFERENCES curation_batches, file_sha256 TEXT NOT NULL, "
    "eligibility TEXT NOT NULL CHECK(eligibility IN ('eligible','hold')), recommended_tier TEXT "
    "NOT NULL CHECK(recommended_tier IN ('standard','advanced')), payload TEXT NOT NULL)",
)


def parsing_plan(row, priority, policy):
    """Eligibility concerns the physical file, not classification or historical search policy."""
    screen = row["screening"]
    holds, cautions = [], []
    if not screen.get("readable"):
        holds.append("unreadable_or_encrypted")
    elif not screen.get("text_pages"):
        holds.append("no_substantive_native_text")
    if row["parse_status"] == "pending_ocr":
        holds.append("requires_ocr")
    if row["document_id"] in policy.get("known_document_issues", {}):
        holds.append("known_native_font_corruption")
    if screen.get("image_only_pages"):
        cautions.append("image_pages_require_output_review")
    if priority == "U":
        cautions.append("classification_unresolved_not_parsing_block")
    if not row["search_allowed"]:
        cautions.append("search_exclusion_preserved_independently")
    if screen.get("pages", 0) > 489:
        cautions.append("long_document_monitor_during_execution")
    return {
        "document_id": row["document_id"],
        "work_id": row["work_id"],
        "file_sha256": row["sha256"],
        "eligibility": "hold" if holds else "eligible",
        "hold_reasons": holds,
        "cautions": cautions,
        "recommended_tier": "advanced" if priority == "P1" else "standard",
        "tier_status": "fixed_by_user",
        "automatic_tier_upgrade": False,
        "selection_status": "suppressed" if row.get("status") == "suppressed" else "active",
        "execution_status": "suppressed"
        if row.get("status") == "suppressed"
        else ("hold" if holds else "queued"),
        "priority": priority,
        "screening": screen,
        "search_allowed": bool(row["search_allowed"]),
        "parse_mode": "txt",
        "ocr_fallback": False,
    }


def _initialize(db):
    version = db.execute("SELECT value FROM metadata WHERE key='schema_version'").fetchone()[0]
    if version in {"6", "7"}:
        for table in (
            "curation_batches",
            "work_classifications",
            "work_classification_categories",
            "document_parsing_plans",
        ):
            db.execute(f"SELECT 1 FROM {table} LIMIT 0")
        return
    if version != "5":
        raise ValueError("Curation requires bibliography schema 5 or curation schema 6/7")
    for statement in DDL:
        db.execute(statement)
    db.execute("UPDATE metadata SET value='6' WHERE key='schema_version'")


def apply_curation(
    root, batch_id, classifications, documents, policy, provenance, *, expected_batch=None
):
    """Validate a complete release, then migrate/publish atomically. No PDF or index processing."""
    records = classifications["records"]
    by_id = {r["work_id"]: r for r in records}
    if len(by_id) != len(records):
        raise ValueError("Duplicate work IDs")
    for r in records:
        if r.get("standard_version") != VERSION or r.get("priority") not in PRIORITIES:
            raise ValueError("Unknown classification version or priority")
        cats = r.get("categories")
        if not isinstance(cats, list) or len(cats) != len(set(cats)) or not set(cats) <= CATEGORIES:
            raise ValueError("Unknown or duplicate category")
        if not r.get("reason", "").strip() or not isinstance(r.get("basis"), list):
            raise ValueError("Classification reason and evidence required")
    payload = {
        "classifications": classifications,
        "documents": documents,
        "policy": policy,
        "provenance": provenance,
    }
    fingerprint = identity(payload)
    with _connect(root, write=True) as db:
        works = {r[0] for r in db.execute("SELECT work_id FROM works")}
        if set(by_id) != works:
            raise ValueError("Classification must cover every current work exactly")
        physical = {
            r[0]: (r[1], r[2])
            for r in db.execute("SELECT document_id,work_id,sha256 FROM documents")
        }
        if len(documents) != len(physical) or {r["document_id"] for r in documents} != set(
            physical
        ):
            raise ValueError("Screening must cover every current file exactly")
        states = {
            r[0]: (r[1], bool(r[2]))
            for r in db.execute(
                "SELECT document_id,parse_status,search_allowed FROM document_state"
            )
        }
        for row in documents:
            if physical[row["document_id"]] != (row["work_id"], row["sha256"]):
                raise ValueError("Stale file identity")
            if states[row["document_id"]] != (row["parse_status"], bool(row["search_allowed"])):
                raise ValueError("Stale document state")
        _initialize(db)
        current = db.execute(
            "SELECT value FROM metadata WHERE key='active_curation_batch'"
        ).fetchone()
        previous = current[0] if current else None
        existing = db.execute(
            "SELECT fingerprint FROM curation_batches WHERE id=?", (batch_id,)
        ).fetchone()
        if existing and existing[0] != fingerprint:
            raise ValueError("Batch ID already binds different inputs")
        if previous == batch_id:
            return {
                "batch_id": batch_id,
                "changed": False,
                "works": len(records),
                "documents": len(documents),
            }
        if previous != expected_batch:
            raise ValueError("Current curation changed; provide its expected batch ID")
        if not existing:
            db.execute(
                "INSERT INTO curation_batches VALUES (?,?,?,?)",
                (batch_id, fingerprint, datetime.now(UTC).isoformat(), encoded(payload)),
            )
        db.execute("DELETE FROM work_classification_categories")
        db.execute("DELETE FROM work_classifications")
        db.execute("DELETE FROM document_parsing_plans")
        for r in records:
            db.execute(
                "INSERT INTO work_classifications VALUES (?,?,?,?)",
                (r["work_id"], batch_id, r["priority"], encoded(r)),
            )
            db.executemany(
                "INSERT INTO work_classification_categories VALUES (?,?)",
                [(r["work_id"], c) for c in r["categories"]],
            )
        selected_ids = None
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='work_selections'").fetchone():
            selected_ids = {
                r[0]
                for r in db.execute(
                    "SELECT selected_document_id FROM work_selections WHERE status='active'"
                )
            }
        for row in documents:
            plan = parsing_plan(row, by_id[row["work_id"]]["priority"], policy)
            if selected_ids is not None:
                selected = row["document_id"] in selected_ids
                plan["selection_status"] = "active" if selected else "suppressed"
                plan["execution_status"] = (
                    ("hold" if plan["eligibility"] == "hold" else "queued")
                    if selected
                    else "suppressed"
                )
            db.execute(
                "INSERT INTO document_parsing_plans "
                "(document_id,batch_id,file_sha256,eligibility,"
                "recommended_tier,payload) VALUES (?,?,?,?,?,?)",
                (
                    row["document_id"],
                    batch_id,
                    row["sha256"],
                    plan["eligibility"],
                    plan["recommended_tier"],
                    encoded(plan),
                ),
            )
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='work_selections'").fetchone():
            db.execute(
                "UPDATE document_parsing_plans SET selection_status=CASE WHEN "
                "EXISTS(SELECT 1 FROM work_selections w WHERE w.selected_document_id="
                "document_parsing_plans.document_id AND w.status='active') "
                "THEN 'active' ELSE 'suppressed' END"
            )
        for key, value in {
            "active_curation_batch": batch_id,
        }.items():
            db.execute(
                "INSERT INTO metadata VALUES (?,?) ON CONFLICT(key) "
                "DO UPDATE SET value=excluded.value",
                (key, value),
            )
    return {
        "batch_id": batch_id,
        "changed": True,
        "works": len(records),
        "documents": len(documents),
    }


def classifications(root, *, category=None, priority=None, work_id=None):
    """Read/filter current catalogue assignments; old catalogues return no assignments."""
    if category is not None and category not in CATEGORIES:
        raise ValueError("Unknown category")
    if priority is not None and priority not in PRIORITIES:
        raise ValueError("Unknown priority")
    with _connect(root) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='work_classifications'"
        ).fetchone():
            return []
        rows = db.execute(
            "SELECT w.record,w.batch_id FROM work_classifications w WHERE "
            "(? IS NULL OR w.priority=?) AND (? IS NULL OR w.work_id=?) AND "
            "(? IS NULL OR EXISTS (SELECT 1 FROM work_classification_categories c "
            "WHERE c.work_id=w.work_id AND c.category=?)) ORDER BY w.work_id",
            (priority, priority, work_id, work_id, category, category),
        )
        return [json.loads(r[0]) | {"catalogue_batch_id": r[1]} for r in rows]


def parsing_plans(root, *, include_suppressed=False):
    with _connect(root) as db:
        rows = [
            json.loads(r[0])
            for r in db.execute("SELECT payload FROM document_parsing_plans ORDER BY document_id")
        ]
        return [
            r for r in rows if include_suppressed or r.get("selection_status", "active") == "active"
        ]
