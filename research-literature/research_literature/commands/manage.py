"""Export portable references, prepare classification work and verify local resources."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from research_literature.catalog.source_store import SourceStore, encoded
from research_literature.reading.identity import sha256


def project_snapshot(root):
    return SourceStore(root).export_references()


def classification_queue(root):
    with SourceStore(root).connect() as db:
        records = []
        for row in db.execute("SELECT * FROM works ORDER BY work_id"):
            work_id = row["work_id"]
            metadata = json.loads(row["payload"])
            topics = [
                r[0]
                for r in db.execute("SELECT topic_id FROM work_topics WHERE work_id=?", (work_id,))
            ]
            documents = [
                dict(r)
                for r in db.execute(
                    "SELECT d.document_id,d.sha256,d.source_path,s.* FROM documents d "
                    "JOIN document_state s USING(document_id) WHERE d.work_id=?",
                    (work_id,),
                )
            ]
            records.append(
                {
                    "work_id": work_id,
                    "metadata": metadata,
                    "existing_topics": topics,
                    "classification_status": "existing_labels_unreviewed"
                    if topics
                    else "unclassified",
                    "metadata_gaps": [
                        k for k in ("title", "authors", "year", "doi") if not metadata.get(k)
                    ],
                    "documents": documents,
                    "possible_matches": [
                        dict(r)
                        for r in db.execute(
                            "SELECT * FROM identity_candidates WHERE left_work=? OR right_work=?",
                            (work_id, work_id),
                        )
                    ],
                }
            )
        return {
            "scope": "Classification work package; no topics assigned by inference",
            "works": records,
        }


def audit(root, *, digest=sha256, include_coverage=True):
    store = SourceStore(root)
    pointer_path = store.root / "current.json"
    pointer = pointer_path.read_bytes() if pointer_path.is_file() else None
    errors = []
    with store.connect() as db:
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            errors.append(integrity)
        if db.execute("PRAGMA foreign_key_check").fetchall():
            errors.append("Foreign key errors")
        for row in db.execute("SELECT sha256,source_path FROM documents"):
            path = store.path(row["source_path"])
            if not path.is_file() or digest(path) != row["sha256"]:
                errors.append("File identity: " + row["sha256"])
        documents = {
            r["document_id"]: dict(r)
            for r in db.execute("SELECT document_id,work_id,sha256 FROM documents")
        }
        representations = {r["id"]: dict(r) for r in db.execute("SELECT * FROM representations")}
        for row in db.execute("SELECT * FROM source_passages"):
            document = documents.get(row["document_id"])
            rep = representations.get(row["representation_id"])
            text = json.loads(row["payload"])["text"]
            if (
                not document
                or not rep
                or document["work_id"] != row["work_id"]
                or rep["document_id"] != row["document_id"]
                or rep["file_sha256"] != document["sha256"]
                or hashlib.sha256(text.encode()).hexdigest() != row["text_sha256"]
            ):
                errors.append("Source reference: " + row["id"])
        states = [
            dict(r)
            for r in db.execute(
                "SELECT parse_status,search_allowed,hybrid_indexed,count(*) AS count "
                "FROM document_state GROUP BY 1,2,3"
            )
        ]
        counts = {
            t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in [
                "works",
                "documents",
                "aliases",
                "representations",
                "source_passages",
            ]
        }
    coverage = store.coverage() if include_coverage else None
    if (pointer_path.read_bytes() if pointer_path.is_file() else None) != pointer:
        raise ValueError("Catalogue selection changed during audit")
    return {
        "passed": not errors,
        "errors": errors,
        "counts": counts,
        "states": states,
        **({"coverage": coverage} if include_coverage else {}),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["export", "classification", "audit"])
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    result = {"export": project_snapshot, "classification": classification_queue, "audit": audit}[
        a.action
    ](a.root)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(encoded(result) + "\n")
    print(a.action, "complete", result.get("counts", ""))
    if result.get("passed") is False:
        raise SystemExit(1)
