from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest

from research_literature.errors import SemanticRetrievalUnavailable
from research_literature.search.profile import PROFILE
from research_literature.search.qwen import QwenEncoder


class Logits(np.ndarray):
    def float(self):
        return self

    def cpu(self):
        return self


class Tokenizer:
    def __call__(self, texts, **kwargs):
        assert kwargs == {"truncation": False, "add_special_tokens": False}
        return {"input_ids": [list(range(len(text))) for text in texts]}

    def convert_tokens_to_ids(self, token):
        return {"yes": 0, "no": 1}[token]


def fake_encoder():
    encoder = QwenEncoder.__new__(QwenEncoder)
    encoder.profile = PROFILE
    encoder.reranker = True
    encoder.instruction = "Assess source relevance."
    encoder.torch = SimpleNamespace(inference_mode=nullcontext)
    encoder.tokenizer = Tokenizer()
    batches = []

    def batch(texts, *, special):
        assert special is False
        batches.append(texts)
        return {"texts": texts}

    def model(*, texts, logits_to_keep, use_cache):
        assert logits_to_keep == 1 and use_cache is False
        values = np.zeros((len(texts), 1, 2)).view(Logits)
        for i, text in enumerate(texts):
            values[i, 0, 0] = len(text.split("<Document>:", 1)[1])
        return SimpleNamespace(logits=values)

    encoder._batch = batch
    encoder.model = model
    return encoder, batches


def test_length_batches_preserve_order_and_complete_content(monkeypatch):
    monkeypatch.setitem(PROFILE, "max_tokens", 2000)
    encoder, batches = fake_encoder()
    documents = ["LONG" * 200, "short", "medium" * 40, "other"]
    scores = encoder.score("question", documents)
    assert scores == [scores[1] + len(d) - len(documents[1]) for d in documents]
    assert len(batches) < len(documents)
    assert all(max(map(len, batch)) * len(batch) <= 2000 for batch in batches)
    texts = [text for batch in batches for text in batch]
    for document in documents:
        assert sum(f"<Document>: {document}<|im_end|>" in t for t in texts) == 1
    assert all("<Query>: question" in text for text in texts)


def test_long_documents_are_kept_as_singletons(monkeypatch):
    monkeypatch.setitem(PROFILE, "max_tokens", 2000)
    encoder, batches = fake_encoder()
    encoder.score("q", ["x" * 1000, "y" * 1100])
    assert list(map(len, batches)) == [1, 1]


def test_batch_size_is_bounded():
    encoder, batches = fake_encoder()
    encoder.score("q", [str(i) for i in range(19)])
    assert list(map(len, batches)) == [8, 8, 3]


def test_empty_input_does_not_call_model():
    encoder, batches = fake_encoder()
    assert encoder.score("q", []) == []
    assert batches == []


@pytest.mark.parametrize("bad_score", [np.nan, np.inf])
def test_reranker_rejects_the_whole_batch_when_one_score_is_invalid(bad_score):
    encoder, _ = fake_encoder()
    encoder.torch.OutOfMemoryError = MemoryError
    run = encoder.model

    def model(**kwargs):
        output = run(**kwargs)
        output.logits[0, 0, 0] = bad_score
        return output

    encoder.model = model
    with pytest.raises(SemanticRetrievalUnavailable, match="non-finite score"):
        encoder.score("q", ["first", "second"])


def test_overlong_input_is_rejected_without_truncation(monkeypatch):
    monkeypatch.setitem(PROFILE, "max_tokens", 500)
    encoder, batches = fake_encoder()
    with pytest.raises(ValueError, match="no silent truncation"):
        encoder.score("q", ["short", "x" * 501])
    assert batches == []


def test_score_instruction_override_has_no_side_effect():
    encoder, batches = fake_encoder()
    encoder.score("q", ["document"], instruction="Use the caller instruction.")
    assert "<Instruct>: Use the caller instruction." in batches[0][0]
    encoder.score("q", ["document"])
    assert "<Instruct>: Assess source relevance." in batches[1][0]
    assert encoder.instruction == "Assess source relevance."


def test_standalone_import_does_not_import_models_or_grammosaic():
    import subprocess
    import sys

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from research_literature.search.qwen import QwenEncoder; "
            "assert 'torch' not in sys.modules; "
            "assert 'transformers' not in sys.modules; "
            "assert 'grammosaic' not in sys.modules",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_query_cli_help_is_cold_import():
    import subprocess
    import sys

    code = """
import runpy
import sys
sys.argv = ["query_search_index", "--help"]
try:
    runpy.run_module("research_literature.commands.query_search_index", run_name="__main__")
except SystemExit as exc:
    assert exc.code == 0
assert "torch" not in sys.modules
assert "transformers" not in sys.modules
assert "grammosaic" not in sys.modules
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "--rerank" in result.stdout


@pytest.mark.parametrize("rerank", [False, True])
def test_query_cli_reranking_is_explicit(monkeypatch, capsys, rerank):
    import json
    import runpy
    import sys

    from research_literature.search import knowledge_base, qwen

    calls = []
    hit = {
        "hit": {"ordinal": 0, "chunk_id": "c", "document_id": "d", "pages": [1], "text": "source"},
        "source": {"title": "Study"},
        "ranking": {"rrf_score": 0.1, "dense_rank": 1, "bm25_rank": 1},
    }

    class Encoder:
        def __init__(self, cache, *, reranker=False):
            calls.append(reranker)

        def encode(self, query):
            return [1.0]

        def score(self, *args, **kwargs):
            return [0.8]

    class Library:
        def __init__(self, root):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def hybrid(self, query, vector, limit, **options):
            assert options == {"group_by": "passage", "chapter_id": None}
            assert vector() == [1.0]
            return [hit]

        def rerank(self, query, hits, scorer):
            assert hits == [hit]
            return [hit | {"ranking": hit["ranking"] | {"relevance_score": scorer()[0]}}]

    monkeypatch.setattr(knowledge_base, "LiteratureKnowledgeBase", Library)
    monkeypatch.setattr(qwen, "QwenEncoder", Encoder)
    monkeypatch.setattr(
        sys, "argv", ["query_search_index", "question"] + (["--rerank"] if rerank else [])
    )
    runpy.run_module("research_literature.commands.query_search_index", run_name="__main__")
    result = json.loads(capsys.readouterr().out)[0]
    assert calls == ([False, True] if rerank else [False])
    assert ("relevance_score" in result) is rerank
    if rerank:
        assert result["relevance_score"] == 0.8


def test_cli_returns_structural_hits_without_inventing_ordinals_or_pages():
    from research_literature.commands.query_search_index import record

    unit = {"unit_id": "unit:map", "document_id": "book", "text": "Value labels"}
    chapter = {"id": "81", "title": "Word order"}
    match = record(
        {
            "hit": unit,
            "source": {"title": "Atlas", "chapter": chapter},
            "ranking": {"match": "measurement", "scope": "measurement"},
        }
    )
    assert match["unit_id"] == unit["unit_id"] and match["chapter"] == chapter
    assert not {"ordinal", "pages", "chunk_id", "dense_rank"} & match.keys()
