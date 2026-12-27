"""Source and output identities shared by batch and single-book encoding."""

import hashlib
import json
from contextlib import closing

import numpy as np

from research_literature.preparation.files import write_json
from research_literature.reading.identity import check_block, sha256
from research_literature.releases import inside
from research_literature.search.index import _readonly
from research_literature.search.profile import PROFILE


def source_chunks(chunks, rec):
    path = inside(chunks, rec["relative_path"])
    if sha256(path) != rec["sqlite_sha256"]:
        raise ValueError(f"Source shard changed: {rec['document_id']}")
    texts = []
    with closing(_readonly(path)) as db:
        for (payload,) in db.execute("SELECT payload FROM chunks ORDER BY id"):
            block = json.loads(payload)
            value = check_block(block, rec["document_id"])
            if value is not None:
                texts.append((block["id"], value))
    return texts


def output_paths(out, rec):
    folder = inside(out, f"documents/{rec['file_sha256']}")
    return folder, folder / "vectors.npy", folder / "rows.jsonl", folder / "record.json"


def row_mapping(rows):
    return [
        {"ordinal": ordinal, "chunk_id": chunk, "text_sha256": digest}
        for ordinal, chunk, digest, *_ in rows
    ]


def write_shard(out, rec, rows, plan_hash, vectors):
    """Persist the worker's input order alongside the output, committing the record last."""
    folder, vectors_path, rows_path, record_path = output_paths(out, rec)
    folder.mkdir(parents=True, exist_ok=True)
    temp_vectors = folder / "vectors.npy.tmp"
    with temp_vectors.open("wb") as stream:
        np.save(stream, vectors, allow_pickle=False)
    temp_rows = folder / "rows.jsonl.tmp"
    temp_rows.write_text("".join(json.dumps(row) + "\n" for row in row_mapping(rows)))
    temp_vectors.replace(vectors_path)
    temp_rows.replace(rows_path)
    write_json(
        record_path,
        {
            "document_id": rec["document_id"],
            "file_sha256": rec["file_sha256"],
            "source_sha256": rec["sqlite_sha256"],
            "plan_sha256": plan_hash,
            "model": PROFILE["embedding"],
            "rows": len(rows),
            "vectors_sha256": sha256(vectors_path),
            "rows_sha256": sha256(rows_path),
        },
    )


def read_shard(out, rec, plan_hash, *, expected_rows=None):
    """Read the encoded order and the digests of the exact bytes checked here."""
    folder, vectors_path, rows_path, record_path = output_paths(out, rec)
    if not all(path.is_file() for path in (record_path, rows_path, vectors_path)):
        raise ValueError(f"Incomplete embedding shard: {folder}")
    raw = record_path.read_bytes()
    record = json.loads(raw)
    if (
        record.get("plan_sha256") != plan_hash
        or record.get("document_id") != rec["document_id"]
        or record.get("file_sha256") != rec["file_sha256"]
        or record.get("source_sha256") != rec["sqlite_sha256"]
        or record.get("model") != PROFILE["embedding"]
        or record.get("rows") != rec["row_count"]
    ):
        raise ValueError(f"Completed shard identity differs: {folder}")
    row_bytes = rows_path.read_bytes()
    rows_hash = hashlib.sha256(row_bytes).hexdigest()
    vectors_hash = sha256(vectors_path)
    if vectors_hash != record.get("vectors_sha256") or rows_hash != record.get("rows_sha256"):
        raise ValueError(f"Completed shard checksum differs: {folder}")
    rows = [json.loads(line) for line in row_bytes.splitlines()]
    if (
        len(rows) != rec["row_count"]
        or any(
            not isinstance(row, dict)
            or row.keys() != {"ordinal", "chunk_id", "text_sha256"}
            or type(row["ordinal"]) is not int
            or row["ordinal"] != i
            for i, row in enumerate(rows, rec["row_start"])
        )
        or (expected_rows is not None and rows != row_mapping(expected_rows))
    ):
        raise ValueError(f"Completed shard row mapping differs: {folder}")
    vectors = np.load(vectors_path, mmap_mode="r", allow_pickle=False)
    if (
        vectors.shape != (len(rows), PROFILE["embedding"]["dimension"])
        or vectors.dtype != np.float32
    ):
        raise ValueError(f"Completed shard vector shape/dtype differs: {folder}")
    if not np.isfinite(vectors).all() or (
        len(rows) and not np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=2e-4)
    ):
        raise ValueError(f"Completed shard has non-finite or non-unit vectors: {folder}")
    item = {k: rec[k] for k in ("document_id", "file_sha256", "row_start", "row_count")}
    item["record_sha256"] = hashlib.sha256(raw).hexdigest()
    return item, rows, vectors_hash


def completed_manifest(plan_hash, verified):
    return {
        "status": "complete_not_selected",
        "profile": PROFILE["id"],
        "plan_sha256": plan_hash,
        "documents": verified,
    }
