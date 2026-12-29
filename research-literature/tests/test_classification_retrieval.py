"""Classification scopes and quality priority use frozen source rows without new assets."""

import json
import sqlite3
from collections import OrderedDict

import numpy as np
import pytest

from research_literature.commands.empty_library import create_catalog
from research_literature.preparation.search_index import _schema
from research_literature.reading.identity import sha256, text_hash
from research_literature.search.index import LiteratureSearchIndex
from research_literature.search.knowledge_base import LiteratureKnowledgeBase
from research_literature.search.profile import PROFILE


def _index(root, rows):
    root.mkdir()
    vectors = []
    with sqlite3.connect(root / "index.sqlite") as db:
        _schema(db)
        for ordinal, (work_id, text, similarity) in enumerate(rows):
            vectors.append([similarity, np.sqrt(1 - similarity**2)])
            db.execute(
                "INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    ordinal,
                    f"chunk:{work_id}",
                    f"document:{work_id}",
                    work_id,
                    work_id * 64,
                    f"{work_id}.sqlite",
                    text_hash(text),
                    "[1]",
                    "[]",
                    text,
                ),
            )
            for table in ("fts_words", "fts_trigrams"):
                db.execute(f"INSERT INTO {table}(rowid,text) VALUES (?,?)", (ordinal, text))
    np.save(root / "vectors.npy", np.asarray(vectors, dtype=np.float32))
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "status": "complete_not_selected",
                "profile": PROFILE["id"],
                "rows": len(rows),
                "vector_dimension": 2,
                "database_sha256": sha256(root / "index.sqlite"),
                "vectors_sha256": sha256(root / "vectors.npy"),
            }
        )
    )
    return LiteratureSearchIndex(root)


@pytest.fixture
def library(tmp_path):
    linguistic, statistical = "linguistic-concepts", "statistical-analysis"
    records = [
        ("a", "P2", [linguistic], "kinship kinship", 1.0),
        ("b", "P3", [statistical], "kinship", 0.95),
        ("c", "U", [linguistic, statistical], "kinship other context", 0.9),
        ("d", "P1", ["agents-collaboration"], "kinship", 0.85),
        ("e", "P1", [linguistic], "kinship", 0.8),
        ("f", "P1", [linguistic], "kinship other context and detailed discussion", 0.7),
        ("g", None, [], "kinship", 0.99),
    ]
    # Isolated fixture opens the real index/readers; release locking itself has separate tests.
    kb = LiteratureKnowledgeBase.__new__(LiteratureKnowledgeBase)
    kb.root = tmp_path
    kb._chunks = tmp_path / "chunks"
    kb._chunks.mkdir()
    kb.index = _index(tmp_path / "search", [(w, t, s) for w, _, _, t, s in records])
    kb.release = {"chunks": {"sha256": "fixture"}}
    kb.folder = tmp_path / "search"
    kb._catalog_path = tmp_path / "catalog.sqlite"
    kb._search_files = True, True
    kb.catalog = sqlite3.connect(tmp_path / "catalog.sqlite")
    kb.catalog.row_factory = sqlite3.Row
    create_catalog(kb.catalog)
    kb.catalog.execute("INSERT INTO version_selection_batches VALUES ('fixture','{}','{}')")
    kb.catalog.execute("INSERT INTO curation_batches VALUES ('fixture','hash','today','{}')")
    kb.documents = {}
    for work_id, priority, categories, text, _similarity in records:
        document_id, chunk_id = f"document:{work_id}", f"chunk:{work_id}"
        kb.catalog.execute(
            "INSERT INTO works VALUES (?,?)",
            (
                work_id,
                json.dumps(
                    {
                        "title": f"Study {work_id}",
                        "authors": ["Researcher"],
                    }
                ),
            ),
        )
        kb.catalog.execute(
            "INSERT INTO work_selections VALUES (?,?,?,'active','fixture')",
            (
                work_id,
                work_id,
                document_id,
            ),
        )
        kb.catalog.execute(
            "INSERT INTO documents (document_id, work_id, sha256, source_path, title, authors, "
            "year, doi, venue, canonical_document_id, status, document_type, metadata_json, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,'indexed','pdf','{}','','')",
            (
                document_id,
                work_id,
                work_id * 64,
                f"{work_id}.pdf",
                f"Study {work_id}",
                '["Researcher"]',
                2026,
                None,
                "Example Journal",
                document_id,
            ),
        )
        if priority is not None:
            classification = {
                "categories": categories,
                "priority": priority,
                "reason": f"Assessment {work_id}",
                "basis": ["catalogue review"],
                "standard_version": "0.4.1",
            }
            kb.catalog.execute(
                "INSERT INTO work_classifications VALUES (?,?,?,?)",
                (
                    work_id,
                    "fixture",
                    priority,
                    json.dumps(classification),
                ),
            )
            kb.catalog.executemany(
                "INSERT INTO work_classification_categories VALUES (?,?)",
                ((work_id, category) for category in categories),
            )
        shard = kb._chunks / f"{work_id}.sqlite"
        with sqlite3.connect(shard) as db:
            db.executescript(
                "CREATE TABLE chunks(id TEXT,payload TEXT);"
                "CREATE TABLE units(id TEXT,payload TEXT);"
            )
            block = {
                "id": chunk_id,
                "document_id": document_id,
                "search_text": text,
                "pages": [1],
                "section_path": [],
                "policy": "prose-only-v4",
                "related": [],
                "previous_id": None,
                "next_id": None,
            }
            db.execute("INSERT INTO chunks VALUES (?,?)", (chunk_id, json.dumps(block)))
            db.execute(
                "INSERT INTO units VALUES (?,?)",
                (
                    f"unit:{work_id}",
                    json.dumps(
                        {
                            "id": f"unit:{work_id}",
                            "page": 1,
                            "text": text,
                        }
                    ),
                ),
            )
        kb.documents[document_id] = {
            "document_id": document_id,
            "work_id": work_id,
            "file_sha256": work_id * 64,
            "relative_path": str(shard.relative_to(tmp_path)),
            "sqlite_sha256": sha256(shard),
            "counts": {"prose_blocks": 1},
        }
    kb.catalog.commit()
    (tmp_path / "current.json").write_text('{"fixture":true}')
    kb._pointer = (tmp_path / "current.json").read_bytes()
    kb._catalog_stat = kb._catalog_signature()
    kb._catalog_version = kb.catalog.execute("PRAGMA data_version").fetchone()[0]
    kb._readers = OrderedDict()
    try:
        yield kb
    finally:
        kb.close()


