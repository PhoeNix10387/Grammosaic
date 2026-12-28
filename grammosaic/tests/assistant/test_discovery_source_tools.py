"""Discovery results preserve exact, directly callable source read locations."""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from grammosaic.assistant.tools.handlers.variables import VariableSourceRead, VariablesTools
from grammosaic.assistant.variables.discovery import definition


def test_lightweight_search_hit_binds_reference_and_section_read():
    tool = VariablesTools()
    identity = "wals:144A"
    reference = {"id": identity, "sha256": "a" * 64}
    tool.evidence = SimpleNamespace(cards={identity: reference})
    card = {"id": identity, "measurement_id": "wals:variable:144A", "name": "Order", "read": {}}
    hit = tool.search_hit(
        {
            "card": card,
            "matches": [
                {
                    "channel": "definition",
                    "content_role": "definition",
                    "scope": "chapter",
                    "relation": "shared_context",
                    "excerpt": "Original source words",
                    "read": {
                        "tool": "data_describe",
                        "arguments": {
                            "kind": "section",
                            "identifier": "wals:section:144:2",
                            "database": "wals",
                        },
                    },
                }
            ],
            "method": "lexical",
            "score": 0.1,
        }
    )
    assert hit["measurement"] == reference
    assert hit["card"]["measurement_id"] == hit["measurement"]["id"]
    assert card["measurement_id"] == "wals:variable:144A"
    assert hit["card"]["read"] == {"tool": "variables.read", "arguments": {"ids": [identity]}}
    assert hit["matches"][0]["read"] == {
        "tool": "variables.source",
        "arguments": {"ids": [identity], "section_id": "wals:section:144:2"},
    }
    assert hit["matches"][0]["relation"] == "shared_context"
    assert hit["matches"][0]["content_role"] == "definition"
    assert hit["matches"][0]["scope"] == "chapter"
    assert hit["matches"][0]["excerpt"] == "Original source words"


def test_source_read_forwards_exact_selector():
    tool = VariablesTools()
    tool.evidence = SimpleNamespace(cards={"wals:144A": {"id": "wals:144A", "sha256": "a" * 64}})
    calls = []

    def details(identity, **selectors):
        calls.append((identity, selectors))
        return {"section": {"text": "Full original section"}}

    tool.service = SimpleNamespace(source_measurement_details=details)
    result = tool.read_variable_sources(
        None, VariableSourceRead(ids=["wals:144A"], section_id="section-1")
    )
    assert calls == [("wals:144A", {"document_id": None, "section_id": "section-1"})]
    assert result["items"][0]["source_details"]["section"]["text"] == "Full original section"


def test_each_source_directory_opens_its_own_text_and_keeps_citation_scope():
    from grammosaic.assistant.workflows.object_facts import scientific_facts
    from grammosaic.assistant.workflows.tool_feedback import compact
    from grammosaic.research.evidence_readings import resolve

    def receipt(items):
        return dict(tool="variables.source", status="ok", result_ref="result:original",
                    data={"items": items})

    records = []
    for identity in ("wals:37A", "wals:38A"):
        records.append(dict(measurement={"id": identity}, source_details={
            "documents": [{"title": "Shared title", "document_id": "doc-" + identity}],
            "sections": [{"section_id": "s-" + identity, "content_role": "coding",
                          "heading_path": ["Definition"], "content_sha256": "a" * 64}],
            "links": [{"relation": "shared_context", "scope": "chapter"}],
        }))
    for item in compact(receipt(records))["data"]["items"]:
        identity = item["measurement"]["id"]
        details = item["source_details"]
        assert details["links"][0]["scope"] == "chapter"
        for key, prefix in (("document", "doc-"), ("section", "s-")):
            read = details[key + "s"][0]["read"]
            assert read["tool"] == "variables.source"
            args = VariableSourceRead.model_validate(read["arguments"])
            assert args.ids == [identity] and getattr(args, key + "_id") == prefix + identity
    assert "read" not in records[0]["source_details"]["sections"][0]
    for number, record in enumerate(records):
        details = record["source_details"]
        details["bibliography"] = {"citation": f"Chapter {number}"}
        details["section"] = dict(details.pop("sections")[0], text=f"Original {number}." * 600)
    original = receipt(records)
    shown = compact(original)
    facts = scientific_facts(shown)["published_sources"]
    for index, item in enumerate(shown["data"]["items"]):
        details = item["source_details"]
        ref = facts[index]["text_read"]["arguments"]["result_ref"]
        complete = resolve({original["result_ref"]: original}, ref)
        assert details["section"]["text"] == complete == f"Original {index}." * 600
        assert facts[index]["source_ref"] == item["source_ref"]
        assert facts[index]["bibliography"]["citation"] == f"Chapter {index}"
        assert "Original " not in str(facts)


