"""Scoped material publication is atomic and independent of analysis plans."""

import pytest
from pydantic import ValidationError

from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.materials import derive_scope, material_for
from grammosaic.research.objects import ProcessingDraftContent
from tests.fixtures.measurements import adopt_materials
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def draft(identity="draft-a", scope=None):
    return dict(
        id=identity,
        measurement=dict(id="grambank:GB001", sha256="fixture"),
        name="Original",
        scope=scope or dict(kind="language"),
    )


def test_identity_scope_composition_and_draft_references():
    first = draft(scope=dict(kind="language", family_roots=["b", "a", "a"]))
    second = draft(scope=dict(kind="language", family_roots=["a", "b"]))

    def content(v):
        return {k: v[k] for k in ("measurement", "name", "scope")}

    original = material_for(content(first))
    other = material_for(content(second))
    assert original["id"] != other["id"]
    assert original["scope"] == other["scope"]
    renamed = material_for({**content(first), "name": "Renamed material"}, identity=original["id"])
    assert renamed["id"] == original["id"]
    assert renamed["name"] == "Renamed material"
    assert derive_scope([first, second]).family_roots == ["a", "b"]
    with pytest.raises(ConflictError):
        derive_scope([first, draft("other")])
    with pytest.raises(ValidationError):
        ProcessingDraftContent(variables=[first], focus=dict(variable_ids=["grambank:GB001"]))
    selected = ProcessingDraftContent(variables=[first], focus=dict(variable_ids=["draft-a"]))
    assert selected.focus.variable_ids == [selected.variables[0].id]
    assert selected.variables[0].measurement.id == "grambank:GB001"
    assert derive_scope(selected.variables).family_roots == ["a", "b"]


def test_publish_reuse_remove_and_preserve_exact_adoption(clients, monkeypatch):
    client, _, _ = clients
    root = "/api/researches/" + create(client)["id"]
    measurement = draft()["measurement"]
    (material,) = adopt_materials(client, root, monkeypatch, [measurement])
    removed = client.delete(root + "/bag/" + material["id"])
    removed.raise_for_status()
    assert removed.json()["bag"] == []
    assert removed.json()["materials"] == [material]
    failed = client.post(
        root + "/bag", json={"material_ids": [material["id"], "missing"], "variables": []}
    )
    assert failed.status_code == 409, failed.text
    assert client.get(root).json()["bag"] == []
    restored = client.post(root + "/bag", json={"variables": [measurement]}).json()
    assert restored["bag"] == [material["id"]]
    assert restored["materials"] == [material]


def test_exploration_uses_material_scope_not_external_filters(clients, monkeypatch):
    from grammosaic.research.material_description import material_query

    client, _, _ = clients
    service = client.app.state.research
    study = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    language, society = adopt_materials(
        client,
        "/api/researches/" + study,
        monkeypatch,
        [draft()["measurement"], {"id": "dplace:EA001", "sha256": "x"}],
    )
    ids = [language["id"], society["id"]]
    working = [
        {**language, "scope": {"kind": "language", "family_roots": ["family-a"]}},
        {**society, "scope": {"kind": "society", "society_areas": ["Area A"]}},
    ]
    request, inputs, _ = service.exploration_parameters(
        owner, study, dict(variables=ids, input_materials=working, offset=5, limit=10)
    )
    materials = [item for item, _ in inputs]
    query = material_query(request, materials)
    assert query.variables == ["grambank:GB001", "dplace:EA001"]
    assert query.column_ids == ids
    assert materials[0]["scope"]["family_roots"] == ["family-a"]
    assert materials[1]["scope"]["society_areas"] == ["Area A"]
    assert (query.offset, query.limit) == (5, 10)
    with pytest.raises(ValidationError):
        service.exploration_parameters(owner, study, dict(variables=ids, family_roots=[]))
    with pytest.raises(InvalidInputError, match="Material is not in this research"):
        service.exploration_parameters(owner, study, dict(variables=["grambank:GB001"]))


def test_independently_scoped_society_materials_remain_distinct(clients, monkeypatch):
    client, _, _ = clients
    monkeypatch.setattr(client.app.state.research, "exploration_assets", lambda: None)
    monkeypatch.setattr("grammosaic.research.material_scope._areas", lambda _: {"Area A", "Area B"})
    root = "/api/researches/" + create(client)["id"]
    language, first, second = adopt_materials(
        client,
        root,
        monkeypatch,
        [
            draft()["measurement"],
            {"id": "dplace:X1", "sha256": "x1"},
            {"id": "dplace:X2", "sha256": "x2"},
        ],
    )
    materials = [language]
    for item, area in [(first, "Area A"), (second, "Area B")]:
        response = client.post(
            root + "/materials/scope",
            json=op(material_ids=[item["id"]], scope={"kind": "society", "society_areas": [area]}),
        )
        response.raise_for_status()
        materials.extend(response.json()["materials"])
    assert [item["scope"]["society_areas"] for item in materials[1:]] == [["Area A"], ["Area B"]]
    with pytest.raises(ConflictError):
        derive_scope(materials)
    assert all(m["id"] in client.get(root).json()["bag"] for m in materials)


def test_saved_material_remains_readable_after_shelf_removal(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.research
    study = create(client)["id"]
    root = "/api/researches/" + study
    (material,) = adopt_materials(client, root, monkeypatch, [draft()["measurement"]])
    client.delete(root + "/bag/" + material["id"]).raise_for_status()
    owner = client.get("/api/auth/me").json()["id"]
    _, inputs, _ = service.exploration_parameters(owner, study, {"variables": [material["id"]]})
    assert inputs.columns[0][0]["adoption"] == material["adoption"]
    assert client.get(root).json()["bag"] == []
