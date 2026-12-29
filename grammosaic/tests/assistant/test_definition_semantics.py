"""Variable reads preserve original source coding and scale."""

from copy import deepcopy
from types import SimpleNamespace

from grammosaic.assistant.tools.contracts import CardInput
from grammosaic.assistant.tools.handlers.variables import VariablesTools
from grammosaic.assistant.workflows.contracts import VariableRead
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_card_and_multi_read_keep_original_coding_and_scale():
    card = {
        "id": "dplace:EA066",
        "parameter": {"type": "published-scale"},
        "codes": [
            {"ID": "EA066-1", "Name": "Original first code"},
            {"ID": "EA066-5", "Name": "Original fifth code"},
        ],
    }
    original = deepcopy(card)
    reference = {"id": card["id"], "sha256": "a" * 64}
    calls = []

    definition = {
        "id": card["id"],
        "value_domain": {"declared_scale": "published-scale", "categories": original["codes"]},
    }
    reading = {
        "measurement": definition,
        "interpretations": [],
        "measurement_ref": {"id": card["id"], "digest": "b" * 64},
        "interpretation_refs": [],
    }

    class Reader(VariablesTools):
        evidence = SimpleNamespace(
            cards={card["id"]: reference},
            measurements=lambda refs: calls.append(refs),
        )
        service = SimpleNamespace(
            source_measurement_reading=lambda identity: SimpleNamespace(
                model_dump=lambda **kwargs: deepcopy(reading)
            )
        )

    tools = Reader()
    single = tools.card(None, CardInput(measurement=reference))["value"]
    multiple = tools.read_variables(None, VariableRead(ids=[card["id"]]))["items"][0]
    assert single == multiple
    assert single["definition"] == definition
    assert "card" not in single
    assert single["measurement"] == reference
    assert calls == [[reference], [reference]]


def test_retired_definition_comparison_has_no_tool_or_http_route(tools):
    from fastapi import FastAPI

    from grammosaic.app.evidence.http import install_routes

    assert "variables.definition_diff" not in tools.tools
    app = FastAPI()
    install_routes(app, None, None, None, None, None, lambda: None)
    assert "/api/evidence/definition-diff" not in {route.path for route in app.routes}
    assert "/api/evidence/card/{identity:path}" not in {route.path for route in app.routes}


def test_search_hit_preserves_normalized_source_descriptor():
    descriptor = {
        "id": "dplace:BirdRichness",
        "database": "dplace",
        "name": "Bird richness",
        "description": "Published environmental measurement",
        "object_kind": "society",
        "variable_id": "BirdRichness",
    }
    reference = {"id": descriptor["id"], "sha256": "a" * 64}
    tools = VariablesTools()
    tools.evidence = SimpleNamespace(
        cards={descriptor["id"]: reference}, card=lambda identity: descriptor
    )
    result = tools.variable_hit(deepcopy(descriptor))
    assert result == {
        "measurement": reference,
        "card": {**descriptor, "measurement_id": reference["id"]},
    }
    assert "parameter" not in result["card"]


def test_measurement_source_route_reads_normalized_details():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from grammosaic.app.research.workspace_http import install_routes

    details = {
        "source": {"database": "dplace", "version": "2"},
        "variable": {"variable_id": "BirdRichness"},
        "codes": [],
        "dataset": {"id": "jenkins"},
        "society_collections": ["ea"],
        "documents": [{"title": "Definition", "text": "Original wording", "kind": "chapter"}],
    }
    calls = []

    def read(identifier, **selectors):
        calls.append((identifier, selectors))
        return details

    app = FastAPI()
    install_routes(app, SimpleNamespace(source_measurement_details=read), lambda: object())
    response = TestClient(app).get("/api/measurements/dplace:BirdRichness/source")
    assert response.status_code == 200
    assert response.json() == details
    assert calls == [
        ("dplace:BirdRichness", {"document_id": None, "section_id": None, "include_codes": False})
    ]
