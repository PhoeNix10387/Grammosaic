"""Execution diagnostics and scientific counterexamples retain distinct original readings."""

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.inquiry_graph import graph_findings
from grammosaic.research.records import (
    SaveResearchRecord,
    read_records,
    save,
    task_citation_index,
)
from grammosaic.storage.workspace import ArtifactRow, CodeRunRow, TaskRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.fixture
def study(clients):
    client, _, _ = clients
    rid = create(client)["id"]
    service = client.app.state.research
    with service.database.session() as session:
        session.add(
            TaskRow(
                id="reader",
                research_id=rid,
                kind="assistant",
                status="succeeded",
                version=1,
                generation=1,
                payload={},
            )
        )
        for run, status in [("check", "failed"), ("contrast", "succeeded")]:
            session.add(
                CodeRunRow(
                    id=run,
                    research_id=rid,
                    operation_id=run,
                    payload={
                        "status": status,
                        "artifacts": [{"name": "partial.csv"}],
                        "stdout": "difference = 0",
                        "stderr": "line 1\nsingular",
                    },
                )
            )
        session.flush()
        for ref, tool, data in [
            (
                "failure",
                "code.execute",
                {
                    "id": "check",
                    "status": "failed",
                    "stderr": "singular",
                    "exit_code": 1,
                    "stdout": "difference = 0",
                },
            ),
            (
                "page",
                "code.read",
                {
                    "run_id": "check",
                    "run_status": "failed",
                    "text": "singular",
                    "text_field": "stderr",
                    "start_line": 2,
                },
            ),
            (
                "result",
                "code.read",
                {"id": "contrast", "status": "succeeded", "stdout": "difference = 0"},
            ),
        ]:
            session.add(
                ArtifactRow(
                    task_id="reader",
                    ref=ref,
                    payload={
                        "tool": tool,
                        "status": "ok",
                        "result_ref": ref,
                        "research_id": rid,
                        "data": {"value": data},
                    },
                )
            )
        session.commit()
    return service, client.get("/api/auth/me").json()["id"], rid


def finding(study, ref, run="check", challenges=(), **location):
    text = "Check did not complete" if run == "check" else "No difference in the contrast"
    return save(
        *study,
        SaveResearchRecord(
            **op(
                record_type="finding",
                judgment_kind="observation",
                basis="program_fact",
                title=text,
                summary=text,
                content=text,
                targets=[{"kind": "code", "id": run, **location}],
                evidence_refs=[ref],
                challenges_record_ids=list(challenges),
            )
        ),
    )


@pytest.mark.parametrize(
    "ref",
    [
        "failure#/data/value/status",
        "failure#/data/value/stderr",
        "failure#/data/value/exit_code",
        "page#/data/value/text",
    ],
)
def test_failure_reading_retains_the_exact_receipt_and_run(study, ref):
    finding(study, ref)
    service, owner, rid = study
    with service.database.session() as session:
        entries = read_records(session, service.owned(session, owner, rid), include_citations=True)
    [node] = graph_findings([{"id": "audit", "code_run_ids": ["check"]}], entries, grouped=False)
    assert node.cited_analysis_ids == ["audit"]
    [reading] = [r for r in node.readings if r.kind == "observation"]
    assert reading.id + "#" + reading.pointer == ref
    trace = read_trace(*study, reading)
    assert trace.original["run_status"] == "failed"
    assert any(link.target.id == "check" for link in trace.inputs)
    assert any(link.role == "cited" and link.target.id == node.id for link in trace.uses)
    if ref.startswith("page"):
        assert trace.original["text"] == "singular"
        assert "第 2 行" in trace.title


@pytest.mark.parametrize("ref", ["page#/data/value/text", "failure#/data/value/status"])
def test_diagnostic_does_not_attest_an_artifact_or_another_run(study, ref):
    with pytest.raises(InvalidInputError):
        finding(study, ref, artifact_name="partial.csv")
    with pytest.raises(InvalidInputError):
        finding(study, ref, run="contrast")


def test_successful_negative_contrast_remains_a_scientific_reading(study):
    hypothesis = save(
        *study,
        SaveResearchRecord(
            **op(
                record_type="finding",
                judgment_kind="hypothesis",
                basis="inference",
                title="Difference",
                summary="Expect a difference",
                content="Expect a difference",
            )
        ),
    )
    finding(study, "result#/data/value/stdout", "contrast", challenges=[hypothesis.id])
    service, owner, rid = study
    with service.database.session() as session:
        entries = read_records(session, service.owned(session, owner, rid), include_citations=True)
    nodes = graph_findings([], entries, grouped=False)
    [node] = [n for n in nodes if n.id != hypothesis.id]
    assert node.challenges_record_ids == [hypothesis.id]
    [reading] = node.readings
    assert reading.id == "contrast" and reading.pointer == "/stdout"
    assert read_trace(*study, reading).original["text"] == "difference = 0"


def test_only_explicit_diagnostics_of_the_requested_run_are_citable():
    receipt = {
        "tool": "code.read",
        "result_ref": "read",
        "input": {"run_id": "run"},
        "data": {"value": {"id": "run", "status": "timed_out", "error": "deadline"}},
    }
    assert not cited_objects(receipt)
    assert not cited_objects(receipt, "/data/value/stdout")
    assert cited_objects(receipt, "/data/value/error")
    receipt["input"]["run_id"] = "other"
    assert not cited_objects(receipt, "/data/value/error")


def test_answer_indexes_diagnostic_without_promoting_partial_stdout(study):
    service, _, rid = study
    ref = "failure#/data/value/stderr"
    output = {
        "claims": [
            {
                "basis": "program_fact",
                "evidence_refs": [
                    ref,
                    "failure",
                    "failure#/data/value/stdout",
                ],
            }
        ]
    }
    with service.database.session() as session:
        index = task_citation_index(session, rid, "reader", output)
    assert not index["citation_quantities"]
    assert list(index["citation_locations"]) == [ref]
    assert [(t["kind"], t["id"]) for t in index["citation_locations"][ref]] == [
        ("observation", "failure"),
        ("code", "check"),
    ]
