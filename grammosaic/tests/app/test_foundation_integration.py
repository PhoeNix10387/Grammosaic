"""Real source definitions share the HTTP, assistant and saved-adoption boundary."""

from urllib.parse import quote
from uuid import uuid4

import pytest

from grammosaic.assistant.tools.contracts import CardInput
from grammosaic.assistant.tools.handlers.variables import VariableSourceRead, VariablesTools
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.foundation import foundation_app as foundation_app


@pytest.mark.parametrize(
    "identity", ["grambank:GB059", "dplace:EA066", "dplace:BirdRichness", "wals:81A"]
)
def test_http_and_assistant_share_real_source_definition(foundation_app, identity):
    client, service = foundation_app
    path = quote(identity, safe="")
    response = client.get(f"/api/measurements/{path}")
    response.raise_for_status()
    reading = response.json()
    reference = {key: service.evidence.cards[identity][key] for key in ("id", "sha256")}
    tools = VariablesTools()
    tools.evidence = service.evidence
    tools.service = service
    assistant = tools.card(None, CardInput(measurement=reference))["value"]
    assert assistant["definition"] == reading["measurement"]
    assert assistant["measurement"] == reference
    assert {
        key: value for key, value in assistant.items() if key not in ("definition", "measurement")
    } == {key: value for key, value in reading.items() if key != "measurement"}
    assert reading["measurement"]["id"] == identity
    assert reading["measurement"]["bindings"]
    details = client.get(f"/api/measurements/{path}/source")
    details.raise_for_status()
    original = details.json()
    assert {k: v for k, v in original.items() if k != "publication"} == (
        service.evidence.foundation.source_details(identity)
    )
    assert original.get("publication") == reading.get("publication")
    if link := original.get("publication"):
        assert link["variable_id"] == identity.partition(":")[2]
        assert link["kind"] in {"section", "table", "chapter"}
        assert link["release"] and link["chapter"]["id"]
    source_read = tools.read_variable_sources(None, VariableSourceRead(ids=[identity]))
    assert source_read["items"][0]["source_details"] == original
    assert original["source"]["database"] == identity.partition(":")[0]
    assert original["variable"]["variable_id"] == identity.partition(":")[2]
    assert original["documents"]
    assert all("text" not in document for document in original["documents"])
    document_id = original["documents"][0]["document_id"]
    body = client.get(f"/api/measurements/{path}/source", params={"document_id": document_id})
    body.raise_for_status()
    database, variable_id = identity.split(":")
    if database in {"dplace", "grambank"}:
        source = body.json()["bibliography"]
        assert source["url"].endswith("/parameters/" + variable_id)
        assert variable_id in source["title"] and reading["measurement"]["name"] in source["title"]
        if database == "dplace":
            assert source["citation"] == original["dataset"]["citation"]
    assistant_body = tools.read_variable_sources(
        None, VariableSourceRead(ids=[identity], document_id=document_id)
    )["items"][0]["source_details"]
    assert body.json() == assistant_body
    assert assistant_body["document"]["text"]
    assert assistant_body["sections"]


def test_adoption_freezes_real_definition_and_preserves_expert_correction(foundation_app):
    client, service = foundation_app
    identity = "grambank:GB059"
    source_path = f"/api/measurements/{quote(identity, safe='')}"
    original = client.get(source_path)
    original.raise_for_status()
    source = original.json()
    created = client.post("/api/researches", json={"operation_id": str(uuid4())})
    created.raise_for_status()
    research_id = created.json()["id"]
    reference = {key: service.evidence.cards[identity][key] for key in ("id", "sha256")}
    added = client.post(f"/api/researches/{research_id}/bag", json={"variables": [reference]})
    added.raise_for_status()
    material = added.json()["materials"][0]
    material_path = (
        f"/api/researches/{research_id}/materials/{quote(material['id'], safe='')}/interpretation"
    )
    adopted = client.get(material_path)
    adopted.raise_for_status()
    saved = adopted.json()
    assert saved["adopted"] is True
    assert saved["measurement"] == source["measurement"]
    assert saved["measurement_ref"] == source["measurement_ref"]
    correction = client.put(
        material_path,
        json={
            "measurement": saved["measurement_ref"],
            "expected_interpretations": saved["interpretation_refs"],
            "statement": "Expert adopts the published distinction for this research.",
            "basis": "Checked against the original definition.",
            "category_rules": [],
        },
    )
    correction.raise_for_status()
    corrected = correction.json()
    assert corrected["interpretation_refs"] != saved["interpretation_refs"]
    reread_source = client.get(source_path)
    reread_source.raise_for_status()
    assert reread_source.json() == source
    reread_material = client.get(material_path)
    reread_material.raise_for_status()
    assert reread_material.json() == corrected
    assert corrected["measurement"] == saved["measurement"]
    assert corrected["interpretations"][-1]["research_id"] == research_id


def test_keyword_and_source_tools_use_new_catalogue_through_dispatcher(foundation_app):
    from grammosaic.assistant.tools.dispatcher import ResearchTools

    client, service = foundation_app
    created = client.post("/api/researches", json={"operation_id": str(uuid4())})
    created.raise_for_status()
    research_id = created.json()["id"]
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research_id).owner_id
    tools = ResearchTools(service, service.config)
    context = tools.begin(owner, research_id)
    result = tools.call(context, "variables.keyword", {"query": "alienable", "limit": 5})
    assert result.status == "ok", result.model_dump()
    assert result.data["items"]
    assert all("parameter" not in hit["card"] for hit in result.data["items"])
    repeated = tools.call(
        context, "variables.keyword", {"query": "alienable", "limit": 5}
    )
    assert repeated.status == "ok", repeated.model_dump()
    assert repeated.data == result.data
    documented = tools.call(context, "variables.source", {"ids": ["wals:81A"]})
    assert documented.status == "ok", documented.model_dump()
    source = documented.data["items"][0]["source_details"]
    assert source["documents"][0]["document_id"] == "wals:document:chapter_texts:81:text"
    assert "text" not in source["documents"][0]
