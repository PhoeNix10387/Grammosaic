"""Both search channels resolve the same frozen prose-row identities."""

import hashlib
import json
import sqlite3

import numpy as np
import pytest

from research_literature.preparation.search_index import _schema
from research_literature.reading.identity import sha256
from research_literature.search.index import LiteratureSearchIndex, verify_release


def test_exact_vector_and_bm25_share_source_rows(tmp_path):
    vectors = np.zeros((3, 2560), dtype=np.float32)
    vectors[0, 0] = 1
    vectors[1, 1] = 1
    vectors[2, 2] = 1
    np.save(tmp_path / "vectors.npy", vectors)
    with sqlite3.connect(tmp_path / "index.sqlite") as db:
        _schema(db)
        for ordinal, text in enumerate(
            ("linguistic kinship categories", "environmental rainfall", "亲属制度与语言结构")
        ):
            db.execute(
                "INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    ordinal,
                    f"chunk:{ordinal}",
                    f"document:{ordinal}",
                    f"work:{ordinal}",
                    str(ordinal) * 64,
                    f"documents/{ordinal}/chunks.sqlite",
                    hashlib.sha256(text.encode()).hexdigest(),
                    "[1]",
                    "[]",
                    text,
                ),
            )
            db.execute("INSERT INTO fts_words(rowid,text) VALUES (?,?)", (ordinal, text))
            db.execute("INSERT INTO fts_trigrams(rowid,text) VALUES (?,?)", (ordinal, text))
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "status": "complete_not_selected",
                "profile": "qwen3-4b-v1",
                "rows": 3,
                "vector_dimension": 2560,
                "documents": 3,
                "vectors_sha256": sha256(tmp_path / "vectors.npy"),
                "database_sha256": sha256(tmp_path / "index.sqlite"),
            }
        )
    )
    query = np.zeros(2560, dtype=np.float32)
    query[0] = 1
    with LiteratureSearchIndex(tmp_path) as index:
        assert index.dense(query, 1)[0][0] == 0
        assert index.lexical("kinship categories", 1)[0][0] == 0
        assert index.lexical("亲属制度", 1)[0][0] == 2
        assert index.lexical("亲属") == []
        assert [row for row, _ in index.lexical("亲属制度kinship")] == [0, 2]
        assert index.lexical("kinship 亲属制度") == index.lexical("亲属制度 kinship")
        assert [row for row, _ in index.lexical("亲属制度 kinship", work_ids=["work:2"])] == [2]
        hit = index.hybrid("kinship", query, 1)[0]
        assert hit["ordinal"] == 0
        assert hit["chunk_id"] == "chunk:0"
        assert hit["pages"] == [1]
        assert hit["text"] == "linguistic kinship categories"
    assert verify_release(tmp_path)["rows"] == 3
    vectors[0, 0] = 0.5
    np.save(tmp_path / "vectors.npy", vectors)
    with pytest.raises(ValueError, match="checksum changed"):
        verify_release(tmp_path)


def test_scoped_search_reaches_late_ties_and_only_looks_up_actual_hits(tmp_path):
    (tmp_path / "manifest.json").write_text(
        json.dumps({"status": "complete_not_selected", "profile": "qwen3-4b-v1"})
    )
    with sqlite3.connect(tmp_path / "index.sqlite") as db:
        _schema(db)
        for i in range(197):
            text = "subject verb 亲属制度"
            db.execute(
                "INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?,?)",
                (i, f"chunk:{i}", f"d:{i}", "b" if i >= 194 else "a",
                 "hash", "shard", "digest", "[]", "[]", text),
            )
            for channel in ("fts_words", "fts_trigrams"):
                db.execute(f"INSERT INTO {channel}(rowid,text) VALUES (?,?)", (i, text))
    with LiteratureSearchIndex(tmp_path) as index:
        for query in ["verb", "亲属制度"]:
            expected = index.lexical(query, 197)[194:]
            assert len(expected) == 3
            assert index.lexical(query, 2, work_ids=["b"]) == expected[:2]
            assert index.lexical(query, 10, work_ids=["b", "b"]) == expected
        assert [i for i, _ in index.lexical("verb 亲属制度", 2, work_ids=["b"])] == [194, 195]
        statements = []
        index.db.set_trace_callback(statements.append)
        assert not index.lexical("unattested", work_ids=["a"])
        assert all("FROM passages" not in s for s in statements)
        assert index.lexical("verb", 1, work_ids=["a"])
        assert sum("SELECT ordinal,work_id FROM passages" in s for s in statements) == 1


def test_lexical_uses_all_han_phrases(tmp_path):
    (tmp_path / "manifest.json").write_text(
        json.dumps({"status": "complete_not_selected", "profile": "qwen3-4b-v1"})
    )
    with sqlite3.connect(tmp_path / "index.sqlite") as db:
        _schema(db)
        db.execute("INSERT INTO fts_words(rowid,text) VALUES (?,?)", (2, "婚姻"))
        db.executemany(
            "INSERT INTO fts_trigrams(rowid,text) VALUES (?,?)",
            [(0, "亲属制度"), (1, "婚后居住")],
        )
    with LiteratureSearchIndex(tmp_path) as index:
        results = index.lexical("亲属制度 婚后居住")
        assert [row for row, _ in results] == [0, 1]
        assert index.lexical("婚后居住 亲属制度") == results
        assert [row for row, _ in index.lexical("婚姻 亲属制度")] == [0, 2]
