"""Search summaries retain source identities and exact on-demand reads."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.tool_feedback import compact
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


@pytest.mark.parametrize("tool", ["variables.keyword", "variables.semantic"])
def test_variable_search_keeps_every_candidate_and_unexpanded_original_cards(tool):
    definitions = ["Original short definition", "d" * 400, "d" * 400 + " Original ending"]
    cards = [
        {
            "id": f"grambank:GB{index:03}",
            "database": "grambank",
            "source_snapshot": "original-snapshot",
            "source_table": "ParameterTable",
            "unit_of_record": "language",
            "field_role": "measurement",
            "parameter": {
                "ID": f"GB{index:03}",
                "Name": f"Original field {index}",
                "type": "binary",
                "Description": definitions[index % len(definitions)],
            },
            "documentation": {
                "definition_status": "present",
                "warnings": ["wiki_differs_from_cldf"],
                "source_files": [{"sha256": "pinned-file"}],
            },
            "codes": [{"ID": "1", "Name": f"Original code {index}"}],
            "context": {"original": True},
        }
        for index in range(12)
    ]
    saved = {
        "tool": tool,
        "status": "ok",
        "result_ref": "result:search",
        "data": {
            "items": [
                {
                    "measurement": {"id": card["id"], "sha256": str(index)},
                    "card": card,
                    "ranking": {"score": index},
                }
                for index, card in enumerate(cards)
            ]
        },
    }
    original = deepcopy(saved)
    view = compact(saved, candidate_read=True)
    assert len(view["data"]["items"]) == len(cards)
    assert "original definition" in view["data"]["reading_note"]
    ctx = SimpleNamespace(owner="owner", research_id="research", results={saved["result_ref"]: saved}, worker_scope=None)
    for index, item in enumerate(view["data"]["items"]):
        card = cards[index]
        assert item["measurement"] == original["data"]["items"][index]["measurement"]
        assert item["ranking"] == {"score": index}
        assert item["card"] == {
            "database": "grambank",
            "source_snapshot": "original-snapshot",
            "source_table": "ParameterTable",
            "unit_of_record": "language",
            "field_role": "measurement",
            "title": card["parameter"]["Name"],
            "source_scale": "binary",
            "definition_status": "present",
            "code_count": 1,
            "warnings": ["wiki_differs_from_cldf"],
        }
        expanded = {
            "tool": "evidence.result",
            "status": "ok",
            "result_ref": f"result:expanded-{index}",
            "input": {"result_ref": item["card_evidence_ref"]},
            "data": EvidenceTools().result(
                ctx, SimpleNamespace(result_ref=item["card_evidence_ref"])
            ),
        }
        assert compact(expanded, candidate_read=True)["data"]["value"] == card
        assert expanded["data"]["value"]["documentation"] == card["documentation"]
        assert expanded["data"]["value"]["codes"] == card["codes"]
    handles = EvidenceHandles()
    handles.register(saved)
    encoded = handles.encode(view)
    assert encoded["data"]["items"][-1]["card_evidence_ref"] == "E1.card12"
    assert handles.decode(encoded) == view
    assert saved == original


def test_variable_search_summary_recovers_installed_original_through_both_readers(tools):
    ctx = begin(tools)
    search = call(tools, ctx, "variables.keyword", query="inclusive exclusive").model_dump()
    original = deepcopy(ctx.results)
    handles = EvidenceHandles()
    handles.register(search)
    summary = handles.encode(compact(search, candidate_read=True))
    item = next(
        item for item in summary["data"]["items"] if item["measurement"]["id"] == "grambank:GB028"
    )
    card_ref = handles.decode(item["card_evidence_ref"])
    card = resolve(ctx.results, card_ref)
    assert card["id"] == "grambank:GB028"
    assert card == item["card"]
    assert {"parameter", "codes", "context", "description"}.isdisjoint(card)
    read = call(tools, ctx, "variables.read", ids=[item["measurement"]["id"]]).model_dump()
    definition = read["data"]["items"][0]["definition"]
    assert definition["definition"]
    assert definition["value_domain"]["categories"]
    shown = compact(read, candidate_read=True)["data"]["items"][0]
    assert shown["definition"]["definition"] == definition["definition"]
    assert resolve(ctx.results, shown["definition_ref"])["definition"] == definition
    expanded = call(tools, ctx, "evidence.result", result_ref=card_ref).model_dump()
    assert expanded["data"]["value"] == card
    directory = call(tools, ctx, "variables.source", ids=[card["id"]]).data["items"][0][
        "source_details"
    ]
    assert directory["sections"]
    assert all("text" not in section for section in directory["sections"])
    section_id = directory["sections"][0]["section_id"]
    section = call(tools, ctx, "variables.source", ids=[card["id"]], section_id=section_id)
    assert section.data["items"][0]["source_details"]["section"]["text"]
    assert all(ctx.results[ref] == value for ref, value in original.items())


def test_saved_variable_definition_collection_reread_keeps_item_refs_and_explicit_details(tools):
    ctx = begin(tools)
    saved = call(tools, ctx, "variables.read", ids=["wals:39A", "grambank:GB028"]).model_dump()
    original = deepcopy(saved)
    root = saved["result_ref"]
    items = saved["data"]["items"]
    detailed = compact(saved, candidate_read=True)["data"]["items"]
    expected_refs = [root + f"#/data/items/{index}" for index in range(len(items))]

    for suffix, path in [("", ("data", "items")), ("#/data", ("items",)), ("#/data/items", ())]:
        reread = call(tools, ctx, "evidence.result", result_ref=root + suffix).model_dump()
        view = compact(reread, candidate_read=True)["data"]
        summaries = view["value"]
        for key in path:
            summaries = summaries[key]
        assert "definition_ref" in view["reading_note"]
        assert [summary["measurement"] for summary in summaries] == [
            item["measurement"] for item in items
        ]
        assert [summary["definition_ref"] for summary in summaries] == expected_refs
        assert all("card" not in summary for summary in summaries)
        assert all("value_domain" not in summary["definition"] for summary in summaries)
        assert [s["definition"]["id"] for s in summaries] == [i["definition"]["id"] for i in items]

    for index, reference in enumerate(expected_refs):
        reread = call(tools, ctx, "evidence.result", result_ref=reference).model_dump()
        assert reread["data"]["value"] == items[index]
        reread_item = compact(reread, candidate_read=True)["data"]["value"]
        assert reread_item["definition"] == items[index]["definition"]
        assert detailed[index]["definition_ref"] == reference
        assert (
            reread_item["definition"]["value_domain"] == items[index]["definition"]["value_domain"]
        )
        assert "card" not in reread_item
    assert saved == original == ctx.results[root]


def test_literature_search_keeps_original_text_and_context_boundaries():
    context = {
        "hit": {
            "id": "chunk",
            "text": "Original text",
            "search_text": "Rendering",
            "block_type": "paragraph",
            "location_precision": "source-unit",
        },
        "reading_span": {"id": "span", "text": "Unexpanded section"},
        "chunks": [{"id": "other", "text": "Unexpanded body"}],
        "related_units": [{"id": "unit", "text": "Linked text"}],
        "context_relation": "structural, not verified semantic support",
        "deferred_read_ids": ["other"],
    }
    context["chunks"].insert(0, context["hit"])
    next_context = {**context, "hit": {"text": "Next passage", "page": 4}}
    for tool in ("literature.keyword", "literature.hybrid"):
        saved = {
            "tool": tool,
            "status": "ok",
            "result_ref": "result:search",
            "data": {
                "items": [
                    {
                        "hit": {"ordinal": 4, "text": "Rendering"},
                        "source": {"document_id": "doc", "file_sha256": "original"},
                        "context": context,
                        "ranking": {"score": 2},
                    },
                    {
                        "hit": {"ordinal": 5},
                        "source": {"document_id": "doc", "file_sha256": "original"},
                        "context": next_context,
                    },
                ]
            },
        }
        original = deepcopy(saved)
        view = compact(saved)["data"]
        item, following = view["items"]
        assert item["excerpt"] == "Original text"
        assert view["sources"] == [{"document_id": "doc", "file_sha256": "original"}]
        assert item["source_index"] == following["source_index"] == 0
        assert following["excerpt"] == "Next passage" and following["page"] == 4
        assert not {"ranking", "context", "hit"}.intersection(item)
        for index, shown in enumerate(view["items"]):
            assert resolve({saved["result_ref"]: saved}, shown["source_ref"]) == saved["data"]["items"][index]
        assert saved == original


def test_missing_field_prose_leads_to_published_coding_scope(tools):
    ctx = begin(tools)
    saved = call(tools, ctx, "variables.read", ids=["wals:86A", "grambank:GB065"]).model_dump()
    wals, grambank = compact(saved)["data"]["items"]
    assert not wals["definition"]["definition"]
    assert "source_directory_read" not in grambank
    action = wals["source_directory_read"]
    directory = call(tools, ctx, action["tool"], **action["arguments"]).data["items"][0]
    sections = directory["source_details"]["sections"]
    coding = next(s for s in sections if s["content_role"] == "coding")
    section = call(tools, ctx, "variables.source", ids=["wals:86A"], section_id=coding["section_id"])
    text = section.data["items"][0]["source_details"]["section"]["text"]
    assert "containing nouns" in text and "pronominal word" in text
    from grammosaic.app.report_narrative import literature_sources

    passage = section.result_ref + "#/data/items/0/source_details/section/text"
    reread = call(tools, ctx, "evidence.result", result_ref=passage)
    citation = tools._report_evidence(ctx, reread.result_ref)
    assert literature_sources([citation])[0][0] == [reread.result_ref]
    assert "https://wals.info/chapter/86" in literature_sources([citation])[0][1]
