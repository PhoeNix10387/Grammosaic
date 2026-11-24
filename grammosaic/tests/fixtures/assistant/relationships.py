"""Owned synthetic relationship fixture shared by assistant integration checks."""

import hashlib
import json
from concurrent.futures import Future
from types import SimpleNamespace

import pytest

from grammosaic.app.relationships.contracts import JobOut, SaveSpecification
from grammosaic.app.storage import PreparationRow, RelationshipJobRow, RelationshipResultRow
from grammosaic.modeling.methods import additive_service as domain
from tests.fixtures.modeling.additive import reader_and_spec
from tests.fixtures.workspace import op


def install_synthetic_measurements(evidence, reader, monkeypatch):
    """Register miniature source cards with their real content hashes; keep validation active."""
    references = {}
    for variable in reader.source.variables:
        description = variable.description
        identity = description.id
        if ":" not in identity:
            identity = variable.source_reference.database + ":" + identity
        card = {
            "id": identity,
            "database": variable.source_reference.database,
            "source_snapshot": "synthetic",
            "parameter": {
                "ID": identity.split(":", 1)[1],
                "Name": description.name,
                "Description": description.definition,
                "type": description.value_domain.declared_scale,
                "unit": description.value_domain.unit,
            },
            "codes": [
                {"ID": category.code, "Name": category.label, "Description": category.description}
                for category in description.value_domain.categories
            ],
        }
        raw = (json.dumps(card, ensure_ascii=False, sort_keys=True) + "\n").encode()
        reference = {"id": identity, "sha256": hashlib.sha256(raw).hexdigest()}
        monkeypatch.setitem(evidence.cards, identity, reference)
        monkeypatch.setitem(evidence._payloads, identity, card)
        references[identity] = reference
    evidence.measurements(list(references.values()))
    return references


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
        domain.storage, "_run_r", lambda *a, **k: pytest.fail("No R in read/lifecycle checks")
    )
    r = a.post("/api/researches", json=op(question="Does the frozen Y relate to X?")).json()
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.relationships
    service.executor = ManualQueue()
    spec = domain.read_input(input_dir, expected_input_id=input_id)["specification"]
    reader, _ = reader_and_spec(("nominal",))
    frozen_binding = reader.binding()
    assert frozen_binding.source_preparation_id == spec["source_preparation_id"]
    preparation = dict(
        preparation_job_id="preparation-job",
        preparation_id=frozen_binding.source_preparation_id,
        source_preparation_id=spec["source_preparation_id"],
        catalog_context_id=frozen_binding.catalog_context_id,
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
                    "ordinary_version": "analysis-wide-preparation-v1",
                    "frozen_binding": frozen_binding.model_dump(mode="json"),
                    "frozen_binding_state": frozen_binding.state,
                    **{k: v for k, v in preparation.items() if k != "preparation_job_id"},
                    "input": {
                        "execution_input": reader.header.execution_input.model_dump(mode="json"),
                        "research_version": r["version"],
                        "question": r["question"],
                        "measurements": [
                            m["measurement"] for m in r["materials"] if m["id"] in r["bag"]
                        ],
                        "response_variable_id": spec["y_id"],
                        "variables": [spec["y_id"], *[t["variable_id"] for t in spec["terms"]]],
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
        research=r,
        owner=owner,
        service=service,
        config=config,
        reader=reader,
        input_dir=input_dir,
        run_dir=run_dir,
        input_id=input_id,
        result_id=result_id,
        plan=plan,
        command=command,
    )
