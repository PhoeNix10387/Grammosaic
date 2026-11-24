"""Full read-only audit of the selected literature source-to-index chain."""

import argparse
import json
import sqlite3
from pathlib import Path

import numpy as np

from research_literature.commands.manage import audit as audit_catalog
from research_literature.commands.paths import default_library
from research_literature.preparation.chunk_assets import verify_shard as verify_chunk
from research_literature.preparation.parse_assets import resource_path
from research_literature.reading.identity import check_block, sha256, text_hash
from research_literature.search.index import verify_release
from research_literature.search.knowledge_base import catalog_content_sha256, selected_release


def _verify_embedding(folder, chunk, embedded, rows, index_vectors):
    record_path = folder / "record.json"
    if sha256(record_path) != embedded["record_sha256"]:
        raise ValueError("Embedding record changed")
    record = json.loads(record_path.read_text())
    if (
        record["document_id"] != chunk["document_id"]
        or record["file_sha256"] != chunk["file_sha256"]
        or record["source_sha256"] != chunk["sqlite_sha256"]
        or record["rows"] != len(rows)
    ):
        raise ValueError("Embedding source identity differs")
    for filename, field in (("vectors.npy", "vectors_sha256"), ("rows.jsonl", "rows_sha256")):
        if sha256(folder / filename) != record[field]:
            raise ValueError("Embedding shard checksum changed")
    saved = [json.loads(line) for line in (folder / "rows.jsonl").read_text().splitlines()]
    if saved != rows:
        raise ValueError("Embedding row mapping differs from source chunks")
    vectors = np.load(folder / "vectors.npy", mmap_mode="r", allow_pickle=False)
    if (
        vectors.dtype != np.float32
        or vectors.shape != index_vectors.shape
        or not np.isfinite(vectors).all()
        or not np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=2e-4)
        or not np.array_equal(vectors, index_vectors)
    ):
        raise ValueError("Embedding vectors differ from selected index")


def verify(root: Path) -> dict:
    root = Path(root).resolve()
    release = selected_release(root)
    if release.get("empty"):
        return {"status": "passed", "documents": 0, "release": release["id"]}
    components = release["_components"]
    catalog = audit_catalog(root)
    if not catalog["passed"]:
        raise ValueError("Catalogue/source audit failed: " + "; ".join(catalog["errors"][:5]))
    parsed_manifest = components["parsed"][1]
    parsed = {r["document_id"]: r for r in parsed_manifest["documents"]}
    chunk_root, chunk_manifest = components["chunks"]
    embedding_root, embedding_manifest = components["embeddings"]
    search_root, search_manifest = components["search"]
    index = verify_release(search_root)
    vectors = np.load(search_root / "vectors.npy", mmap_mode="r", allow_pickle=False)
    files_checked = total = context = 0
    with sqlite3.connect((search_root / "index.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        for number, (chunk, embedded) in enumerate(
            zip(chunk_manifest["documents"], embedding_manifest["documents"], strict=True), 1
        ):
            did = chunk["document_id"]
            for relative, info in parsed[did]["files"].items():
                path = resource_path(root, relative)
                if path.stat().st_size != info["bytes"] or sha256(path) != info["sha256"]:
                    raise ValueError(f"Parsed asset changed: {relative}")
                files_checked += 1
            shard = resource_path(chunk_root, chunk["relative_path"])
            if sha256(shard) != chunk["sqlite_sha256"]:
                raise ValueError(f"Chunk checksum changed: {did}")
            verify_chunk(shard, did, chunk["plan_id"])
            rows, passages = [], []
            local_context = 0
            with sqlite3.connect(shard.as_uri() + "?mode=ro", uri=True) as chunks:
                for (payload,) in chunks.execute("SELECT payload FROM chunks ORDER BY id"):
                    block = json.loads(payload)
                    text = check_block(block, did)
                    if text is None:
                        local_context += 1
                        continue
                    ordinal = total + len(rows)
                    rows.append(
                        {
                            "ordinal": ordinal,
                            "chunk_id": block["id"],
                            "text_sha256": text_hash(text),
                        }
                    )
                    passages.append(
                        (
                            ordinal,
                            block["id"],
                            did,
                            parsed[did]["work_id"],
                            chunk["file_sha256"],
                            chunk["relative_path"],
                            text_hash(text),
                            text,
                        )
                    )
            if (
                embedded["row_start"] != total
                or embedded["row_count"] != len(rows)
                or len(rows) != chunk["counts"]["prose_blocks"]
                or local_context != chunk["counts"]["context_blocks"]
            ):
                raise ValueError(f"Document row coverage differs: {did}")
            indexed = db.execute(
                "SELECT ordinal,chunk_id,document_id,work_id,file_sha256,"
                "shard_path,text_sha256,text "
                "FROM passages WHERE ordinal>=? AND ordinal<? ORDER BY ordinal",
                (total, total + len(rows)),
            ).fetchall()
            if indexed != passages:
                raise ValueError(f"Search passage source identity differs: {did}")
            _verify_embedding(
                embedding_root / "documents" / embedded["file_sha256"],
                chunk,
                embedded,
                rows,
                vectors[total : total + len(rows)],
            )
            total += len(rows)
            context += local_context
            if number % 100 == 0:
                print(f"Verified {number}/{len(parsed)} source chains", flush=True)
    if total != index["rows"] or total != search_manifest["rows"]:
        raise ValueError("Search/source row count differs")
    # Detect a concurrent selection/catalogue change before reporting success.
    if selected_release(root)["id"] != release["id"]:
        raise ValueError("Selected release changed during audit")
    return {
        "status": "passed",
        "catalogue": catalog["counts"],
        "catalog_content_sha256": catalog_content_sha256(root / "catalog.sqlite"),
        "original_sources_checked": catalog["counts"]["documents"],
        "selected_documents": len(parsed),
        "parsed_files_checked": files_checked,
        "chunk_shards_checked": len(parsed),
        "embedding_shards_checked": len(parsed),
        "indexed_prose_rows": total,
        "context_blocks": context,
        "embedding_profile": embedding_manifest["profile"],
        "component_manifest_sha256": {name: release[name]["sha256"] for name in components},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=default_library())
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = verify(args.root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(
        json.dumps(
            {k: v for k, v in report.items() if k not in {"component_manifest_sha256", "catalogue"}}
        )
    )
