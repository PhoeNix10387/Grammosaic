"""Offline construction of a source-bound vector and lexical index."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np

from research_literature.reading.identity import check_block, sha256, text_hash
from research_literature.search.index import _readonly
from research_literature.search.postings import check_postings, probe_postings
from research_literature.search.profile import PROFILE


def _validate_inputs(library: Path, plan_dir: Path, embeddings: Path) -> tuple[dict, dict]:
    raw = (plan_dir / "plan.json").read_bytes()
    plan_hash = hashlib.sha256(raw).hexdigest()
    if plan_hash != (plan_dir / "plan.sha256").read_text().strip():
        raise ValueError("Embedding plan checksum changed")
    plan = json.loads(raw)
    if plan["status"] != "prepared_not_started" or plan["profile"] != PROFILE:
        raise ValueError("Embedding plan/profile mismatch")
    if sha256(plan_dir / "rows.sqlite") != plan["rows_sha256"]:
        raise ValueError("Frozen row map changed")
    chunks = Path(plan["chunk_root"])
    if sha256(chunks / "manifest.json") != plan["chunk_manifest_sha256"]:
        raise ValueError("Chunk release changed")
    manifest_path = embeddings / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    if (
        manifest["status"] != "complete_not_selected"
        or manifest["profile"] != PROFILE["id"]
        or manifest["plan_sha256"] != plan_hash
        or len(manifest["documents"]) != len(plan["documents"])
    ):
        raise ValueError("Completed embeddings do not match the frozen plan")
    for left, right in zip(manifest["documents"], plan["documents"], strict=True):
        if any(
            left[k] != right[k] for k in ("document_id", "file_sha256", "row_start", "row_count")
        ):
            raise ValueError("Embedding document order differs from frozen plan")
    if library.resolve() != chunks.parents[2].resolve():
        # chunks = library/chunks/releases/name
        raise ValueError("Chunk release belongs to another literature root")
    return plan, manifest


def _schema(db: sqlite3.Connection) -> None:
    db.executescript("""
        PRAGMA journal_mode=OFF;
        PRAGMA synchronous=OFF;
        PRAGMA temp_store=FILE;
        CREATE TABLE passages(
            ordinal INTEGER PRIMARY KEY, chunk_id TEXT NOT NULL UNIQUE,
            document_id TEXT NOT NULL, work_id TEXT NOT NULL,
            file_sha256 TEXT NOT NULL, shard_path TEXT NOT NULL,
            text_sha256 TEXT NOT NULL, pages_json TEXT NOT NULL,
            section_json TEXT NOT NULL, text TEXT NOT NULL
        );
        CREATE INDEX passages_document ON passages(document_id);
        CREATE INDEX passages_work ON passages(work_id);
        CREATE VIRTUAL TABLE fts_words USING fts5(
            text, content='passages', content_rowid='ordinal',
            tokenize='unicode61 remove_diacritics 2'
        );
        CREATE VIRTUAL TABLE fts_trigrams USING fts5(
            text, content='passages', content_rowid='ordinal', tokenize='trigram'
        );
    """)


def _rows_for_document(plan_dir: Path, rec: dict) -> list[tuple]:
    with _readonly(plan_dir / "rows.sqlite") as db:
        rows = list(
            db.execute(
                "SELECT ordinal,chunk_id,text_sha256 FROM rows WHERE ordinal>=? AND ordinal<? "
                "ORDER BY ordinal",
                (rec["row_start"], rec["row_start"] + rec["row_count"]),
            )
        )
    if len(rows) != rec["row_count"]:
        raise ValueError("Frozen row range has a gap")
    return rows


def build(library: Path, plan_dir: Path, embeddings: Path, output: Path) -> dict:
    """Build into a new sibling stage, then publish one immutable offline index release."""
    library, plan_dir, embeddings, output = map(
        lambda p: Path(p).resolve(), (library, plan_dir, embeddings, output)
    )
    if output.exists() or output.with_name(output.name + ".building").exists():
        raise FileExistsError("Use a new index release name")
    if not output.is_relative_to(library / "search" / "releases"):
        raise ValueError("Index output must be under the literature search releases directory")
    plan, embedding_manifest = _validate_inputs(library, plan_dir, embeddings)
    total = plan["statistics"]["prose_blocks"]
    dimension = PROFILE["embedding"]["dimension"]
    with _readonly(library / "catalog.sqlite") as db:
        work_ids = dict(db.execute("SELECT document_id,work_id FROM documents"))
    stage = output.with_name(output.name + ".building")
    stage.parent.mkdir(parents=True, exist_ok=True)
    stage.mkdir()
    vectors = np.lib.format.open_memmap(
        stage / "vectors.npy", mode="w+", dtype=np.float32, shape=(total, dimension)
    )
    indexed = 0
    db = sqlite3.connect(stage / "index.sqlite")
    try:
        _schema(db)
        for num, (rec, embedded) in enumerate(
            zip(plan["documents"], embedding_manifest["documents"], strict=True), 1
        ):
            source = Path(plan["chunk_root"]) / rec["relative_path"]
            if sha256(source) != rec["sqlite_sha256"]:
                raise ValueError(f"Chunk shard changed: {rec['document_id']}")
            folder = embeddings / "documents" / rec["file_sha256"]
            record_path = folder / "record.json"
            if sha256(record_path) != embedded["record_sha256"]:
                raise ValueError(f"Embedding record changed: {rec['document_id']}")
            record = json.loads(record_path.read_text())
            vector_path, ids_path = folder / "vectors.npy", folder / "rows.jsonl"
            if (
                sha256(vector_path) != record["vectors_sha256"]
                or sha256(ids_path) != record["rows_sha256"]
            ):
                raise ValueError(f"Embedding shard changed: {rec['document_id']}")
            matrix = np.load(vector_path, mmap_mode="r", allow_pickle=False)
            if matrix.shape != (rec["row_count"], dimension) or matrix.dtype != np.float32:
                raise ValueError(f"Embedding shape changed: {rec['document_id']}")
            start = rec["row_start"]
            vectors[start : start + len(matrix)] = matrix
            del matrix
            rows = _rows_for_document(plan_dir, rec)
            saved = [json.loads(line) for line in ids_path.read_text().splitlines()]
            if saved != [{"ordinal": a, "chunk_id": b, "text_sha256": c} for a, b, c in rows]:
                raise ValueError(f"Embedding row IDs changed: {rec['document_id']}")
            with _readonly(source) as chunks:
                body = []
                for (payload,) in chunks.execute("SELECT payload FROM chunks ORDER BY id"):
                    block = json.loads(payload)
                    text = check_block(block, rec["document_id"])
                    if text is not None:
                        body.append((block, text))
            if len(body) != len(rows):
                raise ValueError(f"Body row count changed: {rec['document_id']}")
            for (ordinal, chunk_id, digest), (block, text) in zip(rows, body, strict=True):
                if block["id"] != chunk_id or text_hash(text) != digest:
                    raise ValueError(f"Frozen prose changed: {rec['document_id']}")
                db.execute(
                    "INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        ordinal,
                        chunk_id,
                        rec["document_id"],
                        work_ids[rec["document_id"]],
                        rec["file_sha256"],
                        rec["relative_path"],
                        digest,
                        json.dumps(block.get("pages", [])),
                        json.dumps(block.get("section_path", []), ensure_ascii=False),
                        text,
                    ),
                )
                db.execute("INSERT INTO fts_words(rowid,text) VALUES (?,?)", (ordinal, text))
                db.execute("INSERT INTO fts_trigrams(rowid,text) VALUES (?,?)", (ordinal, text))
            indexed += len(rows)
            if num % 50 == 0:
                db.commit()
                print(
                    f"Indexed {num}/{len(plan['documents'])} documents, {indexed} prose rows",
                    flush=True,
                )
        db.commit()
        vectors.flush()
        if indexed != total:
            raise ValueError("Index row coverage differs from embedding plan")
        _verify_database(db, total)
    finally:
        db.close()
        del vectors
    manifest = {
        "status": "complete_not_selected",
        "schema": "literature-search-v1",
        "profile": PROFILE["id"],
        "vector_mode": "exact_flat_inner_product",
        "vector_dimension": dimension,
        "vector_dtype": "float32",
        "lexical_modes": ["fts5_unicode61_bm25", "fts5_trigram_bm25"],
        "documents": len(plan["documents"]),
        "rows": total,
        "embedding_manifest_sha256": sha256(embeddings / "manifest.json"),
        "chunk_manifest_sha256": plan["chunk_manifest_sha256"],
        "rows_sha256": plan["rows_sha256"],
        "plan_sha256": sha256(plan_dir / "plan.json"),
        "vectors_sha256": sha256(stage / "vectors.npy"),
        "database_sha256": sha256(stage / "index.sqlite"),
    }
    (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    stage.rename(output)
    return manifest


def _verify_database(db: sqlite3.Connection, count: int) -> None:
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ValueError("Index SQLite integrity failed")
    if db.execute("SELECT count(*) FROM passages").fetchone()[0] != count:
        raise ValueError("Index passage count differs")
    bounds = db.execute("SELECT min(ordinal),max(ordinal) FROM passages").fetchone()
    if bounds != ((0, count - 1) if count else (None, None)):
        raise ValueError("Index ordinals are not complete")
    fields = bool(db.execute("SELECT 1 FROM sqlite_schema WHERE name='structures'").fetchone())
    check_postings(db, fields=fields)
    probe_postings(db, fields=fields)
