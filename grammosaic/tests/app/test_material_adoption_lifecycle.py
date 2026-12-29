"""Current material editing and retained scientific adoption stay independent."""

from copy import deepcopy

import pytest

from grammosaic.data.measurements.models import Category, ContentReference
from grammosaic.data.measurements.store import MeasurementStore
from grammosaic.research.exploration_inputs import exploration_inputs, transform_inputs
from grammosaic.research.material_versions import store_for
from grammosaic.research.materials import matching_material
from grammosaic.research.objects import Material, ResearchExplorationQuery
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.measurements import definition, install_definitions
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def setup(client, monkeypatch, *, source=None):
    service = client.app.state.research
    source = source or definition("synthetic:society", kind="society")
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


def test_comparison_checks_boolean_and_numeric_codes_separately(clients, monkeypatch):
    client, _, _ = clients
    source = definition("synthetic:society", kind="society")
    source.value_domain.categories.append(Category(code=1, label="One"))
    root, material = setup(client, monkeypatch, source=source)

    def query(code):
        return {
            "variables": [material["id"]],
            "input_materials": [{**material, "included_codes": [code]}],
        }

    response = client.post(
        root + "/exploration/compare", json={"left": query(1), "right": query(True)}
    )
    assert response.status_code == 400, response.text
    assert "Included category codes must belong" in response.json()["detail"]


def test_draft_reads_each_version_once_and_only_new_meanings_are_written(clients, monkeypatch):
    client, _, _ = clients
    root, original = setup(client, monkeypatch)
    service = client.app.state.research
    study = root.rsplit("/", 1)[-1]
    with service.database.session() as session:
        record = session.get(ResearchRecord, study)
        store = store_for(session)
        statements = []
        store.db.set_trace_callback(statements.append)
        try:
            (_, selected), = transform_inputs(
                session, record, [original["id"]], [Material(**original)]
            )
            assert len(statements) == 3  # adoption, definition, single interpretation
            assert all(sql.startswith("SELECT") for sql in statements)
            statements.clear()
            assert matching_material(store, record, original, selected) == original
            assert len(statements) == 1 and statements[0].startswith("SELECT")
        finally:
            store.db.set_trace_callback(None)

    written = []
    save = MeasurementStore.save_interpretation

    def save_new(store, value):
        written.append(value.id)
        return save(store, value)

    monkeypatch.setattr(MeasurementStore, "save_interpretation", save_new)
    monkeypatch.setattr(
        MeasurementStore, "save_definition", lambda *_: pytest.fail("Rewriting the definition")
    )
    selected = scope(client, root, original, {"kind": "society", "society_areas": ["A"]})
    selected.raise_for_status()
    assert not written
    updated = interpret(client, root, selected.json()["materials"][0])
    assert written == [updated["interpretation_refs"][-1]["id"]]


def test_parallel_readings_keep_independent_material_identity(clients, monkeypatch):
    client, _, _ = clients
    root, original = setup(client, monkeypatch)
    duplicate = scope(client, root, original, original["scope"], save_as_new=True)
    assert duplicate.status_code == 200, duplicate.text
    other = duplicate.json()["materials"][0]
    assert other["id"] != original["id"]
    # Parallel material columns are valid in exploration, but the transform
    # interface uses measurement IDs and cannot collapse them into one input.
    for copies, error in (
        ([other, original], "in order"),
        ([original, other], "不同的测量"),
    ):
        response = client.post(
            root + "/materials/transform",
            json=op(
                input_variable_ids=[original["id"], other["id"]],
                input_materials=copies,
                method={"kind": "composite", "mode": "any"},
            ),
        )
        assert response.status_code == 400 and error in response.json()["detail"], response.text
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


def test_frozen_adoption_and_old_working_copy_survive_current_edits(clients, monkeypatch):
    client, _, _ = clients
    root, old = setup(client, monkeypatch)
    retained = deepcopy(old)
    service = client.app.state.research
    research_id = root.rsplit("/", 1)[-1]
    with service.database.session() as session:
        ref = ContentReference.model_validate(old["adoption"])
        frozen = store_for(session).adoption_content(research_id, ref)
    changed = interpret(client, root, old)
    updated = current(client, root, old["id"])
    assert updated["adoption"] != old["adoption"]
    response = scope(client, root, updated, {"kind": "society", "society_areas": ["A"]})
    assert response.status_code == 200, response.text
    newest = response.json()["materials"][0]
    assert newest["id"] == old["id"]
    assert newest["adoption"] != updated["adoption"]
    exact = ResearchExplorationQuery(variables=[old["id"]], input_materials=[old])
    latest = ResearchExplorationQuery(variables=[old["id"]])
    with service.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        assert store_for(session).adoption_content(research_id, ref) == frozen
        (prior, previous), = exploration_inputs(session, research_id, record.payload, exact)
        (current_input, latest_reading), = exploration_inputs(
            session, research_id, record.payload, latest
        )
        assert previous.interpretation_refs != latest_reading.interpretation_refs
        assert latest_reading.interpretations[-1].category_rules[0].semantic == "mixed"
        assert prior["adoption"] == old["adoption"]
        assert prior["scope"]["society_areas"] is None
        assert current_input["adoption"] == newest["adoption"]
        assert current_input["scope"]["society_areas"] == ["A"]
        from grammosaic.errors import InvalidInputError

        wrong_side = ResearchExplorationQuery(
            variables=[old["id"]], input_materials=[{**old, "scope": {"kind": "language"}}]
        )
        with pytest.raises(InvalidInputError, match="object kind"):
            exploration_inputs(session, research_id, record.payload, wrong_side)
        assert [ref.model_dump(mode="json") for ref in frozen.interpretations] != changed[
            "interpretation_refs"
        ]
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
        item.model_dump(mode="json") for item in previous.interpretations
    ] == copy_reading["interpretations"]
