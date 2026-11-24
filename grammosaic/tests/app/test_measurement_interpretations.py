"""Shared research readings: synthetic sources, no model or scientific execution."""

from types import SimpleNamespace

from grammosaic.app.storage import ResearchRecord
from grammosaic.data.measurements.models import (
    Category,
    CategoryInterpretation,
    Interpretation,
    MeasurementDefinition,
    SourceBinding,
    SourceIdentity,
    ValueDomain,
)
from grammosaic.data.measurements.semantics import default_interpretation
from grammosaic.data.measurements.store import content_reference
from grammosaic.research.measurement_interpretations import (
    exploration_readings,
    source_read,
    store_for,
)
from grammosaic.research.objects import ResearchExplorationQuery
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.data.preparation import sources as sources
from tests.fixtures.measurements import adopt_frozen_materials
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, seed_trial, trial_item


def definition():
    return MeasurementDefinition(
        id="grambank:synthetic",
        name="Source contrast",
        definition="Published contrast",
        object_kind="language",
        observation_unit="original_language_record",
        value_domain=ValueDomain(
            categories=[
                Category(code="a", label="Present"),
                Category(code="b", label="Unknown"),
            ]
        ),
        bindings=[
            SourceBinding(
                source=SourceIdentity(source="grambank", version="synthetic"),
                table="values",
                object_fields=["language"],
                object_table="languages",
                object_key_fields=["ID"],
                value_path=["Value"],
                code_path=["Code"],
            )
        ],
    )


def setup(client, monkeypatch):
    study = create(client)
    service = client.app.state.relationships.research
    service.preparations = SimpleNamespace(assets=SimpleNamespace(ready=lambda: object()))
    monkeypatch.setattr(service.evidence.foundation, "definition", lambda *args: definition())
    root = f"/api/researches/{study['id']}"
    seed_trial(
        client,
        root,
        variables=[
            trial_item({"id": "grambank:synthetic", "sha256": "same"}, identity="material-1")
        ],
    )
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        payload = dict(record.payload)
        trial = dict(payload["trial"])
        variables = [dict(item) for item in trial["variables"]]
        source = definition()
        adopt_frozen_materials(
            session,
            record,
            variables,
            {source.id: source},
            {source.id: [default_interpretation(source)]},
        )
        record.payload = {**record.payload, "trial": {**trial, "variables": variables}}
        session.commit()
    return study, service, root + "/materials/material-1/interpretation"


def change(value, semantic="mixed"):
    return dict(
        measurement=value["measurement_ref"],
        expected_interpretations=value["interpretation_refs"],
        statement="Source category contains partial information",
        basis="Expert inspected source definition",
        category_rules=[
            dict(
                code="b",
                semantic=semantic,
                support="project_interpreted",
                basis="Explicit expert reading",
            )
        ],
    )


def test_http_and_agent_share_saved_reading_and_research_isolation(clients, monkeypatch):
    client, other, _ = clients
    study, service, url = setup(client, monkeypatch)
    second, _, second_url = setup(client, monkeypatch)
    initial = client.get(url).json()
    assert initial["adopted"] is True
    assert other.get(url).status_code == 404
    saved = client.put(url, json=change(initial))
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    assert saved["adopted"]
    assert saved["interpretations"][-1]["category_rules"][0]["semantic"] == "mixed"
    assert (
        client.get(second_url).json()["interpretations"][-1]["category_rules"][1]["semantic"]
        == "unknown"
    )
    assert client.put(url, json=change(initial)).status_code == 409
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        owner = record.owner_id
        definitions, readings = exploration_readings(
            session, study["id"], record.payload, ResearchExplorationQuery(variables=["material-1"])
        )
        assert readings["grambank:synthetic"][-1].category_rules[0].semantic == "mixed"
        assert (
            content_reference(definitions["grambank:synthetic"]).model_dump()
            == saved["measurement_ref"]
        )
        store = store_for(session)
        shared = Interpretation(
            id="shared-review",
            measurement=content_reference(definition()),
            author="source reviewer",
            statement="New shared reading",
            basis="Source audit",
            category_rules=[
                CategoryInterpretation(
                    code="b",
                    semantic="not_applicable",
                    support="project_interpreted",
                    basis="Shared audit",
                )
            ],
        )
        store.save_interpretation(shared)
        session.commit()
    from grammosaic.assistant.tools.handlers.workspace import (
        MeasurementReadingRequest,
        WorkspaceTools,
    )

    tool_value = WorkspaceTools.measurement_reading(
        SimpleNamespace(service=service),
        SimpleNamespace(owner=owner, research_id=study["id"]),
        MeasurementReadingRequest(material_id="material-1"),
    )
    assert tool_value["value"] == saved
    assert client.get(url).json() == saved
    # A shared reading is available for new adoption, not silently applied to an old one.
    assert source_read(service, "grambank:synthetic").interpretations[-1].id == shared.id
    assert (
        client.get(second_url).json()["interpretations"][-1]["category_rules"][1]["semantic"]
        == "unknown"
    )
    # A source parser change does not rewrite an actual adoption.
    changed = definition().model_copy(update={"name": "Corrected source name"})
    monkeypatch.setattr(service.evidence.foundation, "definition", lambda *args: changed)
    assert client.get(url).json() == saved


