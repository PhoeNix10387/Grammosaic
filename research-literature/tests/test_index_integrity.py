"""Offline acceptance and ordinary readers must see the same source-bound search assets."""

import json
import sqlite3
from contextlib import closing
from unittest.mock import Mock, call

import numpy as np
import pytest

from research_literature.preparation.search_index import _schema, _verify_database
from research_literature.preparation.structure_index import create_structures
from research_literature.reading.identity import sha256, text_hash
from research_literature.search import index
from research_literature.search.index import LiteratureSearchIndex, verify_release
from research_literature.search.postings import probe_postings
from research_literature.search.profile import PROFILE

CHANNELS = ("fts_words", "fts_trigrams", "fts_fields")


def seal(root):
    with closing(sqlite3.connect(root / "search.sqlite")) as db:
        rows = db.execute("SELECT count(*) FROM passages").fetchone()[0]
        fields = db.execute("SELECT count(*) FROM structures").fetchone()[0]
    spec = {
        "status": "complete",
        "profile": PROFILE["id"],
        "rows": rows,
        "documents": 1,
        "fields": fields,
        "vector_dimension": 2,
        "database_sha256": sha256(root / "search.sqlite"),
        "vectors_sha256": sha256(root / "vectors.npy"),
    }
    (root / "manifest.json").write_text(json.dumps({"search": spec}))
    return spec


def prepare(root, texts=("phonology 音系类型", "kinship terms"), fields=("tone", "families")):
    with closing(sqlite3.connect(root / "search.sqlite")) as db:
        _schema(db)
        create_structures(db)
        for i, text in enumerate(texts):
            db.execute(
                "INSERT INTO passages VALUES (?,?,'d','w','h','file',?,'[1]','[]',?)",
                (i, f"chunk:{i}", text_hash(text), text),
            )
        for i, field in enumerate(fields):
            db.execute(
                "INSERT INTO structures VALUES ('w','d',NULL,?,'title',?,?,8)",
                (f"unit:{i}", field, field),
            )
        for table in CHANNELS:
            db.execute(f"INSERT INTO {table}({table}) VALUES ('rebuild')")
        db.commit()
        _verify_database(db, len(texts))
    np.save(root / "vectors.npy", np.eye(len(texts), 2, dtype=np.float32))
    return seal(root)


@pytest.mark.parametrize("table", CHANNELS)
def test_external_content_counts_survive_erased_postings_but_acceptance_fails(tmp_path, table):
    prepare(tmp_path)
    with closing(sqlite3.connect(tmp_path / "search.sqlite")) as db:
        db.execute(f"INSERT INTO {table}({table}) VALUES ('delete-all')")
        db.commit()
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (2,)
        with pytest.raises(ValueError, match=table):
            _verify_database(db, 2)
    seal(tmp_path)
    with pytest.raises(ValueError, match=table):
        verify_release(tmp_path)


def test_complete_check_catches_a_missing_later_row_after_the_first_probe_succeeds(tmp_path):
    prepare(tmp_path)
    with closing(sqlite3.connect(tmp_path / "search.sqlite")) as db:
        db.execute(
            "INSERT INTO fts_words(fts_words,rowid,text) "
            "SELECT 'delete',ordinal,text FROM passages WHERE ordinal=1"
        )
        db.commit()
        probe_postings(db, fields=True)
        sql = "SELECT rowid FROM fts_words WHERE fts_words MATCH ?"
        assert db.execute(sql, ("phonology",)).fetchall() == [(0,)]
        assert db.execute(sql, ("kinship",)).fetchall() == []
        with pytest.raises(ValueError, match="fts_words"):
            _verify_database(db, 2)
    seal(tmp_path)
    with pytest.raises(ValueError, match="fts_words"):
        verify_release(tmp_path)


def test_short_prose_and_empty_fields_allow_read_only_audit(tmp_path):
    prepare(tmp_path, texts=("音", "ŋ"), fields=())

    def stamps():
        return {p.name: (p.stat().st_ctime_ns, sha256(p)) for p in tmp_path.iterdir()}

    before = stamps()
    report = verify_release(tmp_path)
    assert report["rows"] == 2 and report["fields"] == 0
    with LiteratureSearchIndex(tmp_path) as reader:
        reader.probe()
        assert reader.lexical("音")[0][0] == 0
    assert stamps() == before


