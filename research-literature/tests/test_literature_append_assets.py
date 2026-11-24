"""Incremental installation preserves existing search identities and vector bytes."""

import sqlite3

import numpy as np
import pytest

from research_literature.preparation.append_assets import _append_index, _inside, _link
from research_literature.preparation.search_index import _schema
from research_literature.reading.identity import sha256, text_hash


def test_append_index_preserves_old_rows_vectors_and_search(tmp_path):
    previous, output = tmp_path / "previous", tmp_path / "next"
    previous.mkdir()
    output.mkdir()
    old = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    np.save(previous / "vectors.npy", old)
    with sqlite3.connect(previous / "index.sqlite") as db:
        _schema(db)
        for i, text in enumerate(["old language evidence", "old typological example"]):
            db.execute(
                "INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    i,
                    f"old-{i}",
                    "old-doc",
                    "old-work",
                    "old-sha",
                    "old.sqlite",
                    text_hash(text),
                    "[]",
                    "[]",
                    text,
                ),
            )
            for table in ("fts_words", "fts_trigrams"):
                db.execute(f"INSERT INTO {table}(rowid,text) VALUES (?,?)", (i, text))
        original_rows = db.execute("SELECT * FROM passages ORDER BY ordinal").fetchall()
    before = sha256(previous / "index.sqlite")
    incoming = np.array([[0.0, 0.0, 1.0]], dtype=np.float32)
    text = "new morphology evidence"
    _append_index(
        previous,
        output,
        incoming,
        [({"id": "new-0"}, text)],
        {"document": {"document_id": "new-doc"}, "work": {"work_id": "new-work"}},
        {"file_sha256": "new-sha", "relative_path": "new.sqlite"},
    )
    matrix = np.load(output / "vectors.npy")
    assert matrix[:2].tobytes() == old.tobytes()
    assert matrix[2:].tobytes() == incoming.tobytes()
    assert sha256(previous / "index.sqlite") == before
    with sqlite3.connect(output / "index.sqlite") as db:
        assert (
            db.execute("SELECT * FROM passages WHERE ordinal<2 ORDER BY ordinal").fetchall()
            == original_rows
        )
        assert db.execute(
            "SELECT rowid FROM fts_words WHERE fts_words MATCH 'morphology'"
        ).fetchall() == [(2,)]
        assert db.execute(
            "SELECT rowid FROM fts_trigrams WHERE fts_trigrams MATCH 'morphology'"
        ).fetchall() == [(2,)]
        assert db.execute(
            "SELECT rowid FROM fts_words WHERE fts_words MATCH 'language'"
        ).fetchall() == [(0,)]


def test_immutable_copy_rejects_collisions_and_escaping_paths(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    source.write_text("same")
    _link(source, target)
    assert target.read_bytes() == source.read_bytes()
    other = tmp_path / "other"
    other.write_text("different")
    with pytest.raises(ValueError, match="collision"):
        _link(other, target)
    for path in ("../elsewhere", "/absolute"):
        with pytest.raises(ValueError, match="relative"):
            _inside(tmp_path, path)
