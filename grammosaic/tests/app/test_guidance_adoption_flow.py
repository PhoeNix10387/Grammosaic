"""Expert guidance reaches adopted readings and queued inputs without a new user form."""

from sqlalchemy import select

from grammosaic.app.storage import MemoryRow, ResearchRecord
from grammosaic.research.objects import PrepareWorkspacePlan, SaveWorkspacePlan
from tests.fixtures.measurements import (
    definition,
    install_definitions,
    preparation_foundation,
    source_materials,
)
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_guidance_links_actual_interpretation_scope_and_old_content(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.relationships.research
    source = definition("synthetic:society", kind="society")
    install_definitions(service, monkeypatch, {source.id: source})
    monkeypatch.setattr(service, "exploration_assets", lambda: None)
    monkeypatch.setattr("grammosaic.research.material_scope._areas", lambda _: {"A"})
    research_id = create(client)["id"]
    root = "/api/researches/" + research_id
    response = client.post(
        root + "/bag", json={"variables": [{"id": source.id, "sha256": "source"}]}
    )
    assert response.status_code == 200, response.text
    original = response.json()["materials"][0]
    response = client.post(
        root + "/requirements",
        json=op(
            text="Keep the unspecified mixed category; restrict this reading to Area A.",
            targets=[{"kind": "material", "id": original["id"]}],
        ),
    )
    assert response.status_code == 200, response.text
    guidance = response.json()["requirements"][0]
    gid = f"requirement:{guidance['id']}:1"
    basis = {"guidance_ids": [gid], "reason": "Apply the expert's reading to this material"}
    url = root + "/materials/" + original["id"] + "/interpretation"
    before = client.get(url).json()
    command = dict(
        measurement=before["measurement_ref"],
        expected_interpretations=before["interpretation_refs"],
        statement="The unspecified category is a mixed substantive observation.",
        basis="Expert supplied interpretation",
        category_rules=[
            dict(code="b", semantic="mixed", support="project_interpreted", basis="Expert supplied")
        ],
        operation_basis=basis,
    )
    # An unavailable guidance reference cannot partially change the scientific adoption.
    bad = client.put(
        url, json={**command, "operation_basis": {"guidance_ids": ["requirement:other:1"]}}
    )
    assert bad.status_code == 404, bad.text
    assert client.get(url).json() == before
    response = client.put(url, json=command)
    assert response.status_code == 200, response.text
    adopted = client.get(root).json()["materials"][0]
    scoped = client.post(
        root + "/materials/scope",
        json=op(
            material_ids=[original["id"]],
            scope={"kind": "society", "society_areas": ["A"]},
            operation_basis=basis,
        ),
    )
    assert scoped.status_code == 200, scoped.text
    revised = client.post(
        root + "/requirements",
        json=op(
            requirement_id=guidance["id"],
            expected_version=1,
            text="Consider another area later.",
        ),
    )
    assert revised.status_code == 200, revised.text
    with service.database.session() as session:
        facts = list(session.scalars(select(MemoryRow).where(MemoryRow.research_id == research_id)))
        changes = [
            fact
            for fact in facts
            if fact.payload["operation"]["name"] == "material_adoption_changed"
        ]
        assert len(changes) == 2
        assert {tuple(fact.payload["operation"]["changed_aspects"]) for fact in changes} == {
            ("interpretations",),
            ("scope",),
        }
        facts = [fact for fact in facts if fact not in changes]
        assert len(facts) == 2
        details = {fact.payload["operation"]["name"]: fact for fact in facts}
        changed = details["interpretation_updated"].payload["operation"]
        assert changed["before"]["adoption"] == original["adoption"]
        assert changed["after"]["adoption"] == adopted["adoption"]
        scoped_change = details["material_scope_saved"].payload["operation"]
        assert scoped_change["inputs"][0]["adoption"] == adopted["adoption"]
        assert scoped_change["outputs"][0]["adoption"] == scoped.json()["materials"][0]["adoption"]
        record_id = details["interpretation_updated"].id
    result = client.get(root + f"/records/{record_id}")
    assert result.status_code == 200, result.text
    saved = result.json()
    assert saved["status"] == "active"
    assert saved["operation"]["basis"]["guidance"][0]["id"] == gid
    assert saved["operation"]["basis"]["guidance"][0]["origin"]["actor"] == "user"
    assert guidance["text"] in saved["operation"]["basis"]["guidance"][0]["content"]


def test_guidance_frozen_with_queued_preparation_is_not_completed_work(clients, monkeypatch):
    client, _, _ = clients
    research_id = create(client)["id"]
    root = "/api/researches/" + research_id
    owner = client.get("/api/auth/me").json()["id"]
    service = client.app.state.relationships.research
    with service.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        materials = source_materials(session, record, ["grambank:Y", "dplace:X"], y_id="grambank:Y")
        session.commit()
    preparation_foundation(service.preparations, monkeypatch)
    monkeypatch.setattr(service.evidence, "measurements", lambda _: None)
    dispatched = []
    monkeypatch.setattr(service.preparations, "dispatch", dispatched.append)
    response = client.post(
        root + "/requirements", json=op(text="Use the retained language and society observations.")
    )
    assert response.status_code == 200, response.text
    guidance = response.json()["requirements"][0]
    gid = f"requirement:{guidance['id']}:1"
    basis = {"guidance_ids": [gid], "reason": "Prepare the expert-selected measurements"}
    plan = service.save_plan(
        owner,
        research_id,
        SaveWorkspacePlan(
            **op(
                variables=materials,
                definition={"y_id": "grambank:Y", "society_collection_id": "EA"},
                operation_basis=basis,
            )
        ),
    )
    command = PrepareWorkspacePlan(**op(expected_version=plan["version"], operation_basis=basis))
    job = service.prepare_plan(owner, research_id, plan["id"], command)
    assert job["status"] == "queued"
    assert job["input"]["operation_basis"]["guidance"][0]["id"] == gid
    assert service.prepare_plan(owner, research_id, plan["id"], command) == job
    assert len(dispatched) == 1
    with service.database.session() as session:
        facts = list(session.scalars(select(MemoryRow).where(MemoryRow.research_id == research_id)))
        assert len(facts) == 2
        details = {fact.payload["operation"]["name"]: fact.payload["operation"] for fact in facts}
        assert details["analysis_configuration_saved"]["outcome"] == "succeeded"
        assert details["preparation_requested"]["outcome"] == "submitted"
        assert details["preparation_requested"]["inputs"][0]["adoption"] == materials[0]["adoption"]
        assert (
            session.get(ResearchRecord, research_id).payload["requirements"][0]["status"]
            == "active"
        )
