"""Selected audits accept incremental embedding records without a legacy plan."""

import json

import numpy as np
import pytest

from research_literature.commands.verify_knowledge_base import _verify_embedding
from research_literature.reading.identity import sha256


def test_embedding_audit_binds_native_rows_without_frozen_plan(tmp_path):
    matrix = np.array([[1.0, 0.0]], dtype=np.float32)
    np.save(tmp_path / "vectors.npy", matrix)
    rows = [["native-chapter", "text"]]
    chunk = {"document_id": "native", "file_sha256": "html"}
    record = chunk | {"rows": rows, "vectors_sha256": sha256(tmp_path / "vectors.npy")}
    (tmp_path / "manifest.json").write_text(json.dumps(record))
    _verify_embedding(tmp_path, chunk, rows, matrix)
    with pytest.raises(ValueError, match="row mapping"):
        _verify_embedding(tmp_path, chunk, [["wrong-id", "text"]], matrix)
    with pytest.raises(ValueError, match="vectors differ"):
        _verify_embedding(tmp_path, chunk, rows, np.array([[0.0, 1.0]], dtype=np.float32))
    (tmp_path / "vectors.npy").write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        _verify_embedding(tmp_path, chunk, rows, matrix)
