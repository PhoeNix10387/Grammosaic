"""Research adoption freezes meanings across shelf, scope and expert changes."""

from grammosaic.assistant.tasks.context import model_research_state
from grammosaic.data.measurements.models import CategoryInterpretation, Interpretation
from grammosaic.data.measurements.store import content_reference
from grammosaic.research.material_versions import store_for
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.measurements import definition, install_definitions
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_adoption_uses_definition_not_identifier_and_scope_keeps_local_reading(
    clients, monkeypatch
):
    client, _, _ = clients
    service = client.app.state.research
    source = definition("arbitrary:measure", kind="society")
    install_definitions(service, monkeypatch, {source.id: source})
    monkeypatch.setattr("grammosaic.research.material_scope._areas", lambda _: {"A"})
    root = "/api/researches/" + create(client)["id"]
    response = client.post(
        root + "/bag", json={"variables": [{"id": source.id, "sha256": "original"}]}
    )
    assert response.status_code == 200, response.text
    material = response.json()["materials"][0]
    assert material["scope"]["kind"] == "society"
    url = root + "/materials/" + material["id"] + "/interpretation"
    adopted = client.get(url).json()
    assert adopted["adopted"]
    changed = client.put(
        url,
        json={
            "measurement": adopted["measurement_ref"],
            "expected_interpretations": adopted["interpretation_refs"],
            "statement": "Known presence, unspecified type",
            "basis": "Expert reading of the definition",
            "category_rules": [
                {
                    "code": "b",
                    "semantic": "mixed",
                    "support": "project_interpreted",
                    "basis": "Expert reading",
                }
            ],
        },
    )
    assert changed.status_code == 200, changed.text
    research_id = root.rsplit("/", 1)[-1]
    research = service.get("user_a", research_id)
    original_context = model_research_state(service, "user_a", research_id, research)[
        "measurement_readings"
    ][material["id"]]
    scoped = client.post(
        root + "/materials/scope",
        json=op(material_ids=[material["id"]], scope={"kind": "society", "society_areas": ["A"]}),
    )
    assert scoped.status_code == 200, scoped.text
    scoped_material = scoped.json()["materials"][0]
    scoped_read = client.get(
        root + "/materials/" + scoped_material["id"] + "/interpretation"
    ).json()
    assert scoped_read["interpretation_refs"] == changed.json()["interpretation_refs"]
    # A shared correction changes a fresh research, never this research's adoption.
    with service.database.session() as session:
        store = store_for(session)
        store.save_interpretation(
            Interpretation(
                id="shared",
                measurement=content_reference(source),
                author="curator",
                statement="Revised public reading",
                basis="New evidence",
                category_rules=[
                    CategoryInterpretation(
                        code="b",
                        semantic="not_applicable",
                        support="project_interpreted",
                        basis="Source audit",
                    )
                ],
            )
        )
        session.commit()
    assert client.get(url).json()["interpretation_refs"] == changed.json()["interpretation_refs"]
    research = service.get("user_a", research_id)
    scoped_context = model_research_state(service, "user_a", research_id, research)[
        "measurement_readings"
    ][scoped_material["id"]]
    assert original_context["measurement"] == scoped_context["measurement"]
    assert scoped_context["scope"]["society_areas"] == ["A"]
    assert original_context["scope"] != scoped_context["scope"]
    assert original_context["adoption"] != scoped_context["adoption"]
    assert scoped_context["interpretations"] == original_context["interpretations"]
    assert [item["statement"] for item in scoped_context["interpretations"]] == [
        "Known presence, unspecified type"
    ]
    assert scoped_context["read"]["arguments"] == {"material_id": scoped_material["id"]}
    new_root = "/api/researches/" + create(client)["id"]
    fresh = client.post(new_root + "/bag", json={"variables": [material["measurement"]]}).json()[
        "materials"
    ][0]
    assert (
        client.get(new_root + "/materials/" + fresh["id"] + "/interpretation").json()[
            "interpretations"
        ][-1]["category_rules"][0]["semantic"]
        == "not_applicable"
    )
    preview = service.measurement_reading(
        "user_a", research_id, scoped_material["id"], include_current_material=True
    )
    assert preview.material.model_dump(mode="json") == scoped_material
    assert [ref.model_dump() for ref in preview.interpretation_refs] == (
        scoped_read["interpretation_refs"]
    )
    saved = client.post(
        root + "/materials/scope",
        json=op(
            material_ids=[scoped_material["id"]], input_materials=[scoped_material],
            scope=scoped_material["scope"], save_as_new=True,
        ),
    )
    assert saved.status_code == 200, saved.text
    copy = saved.json()["materials"][0]
    assert copy["id"] != scoped_material["id"]
    assert client.get(root + "/materials/" + copy["id"] + "/interpretation").json()[
        "interpretation_refs"
    ] == scoped_read["interpretation_refs"]
    assert (
        client.get(root + "/materials/" + scoped_material["id"] + "/interpretation").json()[
            "interpretation_refs"
        ]
        == scoped_read["interpretation_refs"]
    )


def test_wrong_side_is_checked_at_save_and_rolls_back(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.research
    source = definition("unprefixed", kind="language")
    install_definitions(service, monkeypatch, {source.id: source})
    study = create(client)
    root = "/api/researches/" + study["id"]
    response = client.post(
        root + "/bag", json={"variables": [{"id": source.id, "sha256": "original"}]}
    )
    response.raise_for_status()
    before = response.json()
    material = before["materials"][0]
    response = client.post(
        root + "/materials/scope",
        json=op(
            material_ids=[material["id"]],
            scope={"kind": "society"},
            save_as_new=True,
        ),
    )
    assert response.status_code == 409, response.text
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        assert record.payload["materials"] == before["materials"]
        assert record.payload["bag"] == before["bag"]
