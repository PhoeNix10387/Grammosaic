"""SQLite source rows and lexical retrieval do not depend on dense assets."""

import json
import sqlite3

import numpy as np
import pytest

from research_literature.preparation.search_index import _schema
from research_literature.reading.identity import sha256, text_hash
from research_literature.search.index import LiteratureSearchIndex
from research_literature.search.profile import PROFILE


@pytest.fixture
def release(tmp_path):
    text = "kinship categories"
    with sqlite3.connect(tmp_path / "index.sqlite") as db:
        _schema(db)
        db.execute(
            "INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                0,
                "chunk:a",
                "document:a",
                "work:a",
                "a" * 64,
                "a.sqlite",
                text_hash(text),
                "[1]",
                "[]",
                text,
            ),
        )
        for table in ("fts_words", "fts_trigrams"):
            db.execute(f"INSERT INTO {table}(rowid,text) VALUES (?,?)", (0, text))
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "status": "complete_not_selected",
                "profile": PROFILE["id"],
                "rows": 1,
                "vector_dimension": 2,
                "database_sha256": sha256(tmp_path / "index.sqlite"),
            }
        )
    )
    return tmp_path


def save_vectors(release, vectors):
    np.save(release / "vectors.npy", vectors)
    path = release / "manifest.json"
    info = json.loads(path.read_bytes())
    info["vectors_sha256"] = sha256(release / "vectors.npy")
    path.write_text(json.dumps(info))


def test_sqlite_reading_and_lexical_search_without_vectors(release):
    with LiteratureSearchIndex(release) as index:
        assert index.get(0)["text"] == "kinship categories"
        assert index.lexical("kinship")[0][0] == 0
        for search in (
            lambda: index.dense(np.array([1, 0])),
            lambda: index.hybrid("kinship", np.array([1, 0])),
        ):
            with pytest.raises(
                FileNotFoundError, match="Dense literature search requires vector index"
            ):
                search()
        assert index.lexical("kinship", work_ids=["work:a"])[0][0] == 0


@pytest.mark.parametrize(
    "vectors, error",
    [
        (np.ones((2, 2), dtype=np.float32), "shape"),
        (np.ones((1, 2), dtype=np.float64), "dtype"),
    ],
)
def test_vector_validation_waits_for_dense_access(release, vectors, error):
    save_vectors(release, vectors)
    with LiteratureSearchIndex(release) as index:
        assert index.lexical("kinship")[0][0] == 0
        with pytest.raises(ValueError, match=error):
            index.dense(np.array([1, 0]))


def test_vectors_are_loaded_on_first_access_and_cached(release, monkeypatch):
    save_vectors(release, np.array([[1, 0]], dtype=np.float32))
    load = np.load
    calls = []

    def tracked_load(*args, **kwargs):
        calls.append(args[0])
        return load(*args, **kwargs)

    monkeypatch.setattr(np, "load", tracked_load)
    with LiteratureSearchIndex(release) as index:
        assert index.get(0)["pages"] == [1]
        assert index.lexical("kinship")[0][0] == 0
        assert calls == []
        assert index.dense(np.array([1, 0])) == [(0, 1.0)]
        assert index.hybrid("kinship", np.array([1, 0]))[0]["ordinal"] == 0
        assert calls == [release / "vectors.npy"]
