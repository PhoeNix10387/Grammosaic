"""Isolated owned relationship handles around saved no-fit fixtures."""

from concurrent.futures import Future
from types import SimpleNamespace

import pytest

from grammosaic.app.relationships.contracts import JobOut, SaveSpecification
from grammosaic.app.storage import PreparationRow, RelationshipJobRow, RelationshipResultRow
from grammosaic.modeling.methods import additive_service
from grammosaic.modeling.methods import relationship_runtime as domain
from tests.fixtures.modeling.additive_saved import saved as saved  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


class ManualQueue:
    def __init__(self):
        self.calls = []

    def submit(self, function, *args):
        self.calls.append((function, args))
        return Future()


@pytest.fixture
def owned(clients, saved, monkeypatch):
    a, b, config = clients
    input_dir, run_dir, input_id, result_id = saved
    monkeypatch.setattr(
        domain, "_run_r", lambda *a, **k: pytest.fail("No R in read/lifecycle checks")
    )
    r = a.post("/api/researches", json=op(question="Does the frozen Y relate to X?")).json()
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.relationships
    service.executor = ManualQueue()
    metadata = additive_service.read_input(input_dir, expected_input_id=input_id)
    spec = metadata["specification"]
    preparation = dict(
        preparation_job_id="preparation-job",
        preparation_id=metadata["bindings"]["source_preparation_id"],
        source_preparation_id=metadata["bindings"]["source_preparation_id"],
        catalog_context_id=metadata["bindings"]["catalog_context_id"],
    )
    with service.database.session() as session:
        session.add(
            PreparationRow(
                id="preparation-job",
                research_id=r["id"],
                owner_id=owner,
                status="ready",
                generation=1,
                payload={
                    "id": "preparation-job",
                    "research_id": r["id"],
                    "status": "ready",
                    "phase": "Ready",
                    "error": None,
                    "generation": 1,
                    "created_at": "synthetic",
                    "updated_at": "synthetic",
                    **{k: v for k, v in preparation.items() if k != "preparation_job_id"},
                    "ordinary_version": "analysis-wide-preparation-v1",
                    "frozen_binding_state": "verified",
                    "frozen_binding": {
                        "version": "frozen-preparation-binding-v1",
                        "state": "verified",
                        "source_preparation_id": preparation["source_preparation_id"],
                        "source_version": "analysis-wide-preparation-v1",
                        "catalog_context_id": preparation["catalog_context_id"],
                        "population_id": None,
                        "matching_id": None,
                        "actual_society_collection_id": spec["society_collection_id"],
                        "actual_society_collection_name": "Synthetic",
                        "request": {
                            "mode": "explicit",
                            "society_collection_id": spec["society_collection_id"],
                        },
                        "selection_method": "explicit",
                        "evidence": [],
                        "issues": [],
                    },
                    "input": {
                        "execution_input": metadata["execution_input"],
                        "research_version": r["version"],
                        "question": r["question"],
                        "measurements": [
                            m["measurement"] for m in r["materials"] if m["id"] in r["bag"]
                        ],
                        "response_variable_id": spec["y_id"],
                        "variables": [
                            spec["y_id"],
                            *[term["variable_id"] for term in spec["terms"]],
                        ],
                        "society_collection_id": spec["society_collection_id"],
                    },
                },
                binding={"ordinary": "ordinary", "catalog": "server-catalog"},
            )
        )
        session.commit()
    root = f"/api/researches/{r['id']}/relationships"
    command = op(
        preparation=preparation,
        specification=spec,
    )
    plan = service.save(owner, r["id"], SaveSpecification(**command))
    with service.database.session() as session:
        input_job = JobOut(
            id="input-job",
            research_id=r["id"],
            plan_id=plan["id"],
            revision=1,
            kind="input",
            status="ready",
            generation=1,
            created_at="now",
            updated_at="now",
            input_id=input_id,
        ).model_dump(mode="json")
        session.add(
            RelationshipJobRow(
                id="input-job",
                research_id=r["id"],
                plan_id=plan["id"],
                kind="input",
                status="ready",
                generation=1,
                payload=input_job,
                binding={
                    "directory": str(input_dir.relative_to(config.runtime_root)),
                    "plan": plan,
                    "owner": owner,
                },
            )
        )
        session.flush()
        job = JobOut(
            id="saved-run",
            research_id=r["id"],
            plan_id=plan["id"],
            revision=1,
            kind="run",
            status="succeeded",
            generation=1,
            created_at="now",
            updated_at="now",
            input_job_id="input-job",
            input_id=input_id,
            result_handle="saved-result",
            content_result_id=result_id,
        ).model_dump(mode="json")
        session.add(
            RelationshipJobRow(
                id="saved-run",
                research_id=r["id"],
                plan_id=plan["id"],
                kind="run",
                status="succeeded",
                generation=1,
                payload=job,
                binding={
                    "directory": str(run_dir.relative_to(config.runtime_root)),
                    "input_directory": str(input_dir.relative_to(config.runtime_root)),
                    "plan": plan,
                    "owner": owner,
                },
            )
        )
        session.flush()
        session.add(
            RelationshipResultRow(
                id="saved-result",
                run_id="saved-run",
                payload={
                    "input_job_id": "input-job",
                    "input_id": input_id,
                    "content_result_id": result_id,
                    "generation": 1,
                },
            )
        )
        session.commit()
    yield SimpleNamespace(
        a=a,
        b=b,
        root=root,
        research=a.get(f"/api/researches/{r['id']}").json(),
        owner=owner,
        service=service,
        config=config,
        input_dir=input_dir,
        run_dir=run_dir,
        input_id=input_id,
        result_id=result_id,
        plan=plan,
        command=command,
    )
