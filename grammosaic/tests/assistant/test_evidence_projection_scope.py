"""A receipt and the literal values at its addresses need different presentation."""

from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.evidence_readings import resolve


def original(tool, data):
    return {"tool": tool, "result_ref": "result:source", "status": "ok", "data": data}


def read(source, pointer, *, lookup=True):
    saved = {source["result_ref"]: source}
    reference = source["result_ref"] + ("#" + pointer if pointer else "")
    receipt = {
        "tool": "evidence.result",
        "result_ref": "result:read",
        "status": "ok",
        "input": {"result_ref": reference},
        "object_ref": reference,
        "data": {"value": resolve(saved, reference)},
    }
    return compact(receipt, candidate_read=True, result_lookup=saved.get if lookup else None)


@pytest.mark.parametrize("lookup", [True, False])
@pytest.mark.parametrize(
    "raw",
    [
        {"tool": ["code.execute"]},
        {"tool": "workspace.reference", "data": {"value": "word"}},
        {"tool": "code.artifact", "result_ref": "result:source"},
        {"items": [{"measurement": "A", "definition": 1}]},
        [{"measurement": "A", "definition": {}, "source_path": "81A", "pdf_path": "ch. 3"}],
        {"measurement": "A", "card": {}, "source_path": "81A"},
        {"parameter": {}, "codes": [], "context": {"chapter_text": "Original text"}},
        original("research.ask", {"value": {"id": "question"}}) | {"input": {"text": "literal"}},
    ],
)
def test_original_data_never_becomes_a_tool_projection(raw, lookup):
    source = original("code.artifact", {"value": {"part": raw}})
    before = deepcopy(source)
    assert read(source, "/data/value/part", lookup=lookup)["data"] == {"value": raw}
    assert source == before


def test_only_an_addressed_whole_receipt_gets_the_original_tool_view():
    source = original("research.ask", {"value": {"id": "q"}})
    source["input"] = {"text": "Original question"}
    assert read(source, "")["data"]["value"] == compact(source)
    for request in ({}, {"result_ref": "result:other"}):
        missing = {"tool": "evidence.result", "input": request, "data": {"value": source}}
        assert compact(missing) == missing


def test_projection_needs_the_issuing_tool_as_well_as_the_location():
    items = [{"measurement": {"id": "v"}, "definition": {"id": "v", "definition": "wording"}}]
    for location in ("/data", "/data/items"):
        directory = read(original("variables.read", {"items": items}), location)["data"]
        assert "definition_ref" in directory["reading_note"]
        expected = items if location.endswith("items") else {"items": items}
        assert (
            read(original("evidence.sources", {"items": items}), location)["data"]["value"]
            == expected
        )
        selected = read(original("variables.read", {"items": items}), location, lookup=False)
        assert selected["data"]["value"] == expected


@pytest.mark.parametrize(
    "tool", ["variables.keyword", "variables.semantic", "variables.source.search"]
)
def test_only_search_hit_and_card_project_the_original_chapter(tool):
    card = {"parameter": {}, "codes": [], "context": {"chapter_text": "Original wording"}}
    hit = {"measurement": {"id": "v"}, "card": card, "ranking": {"nested": card}}
    source = original(tool, {"items": [hit]})
    for path in ("/data/items/0", "/data/items/0/card"):
        result = read(source, path)["data"]["value"]
        shown = result.get("card", result)
        assert "chapter_text" not in shown["context"]
        assert resolve({source["result_ref"]: source}, shown["context"]["chapter_read"]) == (
            "Original wording"
        )
    nested = read(source, "/data/items/0/ranking/nested")["data"]
    assert nested == {"value": card}
    assert (
        read(source, "/data/items/0/card/context/chapter_text")["data"]["value"]
        == "Original wording"
    )


def test_fact_ids_belong_to_the_archived_analysis_reader():
    facts = [{"pointer": "/estimates/0", "source_path": "table 1"}]
    pointer = "/data/value/facts"
    archived = read(original("analysis.result", {"value": {"facts": facts}}), pointer)
    assert archived["data"]["value"][0]["id"] == "result:source#/data/value/estimates/0"
    other = read(original("workspace.read", {"value": {"facts": facts}}), pointer)
    assert other["data"]["value"] == facts
