"""Scoped material publication is atomic and independent of analysis plans."""

import pytest
from pydantic import ValidationError

from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.materials import derive_scope, material_for, trial_query
from grammosaic.research.objects import ResearchTrial, SaveWorkspacePlan
from tests.fixtures.measurements import definition, install_definitions
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op, seed_trial


def adopt_originals(client, root, values, monkeypatch):
    service = client.app.state.relationships.research
    install_definitions(
        service,
        monkeypatch,
        {
            value["measurement"]["id"]: definition(
                value["measurement"]["id"], name=value["name"], kind=value["scope"]["kind"]
            )
            for value in values
        },
    )
    response = client.post(
        root + "/bag", json=dict(variables=[value["measurement"] for value in values])
    )
    assert response.status_code == 200, response.text
    return response.json()["materials"]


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
        ResearchTrial(
            id="trial", version=1, variables=[first], focus=dict(variable_ids=["grambank:GB001"])
        )
    query = trial_query(
        dict(variables=[first], focus=dict(variable_ids=["draft-a"], sample_variables=None))
    )
    assert query.variables == ["grambank:GB001"]
    assert query.family_roots == ["a", "b"]
    with pytest.raises(ValidationError):
        SaveWorkspacePlan(**op(definition=dict(scope={})))


def test_publish_reuse_remove_and_preserve_exact_plan(clients, monkeypatch):
    a, _, _ = clients
    service = a.app.state.relationships.research
    monkeypatch.setattr(service.evidence, "measurements", lambda values: None)
    research = create(a)
    root = "/api/researches/" + research["id"]
    adopt_originals(a, root, [draft()], monkeypatch)
    trial = seed_trial(a, root, variables=[draft()], focus=dict(variable_ids=["draft-a"]))
    publish = op(expected_trial_version=trial["version"], item_ids=["draft-a"])
    response = a.post(root + "/trial/save-materials", json=publish)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["trial"]["id"] == trial["id"]
    assert result["trial"]["variables"][0]["adoption"] == result["materials"][0]["adoption"]
    assert result["plans"] == []
    assert len(result["bag"]) == len(result["materials"]) == 1
    material = result["materials"][0]
    plan = a.post(root + "/plans", json=op(variables=[material])).json()
    assert plan["variables"] == [material]
    response = a.delete(root + "/bag/" + material["id"])
    assert response.status_code == 200, response.text
    assert response.json()["bag"] == []
    assert response.json()["materials"] == [material]
    assert response.json()["plans"] == [plan]
    restored = a.post(
        root + "/trial/save-materials",
        json=op(expected_trial_version=trial["version"], item_ids=["draft-a"]),
    ).json()
    assert restored["bag"] == [material["id"]]
    failed = a.post(
        root + "/trial/save-materials",
        json=op(expected_trial_version=trial["version"], item_ids=["draft-a", "missing"]),
    )
    assert failed.status_code == 409
    assert a.get(root).json()["materials"] == [material]


def test_exploration_uses_material_scope_not_external_filters():
    from grammosaic.research.materials import exploration_query

    language = draft(scope=dict(kind="language", family_roots=["family-a"]))
    society = dict(
        id="draft-x",
        measurement=dict(id="dplace:EA001", sha256="x"),
        name="X",
        scope=dict(kind="society", society_areas=["Area A"]),
    )
    payload = dict(materials=[], trial=dict(variables=[language, society]))
    query = exploration_query(payload, dict(variables=["draft-a", "draft-x"], offset=5, limit=10))
    assert query.variables == ["grambank:GB001", "dplace:EA001"]
    assert query.family_roots == ["family-a"]
    assert query.society_areas == ["Area A"]
    assert (query.offset, query.limit) == (5, 10)
    with pytest.raises(ValidationError):
        exploration_query(payload, dict(variables=["draft-a"], family_roots=[]))
    with pytest.raises(InvalidInputError, match="material IDs or trial item IDs"):
        exploration_query(payload, dict(variables=["grambank:GB001"]))


def test_inconsistent_society_materials_save_as_draft_but_do_not_prepare(clients, monkeypatch):
    """A partial plan may be retained; execution must not silently intersect X scopes."""
    client, _, _ = clients
    service = client.app.state.relationships.research
    monkeypatch.setattr(service.evidence, "measurements", lambda _: None)
    monkeypatch.setattr(service.preparations.assets, "ready", lambda: None)
    monkeypatch.setattr(
        "grammosaic.research.material_scope._areas",
        lambda _: {"Area A", "Area B"},
    )
    root = "/api/researches/" + create(client)["id"]
    values = [draft("draft-y")]
    for identity, area in (("X1", "Area A"), ("X2", "Area B")):
        values.append(
            dict(
                id="draft-" + identity,
                measurement=dict(id="dplace:" + identity, sha256="synthetic-" + identity),
                name=identity,
                scope=dict(kind="society", society_areas=[area], excluded_society_areas=[]),
            )
        )
    adopt_originals(client, root, values, monkeypatch)
    trial = seed_trial(client, root, variables=values)
    response = client.post(
        root + "/trial/save-materials",
        json=op(
            expected_trial_version=trial["version"],
            item_ids=[v["id"] for v in values],
        ),
    )
    assert response.status_code == 200, response.text
    registry = {item["id"]: item for item in response.json()["materials"]}
    materials = [
        registry[
            next(
                item["source_material_id"]
                for item in response.json()["trial"]["variables"]
                if item["id"] == value["id"]
            )
        ]
        for value in values
    ]
    response = client.post(
        root + "/plans",
        json=op(
            variables=materials,
            definition=dict(
                y_id="grambank:GB001",
                y_codes={"0": 0, "1": 1},
                terms=[
                    dict(variable_id="dplace:" + identity, kind="continuous", unit="synthetic")
                    for identity in ("X1", "X2")
                ],
            ),
        ),
    )
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["scope"] is None
    calls = []
    monkeypatch.setattr(service.preparations, "create_in_session", lambda *a, **kw: calls.append(a))
    rejected = client.post(
        root + "/plans/" + plan["id"] + "/prepare", json=op(expected_version=plan["version"])
    )
    assert rejected.status_code == 409, rejected.text
    assert not calls
    assert client.get(root + "/plans/" + plan["id"]).json() == plan


def test_trial_can_reuse_saved_material_after_its_shelf_entry_is_removed(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.relationships.research
    monkeypatch.setattr(service.evidence, "measurements", lambda _: None)
    root = "/api/researches/" + create(client)["id"]
    original = draft()
    material = adopt_originals(client, root, [original], monkeypatch)[0]
    removed = client.delete(root + "/bag/" + material["id"])
    assert removed.status_code == 200, removed.text
    assert removed.json()["bag"] == []
    trial = seed_trial(client, root, variables=[{**original, "source_material_id": material["id"]}])
    assert client.get(root + "/trial").json() == trial
    assert client.get(root).json()["bag"] == []
