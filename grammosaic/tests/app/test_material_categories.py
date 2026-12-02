"""Synthetic category adoption lifecycle, independent of source stores."""

import pytest

from grammosaic.app.storage import ResearchRecord
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.materials import scope_materials, select_material_categories
from grammosaic.research.objects import Material, ScopeMaterials, SelectMaterialCategories
from tests.fixtures.measurements import definition, install_definitions
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_category_selection_clone_history_receipt_and_plan(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.relationships.research
    install_definitions(service, monkeypatch, {"grambank:GB001": definition("grambank:GB001")})
    research = create(client)
    root = "/api/researches/" + research["id"]
    response = client.post(
        root + "/bag", json={"variables": [{"id": "grambank:GB001", "sha256": "fixture"}]}
    )
    assert response.status_code == 200, response.text
    original = response.json()["materials"][0]
    plan = client.post(root + "/plans", json=op(variables=[original])).json()
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id

    def select(**kwargs):
        command = SelectMaterialCategories(**op(material_id=original["id"], **kwargs))
        return select_material_categories(service, owner, research["id"], command)

    clone = select(included_codes=None, save_as_new=True)["materials"][0]
    assert clone["id"] != original["id"]
    assert clone["measurement"] == original["measurement"]
    assert clone["scope"] == original["scope"]
    command = SelectMaterialCategories(**op(material_id=original["id"], included_codes=["a"]))
    http_selected = client.post(
        root + "/materials/categories", json=command.model_dump(mode="json")
    )
    assert http_selected.status_code == 200, http_selected.text
    assert set(http_selected.json()) == {"materials"}
    selected = select_material_categories(service, owner, research["id"], command)
    assert selected["materials"] == http_selected.json()["materials"]
    assert select_material_categories(service, owner, research["id"], command) == selected
    assert selected["materials"][0]["included_codes"] == ["a"]
    assert selected["materials"][0]["adoption"] != original["adoption"]
    from types import SimpleNamespace

    from grammosaic.assistant.tools.handlers.materials import MaterialsTools
    from grammosaic.assistant.tools.handlers.workspace import WorkspaceTools
    from grammosaic.assistant.tools.types import Invocation

    class Handler(MaterialsTools, WorkspaceTools):
        pass

    handler = Handler()
    handler.service = SimpleNamespace(
        select_material_categories=lambda *args, **kwargs: selected,
        assistant_state=service.assistant_state,
    )
    ctx = Invocation(
        owner=owner,
        research_id=research["id"],
        research=research,
        task_id="task",
        task_generation=1,
    )
    receipt = handler.material_categories(ctx, command)["value"]
    assert ctx.research["materials"][0]["adoption"] == selected["materials"][0]["adoption"]
    assert receipt["change"]["before"]["included_codes"] is None
    assert receipt["change"]["after"]["included_codes"] == ["a"]
    assert "samples have not been recomputed" in receipt["effect"]
    change = selected["change"]
    assert change["before"] == {
        "material_id": original["id"],
        "adoption": original["adoption"],
        "included_codes": None,
    }
    assert change["after"]["included_codes"] == ["a"]
    assert change["changed_aspects"] == ["included_codes"]
    assert change["unchanged_aspects"] == [
        "measurement",
        "interpretations",
        "scope",
        "representation",
    ]
    assert change["adoption_change_record_id"].startswith("adoption-change:")
    unchanged = select(included_codes=["a"])["change"]
    assert unchanged["changed_aspects"] == []
    assert unchanged["before"] == unchanged["after"]
    assert unchanged["adoption_change_record_id"] is None
    with service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        refreshed = next(item for item in record.payload["plans"] if item["id"] == plan["id"])
        assert refreshed["version"] == plan["version"] + 1
        assert refreshed["variables"][0]["included_codes"] == ["a"]
    scoped = scope_materials(
        service,
        owner,
        research["id"],
        ScopeMaterials(
            **op(
                material_ids=[original["id"]],
                scope=selected["materials"][0]["scope"],
                save_as_new=True,
            )
        ),
    )["materials"][0]
    assert scoped["included_codes"] == ["a"]
    assert scoped["id"] != original["id"]
    with pytest.raises(ConflictError):
        select(included_codes=[], input_material=Material.model_validate(original))
    retained = select(
        included_codes=[], input_material=Material.model_validate(original), save_as_new=True
    )
    assert retained["change"]["before"]["included_codes"] is None
    assert retained["change"]["after"]["included_codes"] == []
    assert retained["change"]["adoption_change_record_id"] is None
    retained = retained["materials"][0]
    assert retained["included_codes"] == []
    assert retained["id"] != original["id"]
    with pytest.raises(InvalidInputError):
        select(included_codes=["not-a-category"])


@pytest.mark.parametrize("saved_codes,requested_codes", [([True], [1]), ([1], [True]), (None, [])])
def test_frozen_input_rejects_selection_override(monkeypatch, saved_codes, requested_codes):
    from types import SimpleNamespace

    from grammosaic.research import preparation_adoptions as module
    from grammosaic.data.measurements.models import Adoption, ContentReference
    from grammosaic.data.measurements.store import adoption_reference

    adoption = Adoption(research_id="study", material_id="material",
                        measurement=ContentReference(id="source", digest="a" * 64),
                        scope={"kind": "language"}, included_codes=saved_codes)
    monkeypatch.setattr(
        module, "store_for", lambda session: SimpleNamespace(adoption=lambda *args: adoption)
    )
    material = {"id": "material", "measurement": {"id": "source"},
                "adoption": adoption_reference(adoption).model_dump(),
                "scope": {"kind": "language"}, "included_codes": requested_codes}
    with pytest.raises(ConflictError):
        module.freeze_preparation(None, SimpleNamespace(id="study"), "execution", [material], {})


@pytest.mark.parametrize(
    "initial,reordered,changed",
    [
        (["a", "b"], ["b", "a"], ["a"]),
        ([True, 1], [1, True], [1]),
        ([1, "1"], ["1", 1], ["1"]),
        ([], [], None),
        (None, None, []),
    ],
)
def test_category_set_reorder_preserves_adoption_and_preparation_bindings(
    clients, monkeypatch, initial, reordered, changed
):
    from copy import deepcopy

    from grammosaic.data.measurements.models import Category
    from grammosaic.research.measurement_interpretations import store_for

    client, _, _ = clients
    service = client.app.state.relationships.research
    measurement = definition("grambank:GB001")
    measurement.value_domain.categories.extend(
        [
            Category(code=True, label="Boolean"),
            Category(code=1, label="Number"),
            Category(code="1", label="String"),
        ]
    )
    install_definitions(service, monkeypatch, {measurement.id: measurement})
    research = create(client)
    root = "/api/researches/" + research["id"]
    response = client.post(
        root + "/bag", json={"variables": [{"id": measurement.id, "sha256": "fixture"}]}
    )
    assert response.status_code == 200, response.text
    material = response.json()["materials"][0]
    response = client.post(
        root + "/materials/categories",
        json=op(material_id=material["id"], included_codes=initial),
    )
    assert response.status_code == 200, response.text
    selected = response.json()["materials"][0]
    response = client.post(root + "/plans", json=op(variables=[selected]))
    assert response.status_code == 200, response.text
    plan = response.json()
    with service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        plans = deepcopy(record.payload["plans"])
        saved = next(item for item in plans if item["id"] == plan["id"])
        saved.update(
            preparation_job_id="retained-preparation", analysis_plan_id="retained-analysis"
        )
        record.payload = {**record.payload, "plans": plans}
        frozen = (
            store_for(session)
            .freeze_input(research["id"], "retained-execution", [selected["id"]])
            .model_dump(mode="json")
        )
        session.commit()

    response = client.post(
        root + "/materials/categories",
        json=op(material_id=selected["id"], included_codes=reordered),
    )
    assert response.status_code == 200, response.text
    assert response.json()["materials"][0] == selected
    with service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        saved = next(item for item in record.payload["plans"] if item["id"] == plan["id"])
        assert saved["version"] == plan["version"]
        assert saved["preparation_job_id"] == "retained-preparation"
        assert saved["analysis_plan_id"] == "retained-analysis"

    response = client.post(
        root + "/materials/categories",
        json=op(material_id=selected["id"], included_codes=changed),
    )
    assert response.status_code == 200, response.text
    updated = response.json()["materials"][0]
    assert updated["adoption"] != selected["adoption"]
    assert updated["included_codes"] == changed
    with service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        saved = next(item for item in record.payload["plans"] if item["id"] == plan["id"])
        assert saved["version"] == plan["version"] + 1
        assert saved["preparation_job_id"] is None
        assert saved["analysis_plan_id"] is None
        assert saved["variables"] == [updated]
        assert (
            store_for(session)
            .execution_input(research["id"], "retained-execution")
            .model_dump(mode="json")
            == frozen
        )
