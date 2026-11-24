"""The selected foundation binds all source and retrieval identities."""

import json

import pytest

from research_literature.reading.identity import sha256
from research_literature.search.knowledge_base import catalog_content_sha256, selected_release


def _json(root, path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    return {"manifest": path.relative_to(root).as_posix(), "sha256": sha256(path)}


def test_current_release_binds_parse_chunk_embedding_and_search(tmp_path):
    root = tmp_path
    import sqlite3

    with sqlite3.connect(root / "catalog.sqlite") as db:
        db.execute("CREATE TABLE test (value TEXT)")
        db.execute("INSERT INTO test VALUES ('identity')")
    pdf = "a" * 64
    chosen = "parsed/releases/p/documents/d/raw/document.json"
    parse = {
        "status": "complete",
        "documents": [
            {
                "document_id": "d",
                "file_sha256": pdf,
                "preferred": "raw",
                "versions": {"raw": "parsed/releases/p/documents/d/raw"},
                "files": {chosen: {"sha256": "b" * 64}},
            }
        ],
    }
    parts = {}
    parts["parsed"] = _json(root, root / "parsed/releases/p/manifest.json", parse)
    parts["chunks"] = _json(
        root,
        root / "chunks/releases/c/manifest.json",
        {
            "status": "complete_not_selected",
            "documents": [
                {
                    "document_id": "d",
                    "file_sha256": pdf,
                    "preferred": "raw",
                    "parse_sha256": "b" * 64,
                }
            ],
        },
    )
    parts["embeddings"] = _json(
        root,
        root / "embeddings/releases/e/manifest.json",
        {
            "status": "complete_not_selected",
            "profile": "qwen3-4b-v1",
            "documents": [{"document_id": "d", "file_sha256": pdf, "row_count": 1}],
        },
    )
    parts["search"] = _json(
        root,
        root / "search/releases/s/manifest.json",
        {
            "status": "complete_not_selected",
            "profile": "qwen3-4b-v1",
            "documents": 1,
            "rows": 1,
            "chunk_manifest_sha256": parts["chunks"]["sha256"],
            "embedding_manifest_sha256": parts["embeddings"]["sha256"],
        },
    )
    release = root / "releases/v1.json"
    _json(
        root,
        release,
        {
            "schema": "literature-knowledge-base-v1",
            "status": "locked",
            "id": "v1",
            "catalog_content_sha256": catalog_content_sha256(root / "catalog.sqlite"),
            **parts,
        },
    )
    (root / "current.json").write_text(
        json.dumps(
            {
                "release": "releases/v1.json",
                "sha256": sha256(release),
            }
        )
    )
    assert selected_release(root)["id"] == "v1"
    (root / "chunks/releases/c/manifest.json").write_text("{}")
    with pytest.raises(ValueError, match="component manifest changed"):
        selected_release(root)


def test_current_pointer_cannot_escape_resource_root(tmp_path):
    (tmp_path / "catalog.sqlite").write_bytes(b"x")
    (tmp_path / "current.json").write_text(
        json.dumps(
            {
                "release": "../elsewhere.json",
                "sha256": "a" * 64,
            }
        )
    )
    with pytest.raises(ValueError, match="relative"):
        selected_release(tmp_path)
