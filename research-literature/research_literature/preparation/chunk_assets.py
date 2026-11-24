"""Per-document immutable chunk assets; no retrieval index or catalogue mutation."""

import json
import sqlite3

from research_literature.preparation.chunking import validate_document
from research_literature.preparation.prose_blocks import is_prose
from research_literature.reading.text import digest


def write_shard(path, document, units, blocks):
    if path.exists():
        raise FileExistsError(path)
    # Persist the same source order used by the reader: physical/HTML page,
    # then native block ordinal. Stable sorting preserves ties, never hash IDs.
    units = sorted(
        units,
        key=lambda unit: (unit["page"], unit.get("block_ordinal", 0), unit.get("block_index", 0)),
    )
    validate_document(units, blocks)
    by_id = {u["id"]: u for u in units}
    for b in blocks:
        if b["searchable"]:
            assert all(is_prose(by_id[s["unit_id"]]) for s in b["spans"])
            assert b["search_text"] == b["semantic_text"] == b["rerank_text"] == b["source_text"]
        else:
            assert not b["search_text"] and not b["semantic_text"] and not b["rerank_text"]
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE documents(id TEXT PRIMARY KEY,payload TEXT NOT NULL);
            CREATE TABLE units(id TEXT PRIMARY KEY,document_id TEXT NOT NULL,payload TEXT NOT NULL);
            CREATE TABLE parents(id TEXT PRIMARY KEY,document_id,variant,payload);
            CREATE TABLE chunks(id TEXT PRIMARY KEY,document_id,variant,role,payload TEXT NOT NULL);
            CREATE INDEX units_document ON units(document_id);
            CREATE INDEX chunks_document ON chunks(document_id,variant);
        """)
        doc_id = document["asset"]["document_id"]
        encode = lambda value: json.dumps(value, ensure_ascii=False)  # noqa: E731
        db.execute("INSERT INTO documents VALUES (?,?)", (doc_id, encode(document)))
        db.executemany(
            "INSERT INTO units VALUES (?,?,?)", ((u["id"], doc_id, encode(u)) for u in units)
        )
        db.executemany(
            "INSERT INTO chunks VALUES (?,?,?,?,?)",
            ((b["id"], doc_id, b["variant"], b["role"], encode(b)) for b in blocks),
        )
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Chunk shard integrity failure")
    return {
        "source_units": len(units),
        "prose_blocks": sum(b["searchable"] for b in blocks),
        "context_blocks": sum(not b["searchable"] for b in blocks),
        "overlap_spans": sum("overlap_end" in s for b in blocks for s in b["spans"]),
    }


def verify_shard(path, document_id, plan_id):
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Chunk shard integrity failure")
        doc = json.loads(
            db.execute("SELECT payload FROM documents WHERE id=?", (document_id,)).fetchone()[0]
        )
        if doc["plan_id"] != plan_id:
            raise ValueError("Shard belongs to another plan")
        units = [json.loads(r[0]) for r in db.execute("SELECT payload FROM units")]
        blocks = [json.loads(r[0]) for r in db.execute("SELECT payload FROM chunks")]
        validate_document(units, blocks)
        if any(digest(u["text"]) != u["text_sha256"] for u in units):
            raise ValueError("Source-unit text changed")
        if db.execute("SELECT count(*) FROM sqlite_master WHERE name='probe_fts'").fetchone()[0]:
            raise ValueError("Full chunk preparation must not build search indexes")
    return True