def test_source_directory_binds_scope_by_both_ids_and_retains_unmatched_relations():
    from grammosaic.assistant.workflows.literature_feedback import measurement_sources

    sections = [dict(document_id=doc, section_id="same") for doc in ("one", "two")]
    links = [{**part, "scope": "chapter", "relation": "shared_context"} for part in sections]
    details = {"sections": sections, "links": links[::-1]}
    raw = {"result_ref": "result:original", "data": {
        "items": [{"measurement": {"id": "wals:1A"}, "source_details": details}]
    }}

    def shown():
        return measurement_sources(raw)["data"]["items"][0]["source_details"]

    assert shown()["applies_to_all_sections"] == {"scope": "chapter", "relation": "shared_context"}
    links[0].update(scope="group", scope_basis={"variable_ids": ["1A", "1B"]})
    view = shown()
    assert "links" not in view and "applies_to_all_sections" not in view
    assert view["sections"][0]["section_link"]["scope_basis"]["variable_ids"] == ["1A", "1B"]
    assert view["sections"][1]["section_link"]["scope"] == "chapter"
    assert all("section_link" not in row and "read" not in row for row in sections)
    details["document"] = {"document_id": "one", "text": "Complete passage"}
    assert shown()["links"] == links[::-1] and shown()["document"]["text"] == "Complete passage"
    del details["document"]
    details["links"] = [links[0], links[0]]
    assert shown()["links"] == details["links"]
    details["links"] = [links[0], {**links[1], "document_id": "another"}]
    assert shown()["links"] == details["links"]


def test_source_selector_requires_one_measurement_and_one_body():
    for arguments in (
        {"ids": ["wals:1A", "wals:2A"], "section_id": "section-1"},
        {"ids": ["wals:1A"], "section_id": "section-1", "document_id": "document-1"},
    ):
        with pytest.raises(ValidationError):
            VariableSourceRead(**arguments)


def test_shared_chapter_is_not_a_measurement_definition():
    assert (
        definition({"context": {"chapter_text": "Background", "wiki": {"text": "Background"}}})
        == ""
    )
    assert (
        definition({"description": "Direct definition", "context": {"chapter_text": "Background"}})
        == "Direct definition"
    )


def test_search_presentation_keeps_actionable_match_read():
    from grammosaic.assistant.workflows.tool_feedback import compact

    selector = {
        "tool": "variables.source",
        "arguments": {"ids": ["wals:144A"], "section_id": "section-1"},
    }
    result = {
        "tool": "variables.keyword",
        "status": "ok",
        "result_ref": "result:1",
        "data": {
            "items": [
                {
                    "measurement": {"id": "wals:144A", "sha256": "a" * 64},
                    "card": {"id": "wals:144A", "variable_id": "144A", "name": "Order"},
                    "matches": [{"relation": "shared_context", "read": selector}],
                }
            ],
        },
    }
    assert compact(result)["data"]["items"][0]["matches"][0]["read"] == selector


def test_recall_final_ranking_retains_match_read():
    from grammosaic.assistant.variables.batch import retrieval_ranking

    match = {
        "relation": "shared_context",
        "read": {
            "tool": "variables.source",
            "arguments": {"ids": ["wals:144A"], "section_id": "section-1"},
        },
    }
    response = SimpleNamespace(
        status="ok", data={"items": [{"measurement": {"id": "wals:144A"}, "matches": [match]}]}
    )
    assert retrieval_ranking(response, 10) == [
        {"id": "wals:144A", "ranks": {"retrieval": 1}, "matches": [match]}
    ]


