"""Selected audits accept incremental embedding records without a legacy plan."""

import json

import numpy as np
import pytest

from research_literature.commands.verify_knowledge_base import _verify_embedding
from research_literature.reading.identity import sha256


def test_embedding_audit_binds_native_rows_without_frozen_plan(tmp_path):
    matrix = np.array([[1.0, 0.0]], dtype=np.float32)
    np.save(tmp_path / "vectors.npy", matrix)
    rows = [{"ordinal": 42, "chunk_id": "native-chapter", "text_sha256": "text"}]
    (tmp_path / "rows.jsonl").write_text(json.dumps(rows[0]) + "\n")
    chunk = {"document_id": "native", "file_sha256": "html", "sqlite_sha256": "chunks"}
    record = chunk | {
        "source_sha256": "chunks",
        "rows": 1,
        "vectors_sha256": sha256(tmp_path / "vectors.npy"),
        "rows_sha256": sha256(tmp_path / "rows.jsonl"),
    }
    (tmp_path / "record.json").write_text(json.dumps(record))
    embedded = {"record_sha256": sha256(tmp_path / "record.json")}
    _verify_embedding(tmp_path, chunk, embedded, rows, matrix)
    with pytest.raises(ValueError, match="row mapping"):
        _verify_embedding(tmp_path, chunk, embedded, [rows[0] | {"ordinal": 0}], matrix)
    with pytest.raises(ValueError, match="vectors differ"):
        _verify_embedding(tmp_path, chunk, embedded, rows, np.array([[0.0, 1.0]], dtype=np.float32))
    (tmp_path / "vectors.npy").write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        _verify_embedding(tmp_path, chunk, embedded, rows, matrix)
