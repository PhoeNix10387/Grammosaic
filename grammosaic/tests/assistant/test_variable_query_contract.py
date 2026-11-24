"""The tool boundary preserves distinct retrieval inputs without rewriting them."""

from types import SimpleNamespace

from grammosaic.assistant.tools.contracts import SemanticQuery
from grammosaic.assistant.tools.handlers.variables import VariablesTools


def test_semantic_tool_forwards_keywords_and_original_concept_once():
    calls = []

    def retrieve(*args, **kwargs):
        calls.append((args, kwargs))
        return []

    tool = VariablesTools()
    tool.retrieval_service = lambda: SimpleNamespace(semantic=retrieve)
    value = tool.semantic(
        None,
        SemanticQuery(
            query="A measure of social rank distinctions",
            keywords="class differentiation social stratification",
            rerank_query="Social hierarchy, including non-hereditary differences",
        ),
    )
    assert value == {"items": []}
    assert calls == [
        (
            ("A measure of social rank distinctions", 10, True),
            {
                "keywords": "class differentiation social stratification",
                "rerank_query": "Social hierarchy, including non-hereditary differences",
            },
        )
    ]

    tool.semantic(None, SemanticQuery(query="A measure of social rank distinctions"))
    assert calls[-1][1] == {"keywords": None, "rerank_query": None}


def test_definition_ranking_and_source_read_survive_tool_translation():
    tool = VariablesTools()
    tool.variable_hit = lambda card: {"measurement": {"id": card["id"]}, "card": card}
    match = {
        "channel": "definition",
        "read": {
            "tool": "data_describe",
            "arguments": {"kind": "section", "identifier": "section-1"},
        },
    }
    ranking = {"method": "hybrid", "fused_rank": 1, "score": 0.75}
    result = tool.search_hit({"card": {"id": "wals:144A"}, "matches": [match], **ranking})
    assert result["ranking"] == ranking
    assert result["matches"][0] == {
        **match,
        "read": {
            "tool": "variables.source",
            "arguments": {"ids": ["wals:144A"], "section_id": "section-1"},
        },
    }
