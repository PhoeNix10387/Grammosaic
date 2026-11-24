import json
from unittest.mock import patch

import numpy as np
import pytest

from grammosaic.assistant.variables import index as variable_index
from grammosaic.assistant.variables.index import (
    TEXT_POLICY,
    VariableIndex,
    fuse,
    read_cards,
    sha256,
    split_text,
)
from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE as PROFILE
from grammosaic.assistant.variables.search import build_foundation_lexical
from tests.fixtures.assistant.discovery import Catalog as BaseCatalog


class Catalog(BaseCatalog):
    """Basic definitions plus explicitly separate chapter background."""

    def discovery_records(self, kind):
        records = list(super().discovery_records(kind))
        if kind == "sections":
            records.extend(
                [
                    {
                        "section_id": "gb-summary",
                        "text": (
                            "Possessive construction distinction. Present inalienable possession"
                        ),
                        "content_role": "definition",
                        "heading_path": ["Summary"],
                    },
                    {
                        "section_id": "wals-definition",
                        "text": "Gender classification.",
                        "content_role": "definition",
                        "heading_path": ["Definition"],
                    },
                ]
            )
        if kind == "links":
            records.extend(
                [
                    {
                        "section_id": sid,
                        "measurement_id": mid,
                        "relation": "direct_description",
                        "scope": "measurement",
                    }
                    for sid, mid in [
                        ("gb-summary", "grambank:variable:GB059"),
                        ("wals-definition", "wals:variable:59"),
                    ]
                ]
            )
        return records


