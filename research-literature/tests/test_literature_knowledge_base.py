"""The selected foundation binds all source and retrieval identities."""

import json

import pytest

from research_literature.search.knowledge_base import selected_release
from tests.fixtures.library import selected_fixture


def test_current_release_binds_parse_chunk_embedding_and_search(tmp_path):
    import sqlite3

    with sqlite3.connect(tmp_path / "catalog.sqlite") as db:
        db.execute("CREATE TABLE test (value TEXT)")
        db.execute("INSERT INTO test VALUES ('identity')")
    folder, _ = selected_fixture(tmp_path)
    assert selected_release(tmp_path)["id"] == "test"
    (folder / "manifest.json").write_text("{}")
    with pytest.raises(ValueError, match="component manifest changed"):
        selected_release(tmp_path)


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