def test_recall_keeps_search_unread_until_explicit_definition_read(monkeypatch):
    from grammosaic.assistant.variables import batch

    identity = "wals:144A"
    item = {
        "measurement": {"id": identity, "sha256": "a" * 64},
        "card": {"id": identity, "name": "Order", "object_kind": "language"},
        "matches": [],
    }
    calls = []

    class Response:
        status = "ok"
        error = None
        data = {"items": [item]}

        def __init__(self, tool):
            self.tool = tool
            self.result_ref = tool

        def model_dump(self):
            return {
                "status": self.status,
                "tool": self.tool,
                "result_ref": self.result_ref,
                "data": self.data,
            }

    def read(tools, ctx, name, arguments, **kwargs):
        calls.append(name)
        assert name != "variables.read"
        return Response(name)

    monkeypatch.setattr(batch, "checked_read", read)
    tool = SimpleNamespace(check=lambda ctx: None)
    result = batch.recall_candidates(
        tool,
        SimpleNamespace(),
        "order",
        [{"concept": "order", "keywords": "order", "natural_language": "order"}],
        lambda *args: True,
    )
    assert calls == ["variables.semantic"]
    candidate = result["candidates"][0]
    assert "definition" not in candidate
    assert candidate["definition_read"] == {
        "tool": "variables.read",
        "arguments": {"ids": [identity]},
    }


def test_search_rejects_changed_catalog_reference():
    from grammosaic.errors import StaleVersionError

    tool = VariablesTools()
    tool.evidence = SimpleNamespace(cards={"wals:144A": {"id": "wals:144A", "sha256": "a" * 64}})
    with pytest.raises(StaleVersionError):
        tool.variable_hit({"id": "wals:144A", "sha256": "b" * 64})


def test_full_source_keyword_search_is_explicit_and_model_discoverable():
    from grammosaic.assistant.tools.contracts import Query
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    assert "variables.source.search" in agent.requirements.discoverable_tools
    from grammosaic.assistant.tasks.autoresearch import permitted

    assert "variables.source.search" in permitted(agent.tools.tools, None)
    assert "variables.keyword" not in permitted(agent.tools.tools, None)
    agent.open_tools(["variables.source.search"])
    assert "variables__source__search" in agent.native_surface()[2]

    calls = []
    tool = VariablesTools()
    tool.retrieval_service = lambda: SimpleNamespace(
        lexical=lambda *args, **kwargs: calls.append((args, kwargs)) or []
    )
    assert tool.keyword(None, Query(query="order")) == {"items": []}
    assert tool.source_keyword(None, Query(query="source phrase")) == {"items": []}
    assert calls == [(("order", 10), {}), (("source phrase", 10), {"scope": "sources"})]


@pytest.mark.parametrize("searched", [False, True])
def test_public_measurement_reads_do_not_require_search(searched):
    from grammosaic.assistant.tools.native_bindings import NativeBindings

    binding = NativeBindings()
    binding.measurement_references = lambda: {}
    binding.known_measurements = set()
    binding.tools = SimpleNamespace(
        tools={
            name: SimpleNamespace(effect="read") for name in ("variables.source", "variables.read")
        }
    )
    binding.ctx = SimpleNamespace(
        results={
            "source-search": {
                "status": "ok",
                "tool": "variables.source.search",
                "data": {"items": [{"card": {"id": "wals:144A"}}]},
            }
        }
        if searched
        else {}
    )
    arguments = {"ids": ["wals:144A"], "section_id": "section-1"}
    assert binding.trusted_arguments("variables.source", arguments) == arguments
    assert binding.trusted_arguments("variables.read", {"ids": ["wals:144A"]}) == {
        "ids": ["wals:144A"]
    }


def test_direct_definition_read_validates_current_catalogue(tmp_path):
    from grammosaic.assistant.workflows.contracts import VariableRead
    from grammosaic.data.variables.catalog import FoundationCatalog

    tool = VariablesTools()
    tool.evidence = FoundationCatalog.__new__(FoundationCatalog)
    tool.evidence.cards = {}
    tool.evidence.check = lambda: None
    reference = {"id": "wals:144A", "sha256": "a" * 64}
    tool.evidence.cards[reference["id"]] = reference
    calls = []

    def reading(identity):
        calls.append(identity)
        return SimpleNamespace(model_dump=lambda **kwargs: {"measurement": {"name": "Order"}})

    tool.service = SimpleNamespace(source_measurement_reading=reading)
    result = tool.read_variables(None, VariableRead(ids=[reference["id"]]))
    assert calls == [reference["id"]]
    assert result["items"] == [{"measurement": reference, "definition": {"name": "Order"}}]


