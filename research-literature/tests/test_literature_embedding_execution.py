"""Completed embedding shards cannot be silently reused with changed rows or vectors."""

import json

import numpy as np
import pytest

from research_literature.commands.run_embeddings import verify_shard
from research_literature.reading.identity import sha256
from research_literature.search.profile import PROFILE


def test_completed_shard_binds_rows_and_vectors(tmp_path):
    rec = {
        "document_id": "document:one",
        "file_sha256": "f" * 64,
        "sqlite_sha256": "s" * 64,
        "row_start": 5,
        "row_count": 2,
    }
    folder = tmp_path / "documents" / rec["file_sha256"]
    folder.mkdir(parents=True)
    rows = [(5, "chunk:one", "a" * 64, 12), (6, "chunk:two", "b" * 64, 16)]
    vectors = np.zeros((2, 2560), dtype=np.float32)
    vectors[0, 0] = 1
    vectors[1, 1] = 1
    np.save(folder / "vectors.npy", vectors)
    (folder / "rows.jsonl").write_text(
        "".join(
            json.dumps({"ordinal": ordinal, "chunk_id": chunk, "text_sha256": digest}) + "\n"
            for ordinal, chunk, digest, _ in rows
        )
    )
    (folder / "record.json").write_text(
        json.dumps(
            {
                "plan_sha256": "plan",
                "document_id": rec["document_id"],
                "file_sha256": rec["file_sha256"],
                "model": PROFILE["embedding"],
                "source_sha256": rec["sqlite_sha256"],
                "rows": 2,
                "vectors_sha256": sha256(folder / "vectors.npy"),
                "rows_sha256": sha256(folder / "rows.jsonl"),
            }
        )
    )

    assert verify_shard(tmp_path, rec, rows, "plan") == {
        "document_id": rec["document_id"],
        "file_sha256": rec["file_sha256"],
        "row_start": 5,
        "row_count": 2,
        "record_sha256": sha256(folder / "record.json"),
    }
    with pytest.raises(ValueError, match="row mapping differs"):
        verify_shard(tmp_path, rec, rows[::-1], "plan")

    vectors[0, 0] = 0.5
    np.save(folder / "vectors.npy", vectors)
    with pytest.raises(ValueError, match="checksum differs"):
        verify_shard(tmp_path, rec, rows, "plan")