def fixture_index(tmp_path, catalog=None):
    build_foundation_lexical(catalog or Catalog(), tmp_path / "lexical.sqlite")
    entries = read_cards(tmp_path / "lexical.sqlite")
    rows = [
        {"entry_index": i, "start": 0, "end": len(text), "tokens": len(text)}
        for i, (_, _, text) in enumerate(entries)
    ]
    (tmp_path / "rows.json").write_text(json.dumps(rows))
    (tmp_path / "plan.json").write_text("{}")
    vectors = np.zeros((len(rows), 2560), dtype=np.float32)
    vectors[:, 0] = 1
    np.save(tmp_path / "vectors.npy", vectors)
    manifest = {
        "profile": PROFILE,
        "text_policy": TEXT_POLICY,
        "entries": len(entries),
        "chunks": len(rows),
        "release": "test",
        "lexical_sha256": sha256(tmp_path / "lexical.sqlite"),
        "files": {
            n: sha256(tmp_path / n)
            for n in ("lexical.sqlite", "rows.json", "plan.json", "vectors.npy")
        },
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return VariableIndex(tmp_path)


class Encoder:
    def encode(self, query):
        result = np.zeros(2560, dtype=np.float32)
        result[0] = 1
        return result


def test_chunking_preserves_every_character():
    text = "é领属.\n\n" * 27
    spans = list(split_text(text, lambda s, **kw: {"input_ids": list(s)}, max_tokens=9))
    assert "".join(text[s["start"] : s["end"]] for s in spans) == text
    assert all(s["tokens"] <= 9 for s in spans)


def test_aggregation_and_read_refs(tmp_path):
    index = fixture_index(tmp_path)
    hits = index.search("possession", Encoder())
    assert len(hits) == 2
    assert hits[0]["card"]["id"] == "grambank:GB059"
    assert hits[0]["matches"][0]["read"]
    assert len(index.search("x", Encoder(), database="wals")) == 1
    assert index.search(" ", Encoder()) == []
    assert fuse({"codes": ["a", "a", "a", "b"]}) == fuse({"codes": ["a", "b"]})


def test_exact_does_not_need_encoder(tmp_path):
    assert (
        fixture_index(tmp_path).search("semantic description", None, keywords="GB059")[0]["method"]
        == "exact"
    )


def test_corrupt_release_is_rejected(tmp_path):
    fixture_index(tmp_path)
    (tmp_path / "rows.json").write_text("[]")
    with pytest.raises(ValueError, match="checksum"):
        VariableIndex(tmp_path)


def test_invalid_query_vectors_are_rejected(tmp_path):
    class BadEncoder:
        def encode(self, query):
            return np.zeros(2560, dtype=np.float32)

    with pytest.raises(ValueError, match="normalized"):
        fixture_index(tmp_path).search("x", BadEncoder())


def test_optional_codebook_does_not_add_a_semantic_ranking_vote(tmp_path):
    # Both definitions have equal vector scores. Extra source codebooks
    # must not create an additional ranking vote.
    hits = fixture_index(tmp_path).search("zznoquerytermzz", Encoder())
    assert hits[0]["score"] == pytest.approx(1 / 61)
    assert hits[1]["score"] == pytest.approx(1 / 62)


def test_code_span_packing_preserves_category_boundaries_and_context():
    from grammosaic.assistant.variables.index import model_text, split_entry

    entry = {
        "text": "Code: 1\nMeaning: present\n\nCode: 2\nMeaning: absent",
        "context": "Measurement: feature",
    }

    def tokenizer(s, **kw):
        return {"input_ids": list(s)}

    spans = list(split_entry(entry, tokenizer, max_tokens=52))
    assert "".join(entry["text"][s["start"] : s["end"]] for s in spans) == entry["text"]
    assert len(spans) == 2
    assert all(model_text(entry, s).startswith("Measurement: feature") for s in spans)
    assert all(s["tokens"] <= 52 for s in spans)


def test_code_packing_prefers_category_boundary_before_next_sentence():
    from grammosaic.assistant.variables.index import split_entry

    first = "Code: 1\nMeaning: first category. More detail.\n\n"
    second = "Code: 2\nMeaning: second category. More detail."
    entry = {"text": first + second, "channel": "codes", "context": "Measurement: sample"}

    def tokenizer(text, **kwargs):
        return {"input_ids": list(text)}

    # Plenty of room for a sentence inside category two, but not all of it.
    spans = list(split_entry(entry, tokenizer, max_tokens=100))
    assert entry["text"][spans[0]["start"] : spans[0]["end"]] == first
    assert entry["text"][spans[1]["start"] : spans[1]["end"]] == second


@pytest.mark.parametrize("reranked", [False, True])
def test_source_excerpts_are_materialized_only_for_returned_measurements(tmp_path, reranked):
    index = fixture_index(tmp_path)

    # No lexical hits: every match call must belong to the single returned card.
    class Reranker:
        def score(self, query, documents):
            return list(range(len(documents)))

    with patch.object(variable_index, "match", wraps=variable_index.match) as extract:
        hits = index.search(
            "zznoquerytermzz",
            Encoder(),
            limit=1,
            reranker=Reranker() if reranked else None,
        )
    assert len(hits) == 1
    assert extract.call_count == len(hits[0]["matches"])
    assert all(m["excerpt"] for m in hits[0]["matches"])


def test_loaded_cards_share_entry_payloads(tmp_path):
    index = fixture_index(tmp_path)
    assert all(entry is index.entries[eid] for eid, entry, _ in index.cards)


def test_source_role_overrides_database_heading_conventions():
    from grammosaic.assistant.variables.representation import section_channel

    assert section_channel({"content_role": "example", "heading_path": ["Procedure"]}) == "example"
    assert section_channel({"content_role": "definition"}) == "definition"
    assert section_channel({"heading_path": ["Summary"]}) == "section"


def test_semantic_recall_uses_only_explicit_keywords_and_one_final_rerank(tmp_path):
    from grammosaic.assistant.variables.search import VariableSearch

    index = fixture_index(tmp_path)
    encoded, reranked = [], []

    class RecordingEncoder(Encoder):
        def encode(self, query):
            encoded.append(query)
            return super().encode(query)

    class Reranker:
        def score(self, query, documents):
            reranked.append(query)
            # The WALS candidate loses recall, but must win final reranking.
            return [10 if "Gender classification." in text else 0 for text in documents]

    original = VariableSearch.lexical
    with patch.object(VariableSearch, "lexical", autospec=True, side_effect=original) as lexical:
        hits = index.search(
            "hypothetical measurement description",
            RecordingEncoder(),
            keywords="inalienable",
            rerank_query="original research concept",
            reranker=Reranker(),
        )
    lexical.assert_called_once()
    assert lexical.call_args.args[1] == "inalienable"
    assert encoded == ["hypothetical measurement description"]
    assert reranked == ["original research concept"]
    assert hits[0]["card"]["database"] == "wals"
    assert hits[0]["rerank_score"] > hits[1]["rerank_score"]
    assert hits[0]["score"] < hits[1]["score"]


def test_query_is_never_automatically_sent_to_bm25(tmp_path):
    from grammosaic.assistant.variables.search import VariableSearch

    index = fixture_index(tmp_path)
    with patch.object(VariableSearch, "lexical", side_effect=AssertionError("Unexpected BM25")):
        assert index.search("GB059", Encoder())
        assert index.search("inalienable", Encoder(), keywords=" ")


def test_repeated_spans_and_relations_do_not_add_ranking_votes(tmp_path):
    index = fixture_index(tmp_path)
    before = index.search("semantic measurement", Encoder(), keywords="inalienable")
    index.rows.extend([dict(row) for row in index.rows])
    index.vectors = np.concatenate([index.vectors, index.vectors])
    for eid, links in list(index.links.items()):
        index.links[eid] = links + [(mid, "additional_relation") for mid, _ in links]
    after = index.search("semantic measurement", Encoder(), keywords="inalienable")
    assert [(h["card"]["id"], h["score"]) for h in before] == [
        (h["card"]["id"], h["score"]) for h in after
    ]


def test_lexical_candidates_do_not_materialize_losing_excerpts(tmp_path):
    index = fixture_index(tmp_path)
    with patch.object(variable_index, "match", wraps=variable_index.match) as extract:
        hits = index.search("semantic description", Encoder(), keywords="inalienable", limit=1)
    assert extract.call_count == len(hits[0]["matches"])


def test_only_basic_definitions_receive_vectors_and_reranking(tmp_path):
    index = fixture_index(tmp_path)
    assert len(index.cards) == 2
    assert all(entry["channel"] == "definition" for _, entry, _ in index.cards)
    assert not any("Shared alienability" in text for _, _, text in index.cards)

    class Reranker:
        def score(self, query, documents):
            assert len(documents) == 2
            assert any("Gender classification." in t for t in documents)
            assert any("Possessive construction distinction." in t for t in documents)
            assert any("Present inalienable possession" in t for t in documents)
            assert all("Measurement:" in t for t in documents)
            assert not any("Shared alienability" in t for t in documents)
            return [1] * len(documents)

    hits = index.search("alienability", Encoder(), reranker=Reranker())
    assert hits[0]["method"] == "hybrid-reranked"


def test_reranking_visits_every_definition_span_even_when_unmatched(tmp_path):
    index = fixture_index(tmp_path)
    rows = []
    for row in index.rows:
        middle = row["end"] // 2
        rows.extend([{**row, "end": middle}, {**row, "start": middle}])
    index.rows = rows
    index.vectors = np.repeat(index.vectors, 2, axis=0)
    captured = []

    class Reranker:
        def score(self, query, documents):
            captured.extend(documents)
            return [1] * len(documents)

    index.search("unrelated semantic query", Encoder(), reranker=Reranker())
    assert len(captured) == len(rows)
    for eid, _entry, text in index.cards:
        expected = [
            text[r["start"] : r["end"]] for r in rows if index.cards[r["entry_index"]][0] == eid
        ]
        assert all(any(span in document for document in captured) for span in expected)


def test_basic_bm25_and_vector_have_one_vote_per_measurement(tmp_path):
    index = fixture_index(tmp_path)
    for ordinal, row in enumerate(index.rows):
        eid = index.cards[row["entry_index"]][0]
        strength = 0.8 if eid.startswith("wals:") else 0.2
        index.vectors[ordinal] = 0
        index.vectors[ordinal, :2] = [strength, np.sqrt(1 - strength**2)]
    hits = index.search("semantic concept", Encoder(), keywords="inalienable")
    assert hits[0]["card"]["database"] == "grambank"
    assert hits[0]["score"] == pytest.approx(1 / 61 + 1 / 62)
    assert hits[1]["score"] == pytest.approx(1 / 61)
