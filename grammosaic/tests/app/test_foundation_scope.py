"""Scope directories read real source classification and Areas without preparations."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.http import create_app
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Base
from grammosaic.storage.workspace import TABLES, ResearchRecord


@pytest.fixture(scope="module")
def foundation_scope(tmp_path_factory):
    pytest.importorskip("research_data.access")
    config = ResourceConfig(
        _env_file=None,
        environment="test",
        database_url_override=None,
        registration_invite_code="isolated-test-invitation",
        runtime_root=tmp_path_factory.mktemp("foundation-scope"),
    )
    app = create_app(config)
    initialize_accounts(app.state.database)
    Base.metadata.create_all(app.state.database.engine, tables=TABLES)
    service = app.state.assistant.store.service
    patch = pytest.MonkeyPatch()

    def no_warmup():
        raise AssertionError("Scope lookups must not warm up unrelated sources")

    patch.setattr(service.assets, "warmup", no_warmup)
    client = TestClient(app, headers={"Origin": "http://localhost:9019"})
    client.post(
        "/api/auth/register",
        json={
            "username": "scope-reader",
            "password": "isolated-foundation-scope-password",
            "invite_code": "isolated-test-invitation",
        },
    ).raise_for_status()
    try:
        yield client, service
    finally:
        client.close()
        patch.undo()
        app.state.assistant.close()
        service.numerical_executor.shutdown()
        app.state.assets.close()
        app.state.database.dispose()


def test_http_and_assistant_share_real_classification_and_area_directory(foundation_scope):
    client, service = foundation_scope
    created = client.post("/api/researches", json={"operation_id": str(uuid4())})
    created.raise_for_status()
    research_id = created.json()["id"]
    response = client.get(f"/api/researches/{research_id}/material-scope-options")
    response.raise_for_status()
    options = response.json()
    with service.evidence.foundation.open("glottolog") as reader:
        original = list(reader.nodes())
    expected = [
        {"id": row["glottocode"], "name": row["name"], "parent_id": row["parent_id"]}
        for row in sorted(original, key=lambda row: row["glottocode"])
    ] + [{"id": "__unknown__", "name": "未知分类", "parent_id": None}]
    assert options["nodes"] == expected
    assert options["areas"] == sorted(
        {*[row["Area"] for row in service.evidence.foundation.connections.areas()], "__unknown__"}
    )
    assert any(row["parent_id"] for row in options["nodes"])
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research_id).owner_id
    tools = ResearchTools(service, service.config)
    context = tools.begin(owner, research_id)
    root = next(row for row in options["nodes"] if row["parent_id"] is None)
    for query, expected_items in (
        (
            {"kind": "language", "parent_id": root["id"]},
            [row for row in options["nodes"] if row["parent_id"] == root["id"]],
        ),
        ({"kind": "language", "query": "__unknown__"}, [expected[-1]]),
        ({"kind": "society"}, [{"id": area, "name": area} for area in options["areas"]]),
    ):
        result = tools.call(context, "workspace.scope_options", {**query, "limit": 100})
        assert result.status == "ok", result.model_dump()
        assert result.data["value"]["items"] == expected_items[:100]
        assert result.data["value"]["total"] == len(expected_items)
    assert client.get(f"/api/researches/{research_id}/material-scope-options").json() == options


def test_foundation_normalization_and_execution_follow_real_ancestry(foundation_scope):
    from grammosaic.errors import InvalidInputError
    from grammosaic.research.material_scope import normalize_scope
    from grammosaic.research.objects import LanguageMaterialScope, SocietyMaterialScope

    _, service = foundation_scope
    foundation = service.evidence.foundation
    nodes = foundation.connections.classification_nodes()
    leaf = next(n for n in nodes if len(n["ancestors"]) >= 2)
    root, parent = leaf["ancestors"][0], leaf["ancestors"][-1]
    normalized = normalize_scope(
        foundation,
        LanguageMaterialScope(
            kind="language",
            family_roots=[root, parent],
            excluded_family_roots=[parent, leaf["glottocode"]],
        ),
    )
    assert normalized.family_roots == [root]
    assert normalized.excluded_family_roots == [parent]
    from grammosaic.data.exploration import explore_data

    lookup = {row["glottocode"]: {*row["ancestors"], row["glottocode"]} for row in nodes}

    def selected(**scope):
        rows = explore_data(
            foundation, service.evidence, {"variables": ["wals:81A"], **scope}, full_population=True
        ).observations
        return {o.object_key: lookup.get(o.glottocode, {"__unknown__"}) for o in rows}

    full = selected()
    # Require nested subgroups that both include real languages, not an empty intersection.
    paths = [path for path in full.values() if len(path) >= 3]
    assert paths
    from collections import Counter

    sizes = Counter(code for path in paths for code in path)
    parent, child = next(
        (p, c)
        for path in paths
        for c in path
        for p in lookup.get(c, set())
        if sizes[p] > sizes[c] >= 2
    )
    actual = selected(family_roots=[parent], excluded_family_roots=[child])
    assert actual == {
        key: path for key, path in full.items() if parent in path and child not in path
    }
    assert selected(family_roots=["__unknown__"]) == {
        key: path for key, path in full.items() if "__unknown__" in path
    }
    area = foundation.connections.areas()[0]["Area"]
    assert normalize_scope(
        foundation, SocietyMaterialScope(kind="society", society_areas=[area])
    ).society_areas == [area]
    with pytest.raises(InvalidInputError):
        normalize_scope(
            foundation, SocietyMaterialScope(kind="society", society_areas=["absent area"])
        )
