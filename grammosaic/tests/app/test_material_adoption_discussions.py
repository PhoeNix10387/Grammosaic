"""Message identities freeze scientific content and explicit adoption references."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.research.discussions import (
    exploration_reference_materials,
    exploration_reference_readings,
    material_reading_reference,
)
from grammosaic.data.measurements.models import Adoption, ContentReference
from grammosaic.research.objects import ResearchExplorationQuery
from tests.fixtures.workspace import clients as clients


def material():
    return {
        "id": "local-copy",
        "source_material_id": "source",
        "measurement": {"id": "grambank:Y", "sha256": "source"},
        "name": "Local name",
        "scope": {"kind": "language"},
    }


def test_retained_identity_depends_on_content_not_new_material_identity():
    item = material()
    payload = {"materials": [item], "trial": None}
    query = ResearchExplorationQuery(variables=[item["id"]])
    first, frozen = exploration_reference_materials(payload, query)
    assert exploration_reference_materials(payload, query) == (first, frozen)
    renamed = deepcopy(payload)
    renamed["materials"][0]["name"] = "Renamed"
    assert exploration_reference_materials(renamed, query)[0] == first
    for field, value in (
        ("scope", {"kind": "language", "family_roots": []}),
        ("measurement", {"id": "grambank:Y", "sha256": "changed"}),
    ):
        changed = deepcopy(payload)
        changed["materials"][0][field] = value
        assert exploration_reference_materials(changed, query)[0] != first


@pytest.mark.parametrize("explicit_preview", [False, True])
def test_local_copy_uses_exact_adoption_with_its_own_scope(monkeypatch, explicit_preview):
    import grammosaic.research.measurement_interpretations as readings

    old = Adoption(
        research_id="research",
        material_id="source",
        measurement=ContentReference(id="grambank:Y", digest="a" * 64),
        interpretations=[ContentReference(id="interpretation", digest="b" * 64)],
        scope={"kind": "language"},
    )
    reference = ContentReference(id="source", digest="c" * 64)
    calls = []

    def exact(research_id, ref):
        calls.append((research_id, ref))
        assert ref == reference
        return old

    monkeypatch.setattr("sqlalchemy.orm.object_session", lambda _: "session")
    monkeypatch.setattr(readings, "store_for", lambda _: SimpleNamespace(adoption_content=exact))
    item = material()
    if explicit_preview:
        item["id"] = item.pop("source_material_id")
    item["scope"] = {"kind": "language", "family_roots": []}
    item["adoption"] = reference.model_dump(mode="json")
    payload = {
        "materials": [item],
        "trial": None,
        "measurement_readings": {"source": {"interpretations": ["current-meaning"]}},
    }
    record = SimpleNamespace(id="research", payload=payload)
    query = ResearchExplorationQuery(variables=[item["id"]])
    if explicit_preview:
        query = ResearchExplorationQuery(variables=[item["id"]], input_materials=[item])
        current = deepcopy(item)
        current["scope"] = {"kind": "language"}
        current["adoption"] = {"id": "source", "digest": "d" * 64}
        payload["materials"] = [current]

        def execution(session, actual_record, identities, supplied):
            assert session == "session"
            assert actual_record is record
            assert identities == [item["id"]]
            assert supplied[0].adoption == reference
            return [value.model_dump(mode="json") for value in supplied]

        monkeypatch.setattr("grammosaic.research.materials.execution_materials", execution)
    retained, materials = exploration_reference_materials(payload, query, record=record)
    exact_readings = exploration_reference_readings(payload, query, materials, record=record)
    assert exact_readings[retained.variables[0]]["interpretations"] == [
        old.interpretations[0].model_dump(mode="json")
    ]
    assert materials[0]["adoption"] == item["adoption"]
    assert materials[0]["scope"]["family_roots"] == []
    assert len(calls) == 2


def test_legacy_directory_reads_only_the_retained_material_itself():
    item = material()
    payload = {
        "materials": [item],
        "trial": None,
        "measurement_readings": {"source": {"interpretations": ["new-meaning"]}},
    }
    assert material_reading_reference(payload, item["id"]) is None
    payload["measurement_readings"][item["id"]] = {"interpretations": ["saved-meaning"]}
    assert material_reading_reference(payload, item["id"]) == {"interpretations": ["saved-meaning"]}


def test_retained_material_owns_its_adoption_and_can_be_an_explicit_input(clients):
    from grammosaic.app.research.discussion_contracts import ExplorationReference
    from grammosaic.app.research.discussions import freeze_reference, register_discussion_references
    from grammosaic.app.storage import ResearchRecord
    from grammosaic.data.measurements.store import adoption_reference
    from grammosaic.research.materials import execution_materials
    from grammosaic.research.measurement_interpretations import store_for
    from grammosaic.research.objects import Material
    from tests.fixtures.measurements import definition
    from tests.fixtures.workspace import create

    client, _, _ = clients
    service = client.app.state.research
    research_id = create(client)["id"]
    item = material()
    item.pop("source_material_id")
    with service.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        owner = record.owner_id
        store = store_for(session)
        measurement_ref = store.save_definition(definition("grambank:Y"))
        original = Adoption(
            research_id=research_id,
            material_id=item["id"],
            measurement=measurement_ref,
            interpretations=[],
            scope=item["scope"],
            representation={"label": "Exact reading"},
            reason="Original source adoption",
        )
        item["adoption"] = store.adopt(original).model_dump(mode="json")
        record.payload = {**record.payload, "materials": [item]}
        session.commit()
    request = ExplorationReference(query={"variables": [item["id"]]})
    snapshot = freeze_reference(service, owner, research_id, request)
    original_snapshot = deepcopy(snapshot)
    assert freeze_reference(service, owner, research_id, request) == snapshot

    retained_id = snapshot["read_query"]["variables"][0]
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        register_discussion_references(record, [snapshot])
        retained = next(m for m in record.payload["materials"] if m["id"] == retained_id)
        adopted = store_for(session).adoption_content(research_id, ContentReference.model_validate(retained["adoption"]))
        assert retained["adoption"] == adoption_reference(adopted).model_dump(mode="json")
        assert retained["adoption"]["id"] == retained_id
        assert adopted.representation == original.representation
        assert adopted.measurement == original.measurement
        assert execution_materials(session, record, [retained_id], [Material(**retained)]) == [
            retained
        ]
        session.commit()
    assert snapshot == original_snapshot
    assert freeze_reference(service, owner, research_id, request) == snapshot


def test_material_task_reference_keeps_directory_and_bag_and_original_adoption(
    clients, monkeypatch
):
    from grammosaic.app.storage import ResearchRecord
    from grammosaic.assistant.tasks.store import StartTask, TaskStore
    from grammosaic.research.materials import material_for
    from grammosaic.research.measurement_interpretations import store_for
    from tests.fixtures.measurements import definition
    from tests.fixtures.workspace import create, op

    client, _, _ = clients
    service = client.app.state.research
    research_id = create(client)["id"]
    root = "/api/researches/" + research_id
    item = material_for(
        {
            "measurement": {"id": "grambank:Y", "sha256": "source"},
            "name": "Original material",
            "scope": {"kind": "language"},
        }
    )
    with service.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        owner = record.owner_id
        store = store_for(session)
        original = Adoption(
            research_id=research_id,
            material_id=item["id"],
            measurement=store.save_definition(definition("grambank:Y")),
            interpretations=[],
            scope=item["scope"],
            reason="Original adoption",
        )
        item["adoption"] = store.adopt(original).model_dump(mode="json")
        record.payload = {**record.payload, "materials": [item], "bag": [item["id"]]}
        session.commit()
    before = service.get(owner, research_id)
    tasks = TaskStore(service, service.config)
    task = tasks.command(
        owner,
        research_id,
        "start",
        StartTask(
            **op(
                expected_version=before["version"],
                question="Discuss this material",
                references=[{"kind": "material", "material_id": item["id"]}],
            )
        ),
    )
    after = service.get(owner, research_id)
    assert after["materials"] == before["materials"]
    assert after["bag"] == before["bag"]
    snapshot = deepcopy(task["references"][0])
    assert snapshot["value"] == item
    assert snapshot["measurement_reading"]["measurement"] == original.measurement.model_dump(
        mode="json"
    )

    # Current edits and an explicitly saved alternative remain independent of
    # the ordinary message's original material identity and exact adoption.
    response = client.patch(root + "/materials/" + item["id"], json=op(name="Edited material"))
    assert response.status_code == 200, response.text
    url = root + "/materials/" + item["id"] + "/interpretation"
    reading = client.get(url).json()
    response = client.put(
        url,
        json={
            "measurement": reading["measurement_ref"],
            "expected_interpretations": reading["interpretation_refs"],
            "statement": "Revised research interpretation",
            "basis": "Later expert correction",
        },
    )
    assert response.status_code == 200, response.text
    monkeypatch.setattr(service, "exploration_assets", lambda: None)
    response = client.post(
        root + "/materials/scope",
        json=op(
            material_ids=[item["id"]],
            scope=item["scope"],
            save_as_new=True,
        ),
    )
    assert response.status_code == 200, response.text
    assert response.json()["materials"][0]["id"] != item["id"]
    assert len(service.get(owner, research_id)["materials"]) == 2
    assert tasks.get(owner, research_id, task["id"])["references"][0] == snapshot
    with service.database.session() as session:
        old = store_for(session).adoption_content(
            research_id, ContentReference.model_validate(snapshot["value"]["adoption"])
        )
        assert old == original