@pytest.mark.parametrize("name", ["variables.read", "variables.source"])
def test_public_reader_offers_exact_code_candidates_without_switching_sources(name):
    from research_data.source_catalog import MEASUREMENT_SOURCES

    from grammosaic.assistant.tools.types import ToolFailure
    from grammosaic.assistant.workflows.contracts import VariableRead

    tool = VariablesTools()
    tool.evidence = SimpleNamespace(cards=dict.fromkeys([
        "wals:42A", "grambank:42A", "grambank:42a", "dplace:42A2", "other:42A", "wals:77B",
    ], {"sha256": "a" * 64}))
    reader, schema = (
        (tool.read_variables, VariableRead) if name == "variables.read"
        else (tool.read_variable_sources, VariableSourceRead)
    )
    description = schema.model_json_schema()["properties"]["ids"]["description"]
    assert all(source in description for source in MEASUREMENT_SOURCES)
    with pytest.raises(ToolFailure) as error:
        reader(None, schema(ids=["wals:77B", "collection:42A", "42A"]))
    assert error.value.code == "invalid_reference"
    message = error.value.message
    assert message.count("wals:42A") == message.count("grambank:42A") == 1
    assert not any(key in message for key in ("grambank:42a", "dplace:42A2", "other:", "wals:77B"))


@pytest.mark.parametrize("name", ["variables.read", "variables.source"])
def test_public_read_rejects_unknown_ids_in_catalogue_handler(name, tmp_path):
    from grammosaic.assistant.tools.native_bindings import NativeBindings
    from grammosaic.assistant.tools.types import ToolFailure
    from grammosaic.data.variables.catalog import FoundationCatalog

    binding = NativeBindings()
    binding.ctx = SimpleNamespace(results={})
    binding.tools = SimpleNamespace(tools={name: SimpleNamespace(effect="read")})
    arguments = binding.trusted_arguments(name, {"ids": ["wals:missing"]})
    tool = VariablesTools()
    tool.evidence = FoundationCatalog.__new__(FoundationCatalog)
    tool.evidence.cards = {}
    tool.evidence.check = lambda: None
    reader = tool.read_variables if name == "variables.read" else tool.read_variable_sources
    with pytest.raises(ToolFailure) as error:
        reader(None, VariableSourceRead(**arguments))
    assert error.value.code == "invalid_reference"
    assert "public catalogue" in error.value.message
    assert "database:feature" in error.value.message


def test_source_directory_matches_raw_mounts_discovery_and_object_lookup():
    from typing import get_args

    from research_data.source_catalog import ObjectSource, PublicSource, source_directory

    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.tools.types import Invocation
    from grammosaic.assistant.variables.search import candidate_identity
    from grammosaic.config import ResourceConfig
    from grammosaic.research.code_inputs import SourceTableInput
    from grammosaic.research.data_connections import ConnectionQuery

    tools = ResearchTools(SimpleNamespace(evidence=None), ResourceConfig())
    tools.resource_versions = lambda: {}
    ctx = Invocation("owner", "study", {"evidence": None, "view": {}})
    receipt = tools.call(ctx, "data.source_schema", {})
    assert receipt.status == "ok"
    sources = receipt.data["value"]["sources"]
    assert sources == source_directory()
    assert set(get_args(PublicSource)) == {item["source"] for item in sources}
    for item in sources:
        source = item["source"]
        assert item["raw_tables"] and SourceTableInput(name="raw", source=source, kind="source_table")
        assert candidate_identity(f"{source}:example") == item["measurement_discovery"]
        if item["object_lookup"]:
            assert ConnectionQuery(kind="objects", source=source).source == source
        else:
            with pytest.raises(ValidationError):
                ConnectionQuery(kind="objects", source=source)
    assert {item["source"] for item in sources if item["object_lookup"]} == set(get_args(ObjectSource))
