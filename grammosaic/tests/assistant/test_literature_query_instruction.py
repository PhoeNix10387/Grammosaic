"""Literature search uses its own instruction on the shared measurement encoder."""

from pathlib import Path
from types import SimpleNamespace

from research_literature.search.profile import PROFILE
from research_literature.search.qwen import QwenEncoder

from grammosaic.assistant.tasks.retrieval import Retrieval
from grammosaic.assistant.tools.handlers.literature import LiteratureTools
from grammosaic.assistant.variables.retrieval_profile import VARIABLE_INSTRUCTION


def test_literature_hybrid_does_not_contaminate_shared_variable_encoder():
    encoder = QwenEncoder.__new__(QwenEncoder)
    encoder.profile = PROFILE
    encoder.instruction = VARIABLE_INSTRUCTION
    encoder.documents = lambda texts: texts
    calls = []
    service = Retrieval(SimpleNamespace(runtime_root=Path(".")))
    service._encoder = encoder
    hit = {"source": {"title": "Book", "pdf_path": "/local/book.pdf"}, "hit": {"ordinal": 1}}

    def rank(*, vector, trace, **kwargs):
        trace.update(channels=["lexical", "semantic"], status="matches")
        calls.append({**kwargs, "vector": vector()})
        return [hit]

    library = SimpleNamespace(release={}, hybrid=rank)
    host = SimpleNamespace(retrieval_service=lambda: service, library=lambda: library)
    arguments = {"query": "possession", "limit": 5}
    args = SimpleNamespace(
        query=arguments["query"], model_dump=lambda: {**arguments, "prefer_p1": False}
    )

    before = encoder.encode("possession")
    result = LiteratureTools.hybrid(host, None, args)
    after = encoder.encode("possession")

    assert result == {
        "items": [{"source": {"title": "Book"}, "hit": hit["hit"]}],
        "retrieval": {"channels": ["lexical", "semantic"], "status": "matches"},
    }
    assert "pdf_path" in hit["source"]
    assert calls == [
        {
            **arguments,
            "prefer_p1": False,
            "vector": f"Instruct: {PROFILE['instruction']}\nQuery: possession",
        }
    ]
    assert before == after == f"Instruct: {VARIABLE_INSTRUCTION}\nQuery: possession"
    assert encoder.instruction == VARIABLE_INSTRUCTION


def test_independent_embedding_revisions_choose_the_correct_model(tmp_path, monkeypatch):
    from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE

    loaded = []

    def model(cache, *, reranker, profile, on_stage):
        revision = profile["embedding"]["revision"]
        loaded.append(revision)
        return SimpleNamespace(encode=lambda query, *, instruction: (revision, instruction))

    monkeypatch.setattr("research_literature.search.qwen.QwenEncoder", model)
    monkeypatch.setitem(PROFILE["embedding"], "revision", "literature-only")
    service = Retrieval(SimpleNamespace(runtime_root=tmp_path, models_root=tmp_path))
    for _ in range(2):
        assert service.literature_vector("question") == ("literature-only", PROFILE["instruction"])
        service.encoder()
    assert loaded == ["literature-only", VARIABLE_PROFILE["embedding"]["revision"]]
    assert loaded[0] != loaded[1]
