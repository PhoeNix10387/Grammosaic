"""A read summary can support its exact frozen input, without inventing a direct read."""

from types import SimpleNamespace

import pytest

from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.research.records import SaveResearchRecord, read_records, save
from grammosaic.storage.workspace import ArtifactRow, CodeRunRow, TaskRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.fixture
def summary(clients):
    client, _, _ = clients
    research = create(client)
    service = client.app.state.research
    owner = client.get("/api/auth/me").json()["id"]
    with service.database.session() as session:
        session.add_all([
            CodeRunRow(id="audit", research_id=research["id"], operation_id="audit", payload={
                "status": "succeeded",
                "artifacts": [{"name": "audit.json", "sha256": "a" * 64},
                              {"name": "other.json", "sha256": "b" * 64}],
            }),
            CodeRunRow(id="summary", research_id=research["id"], operation_id="summary", payload={
                "status": "succeeded", "resolved_files": [{
                    "kind": "artifact", "name": "input.json", "sha256": "a" * 64,
                    "provenance": {"run_id": "audit", "artifact": {
                        "name": "audit.json", "sha256": "a" * 64,
                    }},
                }],
            }),
            TaskRow(id="reader", research_id=research["id"], kind="assistant",
                    status="succeeded", version=1, generation=1, payload={}),
        ])
        session.flush()
        session.add(ArtifactRow(task_id="reader", ref="summary-read", payload={
            "status": "ok", "tool": "code.artifact",
            "data": {"value": {"run_id": "summary", "name": "summary.json"}},
        }))
        session.commit()
    return SimpleNamespace(service=service, owner=owner, research=research, client=client)


def finding(lab, artifact="audit.json", refs=None):
    return save(lab.service, lab.owner, lab.research["id"], SaveResearchRecord(**op(
        record_type="finding", judgment_kind="observation", basis="program_fact",
        title="File check", summary="Raw inventory", content="The read summary reports rows.",
        targets=[{"kind": "code", "id": "audit", "artifact_name": artifact}],
        evidence_refs=refs if refs is not None else ["summary-read"],
    )))


@pytest.mark.parametrize("artifact", ["audit.json", None])
def test_summary_supports_exact_source_and_keeps_actual_read_reference(summary, artifact):
    entry = finding(summary, artifact)
    assert entry.targets[0].id == "audit"
    assert entry.evidence_refs == ["summary-read"]
    with summary.service.database.session() as session:
        row = summary.service.owned(session, summary.owner, summary.research["id"])
        saved = next(r for r in read_records(session, row) if r.id == entry.id)
    assert saved.evidence_refs == ["summary-read"]
    assert saved.targets[0].artifact_name == artifact
    assert "bindings" not in saved.model_dump()


def test_finding_uses_exact_reported_reader_and_cites_its_saved_receipt(summary):
    import json

    lab = summary
    with pytest.raises(InvalidInputError) as rejected:
        finding(lab, "other.json")
    assert json.loads(str(rejected.value).split("Read target: ")[1]) == {
        "tool": "code.artifact",
        "arguments": {"run_id": "audit", "name": "other.json"},
    }
    with lab.service.database.session() as session:
        session.add(ArtifactRow(task_id="reader", ref="original-read", payload={
            "status": "ok", "tool": "code.artifact",
            "data": {"value": {"run_id": "audit", "name": "other.json", "content": "original"}},
        }))
        session.commit()
    entry = finding(lab, "other.json", ["original-read#/data/value/content"])
    assert entry.targets[0].id == "audit"
    assert entry.evidence_refs == ["original-read#/data/value/content"]


@pytest.mark.parametrize("change", [
    "wrong_run", "wrong_sha", "wrong_provenance_sha", "wrong_kind", "narrated_only",
    "failed_summary", "failed_source", "foreign_summary", "foreign_source", "transitive",
])
def test_summary_requires_successful_owned_direct_immutable_input(summary, change):
    lab = summary
    foreign = create(lab.client) if change.startswith("foreign") else None
    with lab.service.database.session() as session:
        run = session.get(CodeRunRow, "summary")
        source = session.get(CodeRunRow, "audit")
        payload = {**run.payload}
        item = {**payload["resolved_files"][0]}
        provenance = {**item["provenance"], "artifact": {**item["provenance"]["artifact"]}}
        if change in {"wrong_run", "transitive"}:
            provenance["run_id"] = "intermediate"
        elif change == "wrong_sha":
            item["sha256"] = "c" * 64
        elif change == "wrong_provenance_sha":
            provenance["artifact"]["sha256"] = "c" * 64
        elif change == "wrong_kind":
            item["kind"] = "upload"
        elif change == "failed_summary":
            payload["status"] = "failed"
        elif change == "failed_source":
            source.payload = {**source.payload, "status": "failed"}
        elif change == "foreign_summary":
            run.research_id = foreign["id"]
        elif change == "foreign_source":
            source.research_id = foreign["id"]
        if change == "transitive":
            session.add(CodeRunRow(
                id="intermediate", research_id=lab.research["id"], operation_id="intermediate",
                payload=run.payload,
            ))
        elif change == "wrong_run":
            session.add(CodeRunRow(
                id="intermediate", research_id=lab.research["id"], operation_id="intermediate",
                payload={"status": "succeeded", "artifacts": source.payload["artifacts"]},
            ))
        item["provenance"] = provenance
        payload["resolved_files"] = [] if change == "narrated_only" else [item]
        payload["description"] = "This summary reads audit/audit.json"
        run.payload = payload
        session.commit()
    with pytest.raises((InvalidInputError, NotFoundError)) as error:
        finding(lab)
    if change != "foreign_source":  # Ownership validation rejects the target even earlier.
        assert isinstance(error.value, InvalidInputError)
        assert "directly read runs: summary" in str(error.value)


def test_summary_cannot_support_another_artifact_from_same_run(summary):
    with pytest.raises(InvalidInputError, match="Target run: audit"):
        finding(summary, "other.json")


def test_existing_direct_run_read_still_supports_finding(summary):
    with summary.service.database.session() as session:
        receipt = session.get(ArtifactRow, ("reader", "summary-read"))
        receipt.payload = {"status": "ok", "tool": "code.read", "data": {"value": {"id": "audit"}}}
        session.commit()
    assert finding(summary).targets[0].id == "audit"


@pytest.mark.parametrize("receipt_change", ["failed_read", "untrusted_tool"])
def test_summary_requires_actual_successful_code_read_receipt(summary, receipt_change):
    with summary.service.database.session() as session:
        receipt = session.get(ArtifactRow, ("reader", "summary-read"))
        receipt.payload = {
            **receipt.payload,
            **({"status": "error"} if receipt_change == "failed_read"
               else {"tool": "workspace.report.read"}),
        }
        session.commit()
    with pytest.raises((InvalidInputError, NotFoundError)):
        finding(summary)
