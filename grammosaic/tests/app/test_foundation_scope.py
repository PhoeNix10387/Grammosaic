"""Scope directories read real source classification and Areas without preparations."""

from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.http import create_app
from grammosaic.app.storage import TABLES, ResearchRecord
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Base


@pytest.fixture(scope="module")
def foundation_scope(tmp_path_factory):
    pytest.importorskip("research_data.access")
    config = ResourceConfig(
        _env_file=None,
        environment="test",
        database_url_override=None,
        registration_invite_code="isolated-test-invitation",
        runtime_root=tmp_path_factory.mktemp("foundation-scope"),
        research_data_root=Path(__file__).resolve().parents[3] / "research-data",
    )
    app = create_app(config)
    initialize_accounts(app.state.database)
    Base.metadata.create_all(app.state.database.engine, tables=TABLES)
    service = app.state.assistant.store.service
    patch = pytest.MonkeyPatch()

    def no_prepared_assets():
        raise AssertionError("Scope directories must not load frozen preparation assets")

    patch.setattr(service.preparations.assets, "ready", no_prepared_assets)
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
        service.numerical_executor.shutdown(wait=True, cancel_futures=True)
        app.state.preparations.close()
        app.state.preparations.assets.close()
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
    from grammosaic.research.material_scope import execution_scope, normalize_scope
    from grammosaic.research.objects import LanguageMaterialScope, PlanScope, SocietyMaterialScope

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
    compiled = execution_scope(
        foundation, PlanScope(family_roots=[root], excluded_family_roots=[parent])
    )
    assert root in compiled.glottocodes
    assert leaf["glottocode"] not in compiled.glottocodes
    unknown = execution_scope(foundation, PlanScope(family_roots=["__unknown__"]))
    assert unknown.glottocodes == ["__unknown__"]
    area = foundation.connections.areas()[0]["Area"]
    assert normalize_scope(
        foundation, SocietyMaterialScope(kind="society", society_areas=[area])
    ).society_areas == [area]
    with pytest.raises(InvalidInputError):
        execution_scope(foundation, PlanScope(society_areas=["absent area"]))
