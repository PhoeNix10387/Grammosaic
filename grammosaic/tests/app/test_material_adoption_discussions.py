"""Discussion reuses owned measurements and must not publish editable copies."""

from copy import deepcopy

import pytest
from sqlalchemy import select

from grammosaic.app.research.discussions import check_discussion_references, freeze_reference
from grammosaic.data.measurements.models import Adoption, ContentReference
from grammosaic.errors import ConflictError
from grammosaic.research.discussion_contracts import ExplorationReference
from grammosaic.research.exploration_inputs import transform_inputs
from grammosaic.research.material_versions import store_for
from grammosaic.research.materials import material_for
from grammosaic.research.objects import Material
from grammosaic.storage.workspace import MeasurementAdoptionContentRow, ResearchRecord
from tests.fixtures.measurements import adopt_materials, definition
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


@pytest.mark.parametrize("explicit_preview", [False, True])
def test_exploration_references_an_adoption_without_writing_another(clients, explicit_preview):
    client, _, _ = clients
    service = client.app.state.research
    study = create(client)["id"]
    item = material_for({
        "measurement": {"id": "grambank:Y", "sha256": "source"},
        "name": "Source",
        "scope": {"kind": "language"},
    })
    mid = item["id"]
    with service.database.session() as session:
        record = session.get(ResearchRecord, study)
        owner = record.owner_id
        store = store_for(session)
        original = Adoption(
            research_id=study,
            material_id=mid,
            measurement=store.save_definition(definition("grambank:Y")),
            interpretations=[],
            scope=item["scope"],
            representation={"label": "Exact reading"},
            reason="Original source adoption",
        )
        item["adoption"] = store.adopt(original).model_dump(mode="json")
        record.payload = {**record.payload, "materials": [item]}
        session.commit()

    query = {"variables": [mid]}
    expected = deepcopy(item)
    if explicit_preview:
        expected.update(name="Local name", included_codes=["a"])
        expected["scope"]["family_roots"] = []
        query["input_materials"] = [expected]
    request = ExplorationReference(query=query)
    snapshot = freeze_reference(service, owner, study, request)
    assert snapshot["read_query"]["input_materials"] == [expected]
    assert snapshot["read_query"]["variables"] == [mid]
    with service.database.session() as session:
        record = service.owned(session, owner, study)
        before = deepcopy(record.payload)
        check_discussion_references(record, [snapshot, snapshot])
        assert record.payload == before
        versions = session.scalars(select(MeasurementAdoptionContentRow).where(
            MeasurementAdoptionContentRow.research_id == study
        )).all()
        assert [v.digest for v in versions] == [item["adoption"]["digest"]]
        ref = ContentReference.model_validate(expected["adoption"])
        assert store_for(session).adoption_content(study, ref) == original
        (selected, reading), = transform_inputs(session, record, [mid], [Material(**expected)])
        assert selected == expected
        assert reading.measurement_ref == original.measurement
        session.commit()
    assert freeze_reference(service, owner, study, request) == snapshot


def test_parallel_readings_share_a_measurement_but_never_their_column(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.research
    study = create(client)["id"]
    root = "/api/researches/" + study
    owner = client.get("/api/auth/me").json()["id"]
    measurement = {"id": "grambank:Y", "sha256": "same"}
    (original,) = adopt_materials(client, root, monkeypatch, [measurement])
    response = client.post(root + "/materials/categories", json=op(
        material_id=original["id"], included_codes=["a"], save_as_new=True,
    ))
    response.raise_for_status()
    second = response.json()["materials"][0]
    query = {"variables": [second["id"], original["id"]], "input_materials": [original, second]}
    wrong = {"view": "distribution", "variable_id": measurement["id"]}
    with pytest.raises(ConflictError, match="具体材料列"):
        freeze_reference(service, owner, study, ExplorationReference(query=query, reading=wrong))
    request = ExplorationReference(query=query, reading={**wrong, "column_id": second["id"]})
    snapshot = freeze_reference(service, owner, study, request)
    assert snapshot["read_query"]["input_materials"] == [second, original]
    assert snapshot["request"]["reading"]["column_id"] == second["id"]
    assert snapshot["value"]["column_ids"] == query["variables"]


def test_material_task_reference_keeps_directory_and_bag_and_original_adoption(
    clients, monkeypatch
):
    from grammosaic.assistant.tasks.store import StartTask, TaskStore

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
