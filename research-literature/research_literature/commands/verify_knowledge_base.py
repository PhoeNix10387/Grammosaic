"""Audit all configured source bytes, reading maps and retrieval rows without inference."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import numpy as np

from research_literature.commands.manage import audit as audit_catalog
from research_literature.commands.paths import default_library
from research_literature.preparation.chunk_assets import verify_shard
from research_literature.preparation.structure_index import structures
from research_literature.reading.identity import check_block, sha256, text_hash
from research_literature.releases import embedding_path, inside, reading_path, reading_set_digest
from research_literature.search.index import _readonly, verify_release
from research_literature.search.knowledge_base import selected_release


def _verify_embedding(folder, item, rows, index_vectors, digest=sha256):
    info = json.loads((folder / "manifest.json").read_bytes())
    if (
        info["document_id"] != item["document_id"]
        or info["file_sha256"] != item["file_sha256"]
        or info["rows"] != rows
    ):
        raise ValueError("Embedding row mapping differs from source chunks")
    if digest(folder / "vectors.npy") != info["vectors_sha256"]:
        raise ValueError("Embedding shard checksum changed")
    vectors = np.load(folder / "vectors.npy", mmap_mode="r", allow_pickle=False)
    if vectors.dtype != np.float32 or not np.array_equal(vectors, index_vectors):
        raise ValueError("Embedding vectors differ from selected index")


def verify(root: Path, *, digest=sha256) -> dict:
    root = Path(root).resolve()
    pointer = (root / "current.json").read_bytes()
    release = selected_release(root, digest=digest)
    if release.get("empty"):
        return {"status": "passed", "documents": 0, "release": release["id"]}
    # Only the selected release determines retrieval coverage for this audit.
    catalog = audit_catalog(root, digest=digest, include_coverage=False)
    if not catalog["passed"]:
        raise ValueError("Catalogue/source audit failed: " + "; ".join(catalog["errors"][:5]))
    folder = inside(root, "releases/" + release["id"])
    items = release["readings"]
    for version, identity in release.get("identical_readings", {}).items():
        if not re.fullmatch("[a-f0-9]{64}", version) or identity != reading_set_digest(items):
            raise ValueError("Unverified source edition identity")
    index = verify_release(folder, digest=digest)
    profile = release["search"]["profile"]
    vectors = np.load(folder / "vectors.npy", mmap_mode="r", allow_pickle=False)
    from research_literature.preparation.concordance import verify_bindings

    files_checked = total = context = units = 0
    chapters = measurements = fields = located = 0
    with closing(_readonly(folder / "catalog.sqlite")) as source:
        identities = {
            key: (wid, digest)
            for key, wid, digest in source.execute(
                "SELECT d.document_id,d.work_id,d.sha256 FROM documents d JOIN work_selections s "
                "ON s.selected_document_id=d.document_id AND s.work_id=d.work_id"
            )
        }
    with (
        closing(_readonly(folder / "search.sqlite")) as db,
        closing(_readonly(folder / "catalog.sqlite")) as catalog_db,
    ):
        catalog_db.row_factory = sqlite3.Row
        for number, item in enumerate(items, 1):
            did = item["document_id"]
            if identities.get(did) != (item["work_id"], item["file_sha256"]):
                raise ValueError(f"Changed catalogue selection: {did}")
            directory = inside(root, reading_path(item))
            record = json.loads((directory / "manifest.json").read_bytes())
            for relative, expected in record["files"].items():
                if digest(inside(directory, relative)) != expected:
                    raise ValueError(f"Reading asset changed: {did}/{relative}")
                files_checked += 1
            shard = directory / "content.sqlite"
            verify_shard(shard, did, record["plan_id"])
            rows, passages = [], []
            local_context = 0
            with closing(_readonly(shard)) as chunks:
                count = chunks.execute("SELECT count(*) FROM units").fetchone()[0]
                if count != item["counts"]["source_units"]:
                    raise ValueError("Reading unit count differs")
                units += count
                # Recompute field labels, relevance and addresses from the selected edition.
                observed = db.execute(
                    "SELECT work_id,document_id,chapter_id,unit_id,field,label,normal,weight "
                    "FROM structures WHERE document_id=? ORDER BY rowid",
                    (did,),
                ).fetchall()
                if observed != list(structures(catalog_db, chunks, item)):
                    raise ValueError(f"Search fields differ from publication: {did}")
                fields += len(observed)
                chapter_rows = []
                ch, links = verify_bindings(catalog_db, chunks, did)
                chapters += ch
                measurements += links
                for (payload,) in chunks.execute("SELECT payload FROM chunks ORDER BY id"):
                    block = json.loads(payload)
                    text = check_block(block, did)
                    if text is None:
                        local_context += 1
                        continue
                    ordinal = total + len(rows)
                    if chapter := block.get("chapter"):
                        chapter_rows.append((ordinal, str(chapter["id"])))
                    rows.append([block["id"], text_hash(text)])
                    passages.append(
                        (
                            ordinal,
                            block["id"],
                            did,
                            item["work_id"],
                            item["file_sha256"],
                            str(shard.relative_to(root)),
                            text_hash(text),
                            text,
                        )
                    )
            if (
                len(rows) != item["counts"]["prose_blocks"]
                or local_context != item["counts"]["context_blocks"]
            ):
                raise ValueError(f"Document row coverage differs: {did}")
            indexed = db.execute(
                "SELECT ordinal,chunk_id,document_id,work_id,file_sha256,"
                "shard_path,text_sha256,text "
                "FROM passages WHERE ordinal>=? AND ordinal<? ORDER BY ordinal",
                (total, total + len(rows)),
            ).fetchall()
            if (
                chapter_rows
                != db.execute(
                    "SELECT ordinal,chapter_id FROM passage_chapters "
                    "WHERE ordinal>=? AND ordinal<? ORDER BY ordinal",
                    (total, total + len(rows)),
                ).fetchall()
            ):
                raise ValueError(f"Search chapter scope differs from source: {did}")
            located += len(chapter_rows)
            if indexed != passages:
                raise ValueError(f"Search passage source identity differs: {did}")
            _verify_embedding(
                inside(root, embedding_path(profile, item)),
                item,
                rows,
                vectors[total : total + len(rows)],
                digest,
            )
            total += len(rows)
            context += local_context
            if number % 100 == 0:
                print(f"Verified {number}/{len(items)} source chains", file=sys.stderr, flush=True)
    if fields != index["fields"] or located != index["chapter_rows"]:
        raise ValueError("Orphaned publication search records")
    if total != index["rows"]:
        raise ValueError("Search/source row count differs")
    if (root / "current.json").read_bytes() != pointer:
        raise ValueError("Selected release changed during audit")
    return dict(
        status="passed",
        release=release["id"],
        catalogue=catalog["counts"],
        catalog_content_sha256=release["catalog_content_sha256"],
        original_sources_checked=catalog["counts"]["documents"],
        selected_documents=len(items),
        reading_files_checked=files_checked,
        chunk_shards_checked=len(items),
        embedding_shards_checked=len(items),
        indexed_prose_rows=total,
        indexed_fields=fields,
        chapter_prose_rows=located,
        source_units=units,
        context_blocks=context,
        publication_chapters=chapters,
        publication_measurements=measurements,
        embedding_profile=profile,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=default_library())
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = verify(args.root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(report))
