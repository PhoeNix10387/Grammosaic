"""Current material editing and retained scientific adoption stay independent."""

from copy import deepcopy

import pytest

from grammosaic.app.storage import ResearchRecord
from grammosaic.research.materials import exploration_query
from grammosaic.research.measurement_interpretations import (
    exploration_readings,
    store_for,
)
from grammosaic.research.objects import ResearchExplorationQuery
from grammosaic.research.preparation_adoptions import freeze_preparation
from tests.fixtures.measurements import definition, install_definitions
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def setup(client, monkeypatch):
    service = client.app.state.relationships.research
    source = definition("synthetic:society", kind="society")
    install_definitions(service, monkeypatch, {source.id: source})
    monkeypatch.setattr(service, "exploration_assets", lambda: None)
    monkeypatch.setattr("grammosaic.research.material_scope._areas", lambda _: {"A"})
    root = "/api/researches/" + create(client)["id"]
    response = client.post(
        root + "/bag", json={"variables": [{"id": source.id, "sha256": "source"}] * 2}
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["materials"]) == 1
    return root, response.json()["materials"][0]


def scope(client, root, material, selected, **options):
    return client.post(
        root + "/materials/scope",
        json=op(material_ids=[material["id"]], scope=selected, **options),
    )


def interpret(client, root, material):
    url = root + "/materials/" + material["id"] + "/interpretation"
    before = client.get(url).json()
    response = client.put(
        url,
        json={
            "measurement": before["measurement_ref"],
            "expected_interpretations": before["interpretation_refs"],
            "statement": "Unknown source category is mixed here",
            "basis": "Expert assessment",
            "category_rules": [
                {
                    "code": "b",
                    "semantic": "mixed",
                    "support": "project_interpreted",
                    "basis": "Expert assessment",
                }
            ],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["interpretation_refs"] != before["interpretation_refs"]
    return response.json()


def current(client, root, identity):
    return next(item for item in client.get(root).json()["materials"] if item["id"] == identity)


def test_parallel_readings_keep_independent_material_identity(clients, monkeypatch):
    client, _, _ = clients
    root, original = setup(client, monkeypatch)
    duplicate = scope(client, root, original, original["scope"], save_as_new=True)
    assert duplicate.status_code == 200, duplicate.text
    other = duplicate.json()["materials"][0]
    assert other["id"] != original["id"]
    changed = interpret(client, root, other)
    original_read = client.get(root + "/materials/" + original["id"] + "/interpretation").json()
    assert original_read["interpretation_refs"] != changed["interpretation_refs"]
    assert current(client, root, original["id"])["adoption"] == original["adoption"]
    scoped = scope(client, root, other, {"kind": "society", "society_areas": ["A"]})
    assert scoped.status_code == 200, scoped.text
    assert scoped.json()["materials"][0]["id"] == other["id"]
    restored = scope(client, root, other, original["scope"])
    assert restored.status_code == 200, restored.text
    assert restored.json()["materials"][0]["id"] == other["id"]
    assert (
        client.get(root + "/materials/" + other["id"] + "/interpretation").json()[
            "interpretation_refs"
        ]
        == changed["interpretation_refs"]
    )
    assert len(client.get(root).json()["materials"]) == 2


def test_frozen_execution_and_old_working_copy_survive_current_edits(clients, monkeypatch):
    client, _, _ = clients
    root, old = setup(client, monkeypatch)
    retained = deepcopy(old)
    response = client.post(root + "/plans", json=op(variables=[old]))
    assert response.status_code == 200, response.text
    plan_id = response.json()["id"]
    service = client.app.state.relationships.research
    research_id = root.rsplit("/", 1)[-1]
    with service.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        frozen, _, _ = freeze_preparation(session, record, "frozen-job", [old], {})
        plans = deepcopy(record.payload["plans"])
        plans[0]["preparation_job_id"] = "frozen-job"
        record.payload = {**record.payload, "plans": plans}
        session.commit()
    changed = interpret(client, root, old)
    updated = current(client, root, old["id"])
    assert updated["adoption"] != old["adoption"]
    plan = next(plan for plan in client.get(root).json()["plans"] if plan["id"] == plan_id)
    assert plan["variables"][0]["adoption"] == updated["adoption"]
    assert plan["preparation_job_id"] is None
    response = scope(client, root, updated, {"kind": "society", "society_areas": ["A"]})
    assert response.status_code == 200, response.text
    newest = response.json()["materials"][0]
    assert newest["id"] == old["id"]
    assert newest["adoption"] != updated["adoption"]
    plan = next(plan for plan in client.get(root).json()["plans"] if plan["id"] == plan_id)
    assert plan["variables"][0]["adoption"] == newest["adoption"]
    exact = ResearchExplorationQuery(variables=[old["id"]], input_materials=[old])
    latest = ResearchExplorationQuery(variables=[old["id"]])
    with service.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        assert store_for(session).execution_input(research_id, "frozen-job") == frozen
        _, old_readings = exploration_readings(session, research_id, record.payload, exact)
        _, new_readings = exploration_readings(session, research_id, record.payload, latest)
        assert old_readings != new_readings
        assert new_readings[old["measurement"]["id"]][-1].category_rules[0].semantic == "mixed"
        assert exploration_query(record.payload, exact).society_areas is None
        assert exploration_query(record.payload, latest).society_areas == ["A"]
        from grammosaic.errors import InvalidInputError

        wrong_side = ResearchExplorationQuery(
            variables=[old["id"]], input_materials=[{**old, "scope": {"kind": "language"}}]
        )
        with pytest.raises(InvalidInputError, match="object kind"):
            exploration_readings(session, research_id, record.payload, wrong_side)
        assert [
            ref.model_dump(mode="json") for ref in frozen.materials[0].interpretations
        ] != changed["interpretation_refs"]
    assert old == retained
    conflict = scope(client, root, old, old["scope"], input_materials=[old])
    assert conflict.status_code == 409, conflict.text
    saved = scope(client, root, old, old["scope"], input_materials=[old], save_as_new=True)
    assert saved.status_code == 200, saved.text
    copy = saved.json()["materials"][0]
    assert copy["id"] != old["id"]
    assert copy["scope"] == old["scope"]
    copy_reading = client.get(root + "/materials/" + copy["id"] + "/interpretation").json()
    assert [
        item.model_dump(mode="json") for item in old_readings[old["measurement"]["id"]]
    ] == copy_reading["interpretations"]