def test_decomposed_diacritic_inside_a_word_is_valid_indexed_prose(tmp_path):
    prepare(tmp_path, texts=("ma\u0301na",), fields=())
    assert verify_release(tmp_path)["rows"] == 1
    with LiteratureSearchIndex(tmp_path) as reader:
        assert reader.lexical("mana")[0][0] == 0


def test_ordinary_readers_share_one_check_per_unchanged_asset(tmp_path, monkeypatch):
    prepare(tmp_path)
    measured = Mock(wraps=sha256)
    monkeypatch.setattr(index, "sha256", measured)
    with LiteratureSearchIndex(tmp_path) as reader:
        reader.probe()
        assert reader.lexical("phonology")[0][0] == 0
        assert measured.call_args_list == [call(tmp_path / "search.sqlite")]
    for _ in range(2):
        with LiteratureSearchIndex(tmp_path) as reader:
            assert reader.dense([1, 0], 1) == [(0, 1.0)]
            assert reader.hybrid("kinship", [0, 1], 1)[0]["ordinal"] == 1
    assert measured.call_args_list == [
        call(tmp_path / "search.sqlite"),
        call(tmp_path / "vectors.npy"),
    ]


@pytest.mark.parametrize("query", ["phonology", "音"])
def test_changed_database_cannot_masquerade_as_no_hits(tmp_path, query):
    spec = prepare(tmp_path)
    with LiteratureSearchIndex(tmp_path, selected_search=spec) as reader:
        assert reader.lexical(query)[0][0] == 0
        with closing(sqlite3.connect(tmp_path / "search.sqlite")) as db, db:
            db.execute("INSERT INTO fts_words(fts_words) VALUES ('delete-all')")
        with pytest.raises(ValueError, match="changed"):
            reader.lexical(query)
    with pytest.raises(ValueError, match="checksum"):
        LiteratureSearchIndex(tmp_path)
    seal(tmp_path)
    with pytest.raises(ValueError, match="manifest"):
        LiteratureSearchIndex(tmp_path, selected_search=spec)


def test_new_wal_rows_invalidate_an_unchanged_main_database(tmp_path):
    prepare(tmp_path)
    path = tmp_path / "search.sqlite"
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        spec = seal(tmp_path)
        with LiteratureSearchIndex(tmp_path) as reader:
            assert reader.get(0)["text"].startswith("phonology")
            writer.execute("INSERT INTO fts_words(fts_words) VALUES ('delete-all')")
            writer.commit()
            assert sha256(path) == spec["database_sha256"]
            with pytest.raises(ValueError, match="unsealed"):
                reader.lexical("phonology")
            with pytest.raises(ValueError, match="unsealed"):
                verify_release(tmp_path)


def replace_vectors(root):
    path = root / "replacement.npy"
    np.save(path, np.eye(2, dtype=np.float32)[::-1])
    path.replace(root / "vectors.npy")


def test_same_shape_vector_swap_invalidates_open_and_new_readers(tmp_path):
    prepare(tmp_path)
    with LiteratureSearchIndex(tmp_path) as reader:
        assert reader.dense([1, 0], 1) == [(0, 1.0)]
        replace_vectors(tmp_path)
        with pytest.raises(ValueError, match="changed"):
            reader.dense([1, 0])
    with LiteratureSearchIndex(tmp_path) as reader:
        assert reader.lexical("phonology")[0][0] == 0
        with pytest.raises(ValueError, match="checksum"):
            reader.hybrid("phonology", [1, 0])


def test_explicit_audit_rejects_a_vector_swap_after_hashing(tmp_path):
    prepare(tmp_path)

    def digest(path):
        result = sha256(path)
        if path.name == "vectors.npy":
            replace_vectors(tmp_path)
        return result

    with pytest.raises(ValueError, match="changed"):
        verify_release(tmp_path, digest=digest)