def _search(kb, mode, **kwargs):
    if mode == "lexical":
        return kb.lexical("kinship", **kwargs)
    return kb.hybrid("kinship", np.array([1, 0]), **kwargs)


def _works(hits):
    return [hit["source"]["work_id"] for hit in hits]


def test_catalogue_category_or_intersects_work_selection_and_stable_order(library):
    assert [w["work_id"] for w in library.catalogue()] == list("abcdefg")
    selected = library.catalogue(
        categories=["linguistic-concepts", "statistical-analysis"], work_ids=["b", "e", "d"]
    )
    assert [w["work_id"] for w in selected] == ["b", "e"]
    assert selected[0]["classification"]["basis"] == ["catalogue review"]
    assert [w["work_id"] for w in library.catalogue("Study e", "P1")] == ["e"]
    for kwargs in ({"categories": []}, {"work_ids": []}, {"work_ids": ["missing"]}):
        assert library.catalogue(**kwargs) == []
    with pytest.raises(ValueError, match="priority"):
        library.catalogue(priority="P0")


@pytest.mark.parametrize("mode", ["lexical", "hybrid"])
def test_priority_is_explicit_and_intersects_scope(library, mode):
    assert _works(_search(library, mode, limit=1, categories=["linguistic-concepts"])) == ["a"]
    assert _works(_search(library, mode, categories=["linguistic-concepts"], priority="P1")) == [
        "e",
        "f",
    ]
    assert _works(_search(library, mode, priority="P3")) == ["b"]
    assert _search(library, mode, priority="P3", work_ids=["e"]) == []
    with pytest.raises(ValueError, match="priority"):
        _search(library, mode, priority="P0")


@pytest.mark.parametrize("mode", ["lexical", "hybrid"])
def test_scope_intersection_empty_and_unknown_categories(library, mode):
    hits = _search(
        library,
        mode,
        categories=["linguistic-concepts", "statistical-analysis"],
        work_ids=["b", "e", "d"],
    )
    assert _works(hits) == ["b", "e"]
    for kwargs in (
        {"categories": []},
        {"work_ids": []},
        {"work_ids": ["missing"]},
        {"categories": ["statistical-analysis"], "work_ids": ["e"]},
    ):
        assert _search(library, mode, **kwargs) == []
    with pytest.raises(ValueError, match="category"):
        _search(library, mode, categories=["unknown"])
    with pytest.raises(ValueError, match="category"):
        library.catalogue(categories=["unknown"])


@pytest.mark.parametrize("mode", ["lexical", "hybrid"])
def test_no_p1_scope_only_searches_once_and_other_grades_remain_retrievable(
    library, mode, monkeypatch
):
    calls = []
    search = getattr(library.index, mode)

    def tracked(*args, **kwargs):
        calls.append(kwargs["work_ids"])
        return search(*args, **kwargs)

    monkeypatch.setattr(library.index, mode, tracked)
    assert set(_works(_search(library, mode, categories=["statistical-analysis"]))) == {"b", "c"}
    assert calls == [["b", "c"]]
    calls.clear()
    assert set(_works(_search(library, mode))) == set("abcdefg")
    assert calls == [None]


