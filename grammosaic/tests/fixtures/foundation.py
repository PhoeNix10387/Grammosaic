"""Shared isolated application and study setup for foundation integration tests."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.http import create_app
from grammosaic.app.storage import TABLES, ResearchRecord
from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Base


@pytest.fixture(scope="module")
def foundation_app(tmp_path_factory):
    # Exercise the installed default with an isolated application research store.
    pytest.importorskip("research_data.access")
    config = ResourceConfig(
        _env_file=None,
        environment="test",
        database_url_override=None,
        registration_invite_code="isolated-test-invitation",
        runtime_root=tmp_path_factory.mktemp("foundation-http"),
    )
    app = create_app(config)
    initialize_accounts(app.state.database)
    Base.metadata.create_all(app.state.database.engine, tables=TABLES)
    service = app.state.assistant.store.service
    patch = pytest.MonkeyPatch()

    def no_prepared_assets(*args, **kwargs):
        raise AssertionError("Source definitions and material adoption must not load preparations")

    patch.setattr(service.preparations.assets, "ready", no_prepared_assets)
    # No lifespan: no recovery, warmup, workers, model calls or public-data builds.
    client = TestClient(app, headers={"Origin": "http://localhost:9019"})
    registration = client.post(
        "/api/auth/register",
        json={
            "username": "foundation-researcher",
            "password": "isolated-foundation-test-password",
            "invite_code": "isolated-test-invitation",
        },
    )
    registration.raise_for_status()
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


def setup_study(client, service, variables):
    response = client.post("/api/researches", json={"operation_id": str(uuid4())})
    response.raise_for_status()
    identity = response.json()["id"]
    root = f"/api/researches/{identity}"
    refs = [{key: service.evidence.cards[v][key] for key in ("id", "sha256")} for v in variables]
    response = client.post(root + "/bag", json={"variables": refs})
    response.raise_for_status()
    materials = {m["measurement"]["id"]: m for m in response.json()["materials"]}
    with service.database.session() as session:
        owner = session.get(ResearchRecord, identity).owner_id
    return identity, root, owner, materials


def saved_sample(foundation_app, columns):
    client, service = foundation_app
    study, root, owner, _ = setup_study(client, service, columns)
    response = client.post(
        root + "/data-connections/read",
        json={"kind": "coverage", "measurement_ids": columns},
    )
    response.raise_for_status()
    summary = response.json()["summary"]
    sample = summary.get("matched_sample") or summary["sample"]
    return service, owner, study, sample["sample_ref"]