def test_wrong_measurement_and_invalid_code_are_rejected_without_write(clients, monkeypatch):
    client, _, _ = clients
    _, _, url = setup(client, monkeypatch)
    value = client.get(url).json()
    command = change(value)
    command["measurement"] = {**command["measurement"], "digest": "0" * 64}
    assert client.put(url, json=command).status_code == 409
    command = change(value)
    command["category_rules"][0]["code"] = "invented"
    # Application maps domain input errors to a useful client error.
    response = client.put(url, json=command)
    assert response.status_code == 400, response.text
    assert client.get(url).json() == value


def test_exploration_http_and_agent_apply_same_persisted_interpretation(
    clients, exploration, monkeypatch
):
    from grammosaic.assistant.tools.handlers.workspace import ExplorationRead, WorkspaceTools
    from tests.fixtures.workspace import trial_item

    client, _, _ = clients
    study = create(client)
    service = client.app.state.relationships.research
    service.evidence = exploration[1]
    from grammosaic.data.exploration.measurement_reading import load_measurement

    service.evidence.foundation = SimpleNamespace(
        definition=lambda identity: load_measurement(exploration[0], identity)
    )
    monkeypatch.setattr(service, "exploration_assets", lambda: exploration[0])
    service.preparations = SimpleNamespace(assets=SimpleNamespace(ready=lambda: exploration[0]))
    root = f"/api/researches/{study['id']}"
    source = service.evidence.cards["grambank:Y1"]
    trial = seed_trial(
        client,
        root,
        variables=[
            trial_item(
                {"id": "grambank:Y1", "sha256": source["sha256"]},
                identity="source-y",
            )
        ],
    )
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        variables = [dict(item) for item in trial["variables"]]
        measurement = load_measurement(exploration[0], "grambank:Y1")
        adopt_frozen_materials(
            session,
            record,
            variables,
            {measurement.id: measurement},
            {measurement.id: [default_interpretation(measurement)]},
        )
        record.payload = {**record.payload, "trial": {**trial, "variables": variables}}
        session.commit()
    request = {"variables": ["source-y"]}
    before = client.post(root + "/exploration/read", json=request)
    assert before.status_code == 200, before.text
    assert before.json()["descriptive"]["variables"][0]["valid_units"] == 1
    reading_url = root + "/materials/source-y/interpretation"
    reading = client.get(reading_url).json()
    command = change(reading, "unknown")
    command["category_rules"][0]["code"] = "Y1-0"
    saved = client.put(reading_url, json=command)
    assert saved.status_code == 200, saved.text
    after = client.post(root + "/exploration/read", json=request).json()
    assert after["descriptive"]["variables"][0]["valid_units"] == 0
    assert sum(row["count"] for row in after["variables"][0]["source_code_counts"]) == 5
    current = client.get(root).json()
    assert (
        current["measurement_readings"]["source-y"]["interpretations"]
        == saved.json()["interpretation_refs"]
    )
    with service.database.session() as session:
        owner = session.get(ResearchRecord, study["id"]).owner_id
    assistant = WorkspaceTools.exploration_read(
        SimpleNamespace(service=service),
        SimpleNamespace(owner=owner, research_id=study["id"]),
        ExplorationRead(query=request),
    )["value"]
    assert assistant["variables"] == after["variables"]
    assert assistant["descriptive"]["variables"] == after["descriptive"]["variables"]


def test_missing_adoption_does_not_borrow_current_source_or_latest_stored_adoption(
    clients, monkeypatch
):
    from copy import deepcopy

    client, _, _ = clients
    study, service, url = setup(client, monkeypatch)
    # Leave the stored adoption intact but remove the selected object's exact reference.
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        payload = deepcopy(record.payload)
        payload["trial"]["variables"][0].pop("adoption")
        record.payload = payload
        session.commit()

    def no_source_fallback(*args):
        raise AssertionError("A material read must not fall back to current source meanings")

    monkeypatch.setattr(service.evidence.foundation, "definition", no_source_fallback)
    reading = client.get(url)
    assert reading.status_code == 400, reading.text
    assert "no saved adoption" in reading.json()["detail"]
    response = client.post(
        f"/api/researches/{study['id']}/exploration/read", json={"variables": ["material-1"]}
    )
    assert response.status_code == 400, response.text
    assert "no saved adoption" in response.json()["detail"]