def test_source_classification_on_hit_and_reading_preserves_text_identity(library):
    ordinal = next(i for i in range(7) if library.index.get(i)["work_id"] == "e")
    values = [
        library.hit(ordinal),
        library.read("document:e", "chunk:e"),
        library.reading_context("document:e", "unit:e"),
        library.contents("document:e"),
    ]
    for value in values:
        assert value["source"]["classification"] == {
            "categories": ["linguistic-concepts"],
            "priority": "P1",
            "reason": "Assessment e",
        }
        assert value["source"]["file_sha256"] == "e" * 64
        assert value["source"]["venue"] == "Example Journal"
    assert values[0]["hit"]["text"] == values[1]["content"]["hit"]["search_text"]
    assert library.hit(6)["source"]["classification"] == {}


@pytest.mark.parametrize("mode", ["lexical", "hybrid"])
def test_grouped_candidates_fetch_only_returned_texts(library, mode, monkeypatch):
    reads = []
    read = library.index.get

    def tracked(ordinal):
        reads.append(ordinal)
        return read(ordinal)

    monkeypatch.setattr(library.index, "get", tracked)
    hits = _search(library, mode, limit=2, group_by="work")
    assert len(hits) == 2
    assert reads == [hit["hit"]["ordinal"] for hit in hits]


def test_equal_dense_scores_are_stable_at_cutoff_and_extreme_scales(tmp_path):
    rows = [(str(i), "kinship", 1.0 if i % 3 else 0.0) for i in range(150)]
    with _index(tmp_path / "search", rows) as index:
        for scale in (1, 1e-38, 1e35):
            q = np.array([scale, 0], dtype=np.float32)
            assert index.dense(q, 3) == [(1, 1.0), (2, 1.0), (4, 1.0)]
            assert index.dense(q, 30)[:3] == index.dense(q, 3)
        with pytest.raises(ValueError, match="Zero"):
            index.dense(np.zeros(2))


def test_index_filters_before_each_channel_top_k_and_reads_only_selected_vectors(tmp_path):
    rows = [(f"outside-{i}", "kinship", 1.0) for i in range(130)]
    rows.append(("target", "kinship " + "context " * 100, 0.1))
    with _index(tmp_path / "search", rows) as index:
        vector = np.array([1, 0])
        assert index.dense(vector, 1)[0][0] != 130
        assert index.lexical("kinship", 1)[0][0] != 130
        assert index.hybrid("kinship", vector, 1)[0]["ordinal"] != 130
        original, accessed = index.vectors, []

        class SelectedVectors:
            def __len__(self):
                return len(original)

            def __getitem__(self, key):
                accessed.extend(np.asarray(key).tolist())
                return original[key]

        index._vectors = SelectedVectors()
        assert index.dense(vector, 1, work_ids=["target"])[0][0] == 130
        assert accessed == [130]
        assert index.lexical("kinship", 1, work_ids=["target"])[0][0] == 130
        assert index.hybrid("kinship", vector, 1, work_ids=["target"])[0]["ordinal"] == 130
        assert index.dense(vector, work_ids=[]) == []
        assert index.lexical("kinship", work_ids=[]) == []
        assert index.hybrid("kinship", vector, work_ids=[]) == []


def test_rerank_preserves_identity_metadata_and_scores_bound_text(library):
    hits = library.hybrid("kinship", np.array([1, 0]), limit=3)
    original = json.loads(json.dumps(hits))
    calls = []

    def score(query, documents, *, instruction):
        calls.append((query, documents, instruction))
        return [0.1, 0.9, 0.9]

    ranked = library.rerank("question", hits, score, instruction="Assess evidence.")
    assert calls == [("question", [h["hit"]["text"] for h in hits], "Assess evidence.")]
    assert hits == original
    assert [h["hit"] for h in ranked] == [hits[i]["hit"] for i in [1, 2, 0]]
    for item in ranked:
        old = next(h for h in hits if h["hit"] == item["hit"])
        assert item["source"] is old["source"]
        assert item["context"] is old["context"]
        assert all(item["ranking"][k] == v for k, v in old["ranking"].items())
    assert [h["ranking"]["relevance_score"] for h in ranked] == [0.9, 0.9, 0.1]


@pytest.mark.parametrize(
    "scores", [[], [1], [1, 2, 3], [float("nan"), 1], [1, float("inf")], [[1], [2]], [None, "bad"]]
)
def test_rerank_rejects_bad_score_count_or_values(library, scores):
    hits = library.lexical("kinship", limit=2)
    with pytest.raises(ValueError, match="Reranker score"):
        library.rerank("q", hits, lambda *args, **kwargs: scores)


def test_rerank_empty_hits_does_not_call_scorer(library):
    def score(*args, **kwargs):
        raise AssertionError("No model call for empty candidates")

    assert library.rerank("q", [], score) == []


@pytest.mark.parametrize("mode", ["lexical", "hybrid"])
def test_p1_is_a_soft_preference_not_a_reserved_result_set(library, mode):
    all_works = _works(_search(library, mode, prefer_p1=True))
    assert all_works[0] == "a"
    assert set(all_works) == set("abcdefg")
    assert _works(_search(library, mode, limit=1, prefer_p1=True)) == ["a"]
    assert set(_works(_search(library, mode, priority="P1", prefer_p1=True))) == set("def")
