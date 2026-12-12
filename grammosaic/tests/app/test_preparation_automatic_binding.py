"""Queued request intent survives ready persistence and owned frozen reads."""

from types import SimpleNamespace as NS

import pytest

from grammosaic.app.storage import PreparationRow, ResearchRecord
from grammosaic.data.samples.frozen_review import FrozenPreparationReader
from grammosaic.data.samples.frozen_review_types import FrozenBinding
from grammosaic.research.objects import PrepareWorkspacePlan, SaveWorkspacePlan
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


@pytest.mark.parametrize("collection", [None, "EA"])
def test_ready_and_owned_reads_share_request_binding(clients, monkeypatch, collection):
    a, b, config = clients
    research = a.post("/api/researches", json=op()).json()
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.relationships.preparations
    monkeypatch.setattr(
        service.research.evidence,
        "cards",
        {v: {"sha256": "test"} for v in ("grambank:Y", "dplace:X", "grambank:Z")},
    )
    with service.database.session() as session:
        row = session.get(ResearchRecord, research["id"])
        from tests.fixtures.measurements import source_materials

        selected = source_materials(session, row, ["grambank:Y", "dplace:X"], y_id="grambank:Y")
        session.commit()
    catalog = NS(id="catalog", directory=config.runtime_root / "catalog", check=lambda: None)
    from tests.fixtures.measurements import preparation_foundation

    assets = preparation_foundation(service, monkeypatch)
    monkeypatch.setattr(service, "dispatch", lambda job: None)
    monkeypatch.setattr(service.research.evidence, "measurements", lambda values: None)
    plan = service.research.save_plan(
        owner,
        research["id"],
        SaveWorkspacePlan(
            **op(
                variables=selected,
                definition={"y_id": "grambank:Y", "society_collection_id": collection},
            )
        ),
    )
    queued = service.research.prepare_plan(
        owner,
        research["id"],
        plan["id"],
        PrepareWorkspacePlan(**op(expected_version=plan["version"])),
    )
    submitted = []
    monkeypatch.setattr(
        service.research.actions.runtime, "submit", lambda *args: submitted.append(args[-1])
    )
    with service.database.session() as session:
        original = session.get(ResearchRecord, research["id"]).payload["delegations"][-1]
        assert original["origin"] == "user_action" and original["status"] == "waiting"
        assert original["waiting"]["id"] == queued["id"]
    domain_binding = FrozenBinding(
        source_preparation_id="wide",
        source_version="analysis-wide-preparation-v1",
        population_id="population",
        matching_id="matching",
        catalog_context_id="catalog",
        request={"mode": "explicit", "society_collection_id": "EA"},
        actual_society_collection_id="EA",
        actual_society_collection_name=None,
        selection_method="explicit",
        state="verified",
        evidence=[],
        issues=[],
    )
    header = NS(
        id="wide",
        version=domain_binding.source_version,
        population_id="population",
        matching_id="matching",
        catalog_context_id="catalog",
    )
    monkeypatch.setattr(
        "grammosaic.data.samples.foundation_preparation.prepare_foundation_wide",
        lambda *a, **k: (header, None, catalog),
    )
    monkeypatch.setattr(
        "grammosaic.data.samples.analysis_wide.write_analysis_wide", lambda *a, **k: None
    )

    def open_domain(*args, **kwargs):
        assert kwargs["expected_preparation_id"] == "wide"
        reader = FrozenPreparationReader()
        reader._binding = domain_binding.model_copy(deep=True)
        reader._guard = None
        reader.catalog = catalog
        return reader

    monkeypatch.setattr(
        "grammosaic.data.samples.analysis_wide_reader.AnalysisWideReader.open", open_domain
    )
    monkeypatch.setattr("grammosaic.app.research.initial_analysis.resume", lambda *a: None)
    service._execute(queued["id"], queued["generation"], assets)
    ready = service.get(owner, research["id"], queued["id"])
    assert ready["status"] == "ready", ready
    assert len(submitted) == 1
    assert submitted[0]["background_delivery"]
    with service.database.session() as session:
        paths = session.get(PreparationRow, queued["id"]).binding
        assert paths["catalog"] == "catalog"
        assert service._path(paths, "catalog") == catalog.directory
        delivery = session.get(ResearchRecord, research["id"]).payload["delegations"][-1]
        assert delivery["id"] == original["id"]
        assert delivery["status"] == "delivering" and delivery["task_id"] == submitted[0]["id"]
    assert ready["frozen_binding"]["request"] == queued["input"]["request_intent"]
    assert ready["frozen_binding"]["actual_society_collection_id"] == "EA"
    base = f"/api/researches/{research['id']}/preparations/{queued['id']}/binding"
    request = {"expected_generation": 1, "source_preparation_id": "wide"}
    response = a.post(base, json=request)
    assert response.status_code == 200, response.text
    assert response.json()["value"] == ready["frozen_binding"]
    assert b.post(base, json=request).status_code == 404
    assert a.post(base, json={**request, "expected_generation": 2}).status_code == 409
    assert a.post(base, json={**request, "source_preparation_id": "other"}).status_code == 409

    # Real content changes still fail the full saved binding comparison.
    domain_binding.actual_society_collection_id = "OTHER"
    assert a.post(base, json=request).status_code == 409
    domain_binding.actual_society_collection_id = "EA"
    with service.database.session() as session:
        row = session.get(PreparationRow, queued["id"])
        changed = {"mode": "explicit", "society_collection_id": "OTHER"}
        row.payload = {**row.payload, "input": {**row.payload["input"], "request_intent": changed}}
        session.commit()
    assert a.post(base, json=request).status_code == 409
