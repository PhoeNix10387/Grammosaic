"""Independent review lifecycle with saved nodes and synthetic model responses."""
# ruff: noqa: F401,F811

import asyncio
import json
from uuid import uuid4

import pytest


from grammosaic.app.report_publication import require_report_covered
from grammosaic.app.storage import (
    ArtifactRow,
    CodeRunRow,
    MemoryRow,
    RelationshipJobRow,
    RelationshipPlanRow,
    RelationshipResultRow,
    ReportRow,
    TaskRow,
)
from grammosaic.assistant.tasks import reviewers
from grammosaic.assistant.tasks.context import bounded_worker_context
from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.handlers.workers import ReviewRequest, ReviewResolve, ReviewResponse
from grammosaic.assistant.tools.types import Invocation, ToolFailure
from grammosaic.assistant.tools.worker_scope import check_worker_call
from grammosaic.errors import ConflictError
from grammosaic.research.memory_contracts import MemoryEntry, ScientificConcern
from tests.fixtures.assistant.frozen_reviews import finish
from tests.fixtures.assistant.native import current_frame
from tests.fixtures.workspace import clients, create

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


@pytest.fixture
def case(clients, monkeypatch):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    owner = client.get("/api/auth/me").json()["id"]
    submitted = []
    monkeypatch.setattr(runtime, "submit", lambda *a: submitted.append(a))
    parent = runtime.store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=research["version"],
            question="Investigate the question using the actual available evidence.",
        ),
    )
    ctx = Invocation(
        owner,
        research["id"],
        parent["input"],
        task_id=parent["id"],
        task_generation=parent["generation"],
    )
    return runtime, ctx, submitted


def record(runtime, ctx, identity="finding", revision=1, **extra):
    value = MemoryEntry.model_validate(
        {
            "id": identity,
            "kind": "evidence",
            "record_type": "finding",
            "judgment_kind": "interpretation",
            "text": "A provisional association.",
            "title": "Association",
            "summary": "A provisional association.",
            "basis": "inference",
            **extra,
        }
    )
    with runtime.store.database.session() as session:
        session.add(
            MemoryRow(
                id=identity,
                research_id=ctx.research_id,
                revision=revision,
                payload=value.model_dump(mode="json"),
            )
        )
        session.commit()
    return value


def test_delivery_treatment_does_not_create_closure_but_real_closure_is_reviewable(case):
    from grammosaic.research.memory_contracts import ClosureReview

    runtime, ctx, _ = case
    before = reviewers.snapshot(runtime, ctx)["nodes"]
    record(
        runtime, ctx, "delivery-treatment", record_type="reason", judgment_kind=None,
        summary="Read back the revised document and handled its review concerns.",
        targets=[{"kind": "report", "id": "revised-report"}],
    )
    assert reviewers.snapshot(runtime, ctx)["nodes"] == before
    record(
        runtime, ctx, "scientific-closure", 2, record_type="reason", judgment_kind=None,
        closure_review=ClosureReview(
            outcome="evidence_limited", answer="Only the sampled population is supported.",
            stop_reason="Available evidence cannot resolve the wider population.",
            remaining_uncertainties=["Unobserved populations"],
        ),
    )
    assert "closure:scientific-closure" in reviewers.snapshot(runtime, ctx)["nodes"]


def test_report_review_covers_actual_saved_document_not_closure_or_draft(case):
    runtime, ctx, _ = case
    document = {
        "id": "report-one",
        "html": "<p>Actual final claim</p>",
        "created_at": "2026-11-15T01:00:00Z",
        "materials": {"narrative": {"title": "Author claim"}, "evidence": []},
    }
    with runtime.store.database.session() as session:
        session.add(ReportRow(id=document["id"], research_id=ctx.research_id, payload=document))
        session.commit()
    baseline = reviewers.snapshot(runtime, ctx)
    key = "report:report-one"
    assert key in baseline["nodes"]
    assert "Actual final claim" not in str(baseline["facts"])
    child = reviewers.refresh(runtime, ctx)[0]
    saved = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    assert saved["worker"]["review"]["subject"] == "report"
    assert set(saved["worker"]["review"]["facts"]["nodes"]) == {key}
    author = reviewers.author_context(runtime, ctx, saved["worker"]["review"])
    assert author["documents"][0]["read"]["arguments"] == {
        "report_id": "report-one",
        "reading": "body",
    }
    finish(runtime, child)
    with runtime.store.database.session() as session:
        research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
        with pytest.raises(ToolFailure, match="actual body"):
            require_report_covered(session, research, "report-one")
        session.add(
            ArtifactRow(
                task_id=child["id"],
                ref="read-body",
                payload={
                    "tool": "workspace.report.read",
                    "status": "ok",
                    "input": {"report_id": "report-one", "reading": "body"},
                    "data": {"value": {"body": "Actual final claim"}},
                },
            )
        )
        session.flush()
        assert require_report_covered(session, research, "report-one") == []
        session.commit()
    consultation = reviewers.refresh(
        runtime,
        ctx,
        request=ReviewRequest(
            operation_id=uuid4().hex,
            question="Check the inference in this report",
            rationale="A consequential alternative needs assessment",
        ),
    )
    assert any(item["id"] != child["id"] for item in consultation)
    with runtime.store.database.session() as session:
        research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
        with pytest.raises(ToolFailure, match="actual body"):
            require_report_covered(session, research, "report-one")
    # A progress export is not a replacement authored document or new review event.
    with runtime.store.database.session() as session:
        session.add(
            ReportRow(
                id="progress",
                research_id=ctx.research_id,
                payload={
                    "id": "progress",
                    "html": "progress",
                    "created_at": "2026-11-15T02:00:00Z",
                    "materials": {"narrative": None},
                },
            )
        )
        session.commit()
    assert reviewers.snapshot(runtime, ctx)["nodes"] == baseline["nodes"]
    # A different saved document cannot borrow the first document's scientific coverage.
    with runtime.store.database.session() as session:
        session.add(
            ReportRow(
                id="report-two",
                research_id=ctx.research_id,
                payload={
                    **document,
                    "id": "report-two",
                    "html": "<p>Changed claim</p>",
                    "created_at": "2026-11-15T03:00:00Z",
                },
            )
        )
        session.commit()
        research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
        with pytest.raises(ToolFailure, match="actual body"):
            require_report_covered(session, research, "report-two")
    assert "report:report-two" in reviewers.snapshot(runtime, ctx)["nodes"]
    assert key not in reviewers.snapshot(runtime, ctx)["nodes"]


def test_report_editions_share_manual_and_automatic_scientific_review(case):
    runtime, ctx, submitted = case

    def save(identity, *, mandate="mandate", qualification="", evidence_ref="source:a",
             sample="measurement:a", title="Association", layout_only=False):
        payload = {
            "id": identity, "research_id": ctx.research_id,
            "authored_for_delegation_id": mandate,
            "created_at": identity, "html": f"<h1>{identity}</h1><p>Observed association</p>",
            "materials": {
                "narrative": {
                    "title": title,
                    "answer": {
                        "text": (
                            "Observed\n**association**" if layout_only else "Observed association"
                        ),
                        "citation_status": "resolved" if layout_only else "not_applicable",
                        "basis": "inference",
                        "qualification": qualification, "evidence_refs": [evidence_ref],
                    },
                },
                "research": {"bag": [
                    {"id": "population", "measurement": {"id": sample}},
                    *([{"id": "unrelated", "measurement": {"id": "measurement:extra"}}]
                      if layout_only else []),
                ]},
                "plans": [{"id": "unrelated-plan"}] if layout_only else [],
                "evidence": [{
                    "reference": evidence_ref, "tool": "code.execute",
                    "binding": {"material_id": "population"},
                }],
            },
        }
        with runtime.store.database.session() as session:
            session.add(ReportRow(id=identity, research_id=ctx.research_id, payload=payload))
            session.commit()
        return payload

    def request(identity):
        return ReviewRequest(
            operation_id=uuid4().hex, report_id=identity, question="Check the scientific claim",
            rationale="Assess the supporting sample",
        )

    original = save("01-original")
    child = reviewers.refresh(runtime, ctx)[0]
    edition = save("02-layout", layout_only=True)
    assert [item["id"] for item in reviewers.refresh(
        runtime, ctx, request=request(edition["id"])
    )] == [child["id"]]
    finish(runtime, child)
    with runtime.store.database.session() as session:
        research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
        with pytest.raises(ToolFailure, match="actual body"):
            require_report_covered(session, research, edition["id"])
        session.add(ArtifactRow(
            task_id=child["id"], ref="read-original",
            payload={
                "tool": "workspace.report.read", "status": "ok",
                "input": {"report_id": original["id"], "reading": "body"},
            },
        ))
        session.commit()
        assert require_report_covered(session, research, edition["id"]) == []
    assert len(submitted) == 1

    changes = (
        save("03-qualification", qualification="Only in this population"),
        save("04-evidence", evidence_ref="source:b"),
        save("05-sample", sample="measurement:b"),
        save("06-opposite-title", title="Association reverses direction"),
        save("07-another-mandate", mandate="another-mandate"),
    )
    with runtime.store.database.session() as session:
        research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
        for document in changes:
            with pytest.raises(ToolFailure, match="actual body"):
                require_report_covered(session, research, document["id"])
    manual = reviewers.refresh(runtime, ctx, request=request(changes[-1]["id"]))
    assert len(submitted) == 2
    assert {item["id"] for item in reviewers.refresh(runtime, ctx)} == {
        item["id"] for item in manual
    }


def test_linked_closure_and_document_can_receive_one_exact_review(case):
    from grammosaic.research.memory_contracts import ClosureReview

    runtime, ctx, submitted = case
    closure = record(
        runtime, ctx, "closure-review", record_type="reason", judgment_kind=None,
        closure_review=ClosureReview(
            outcome="evidence_limited", answer="The sample supports a directional clue.",
            stop_reason="Insufficient overlap for a joint estimate.",
            remaining_uncertainties=["Effects in other populations"],
        ),
    )
    with runtime.store.database.session() as session:
        session.add(ReportRow(id="linked", research_id=ctx.research_id, payload={
            "id": "linked", "created_at": "today", "html": "<p>Matched association</p>",
            "materials": {
                "narrative": {"title": "Matched association"}, "evidence": [],
                "closure_record_id": closure.id,
            },
        }))
        session.commit()
    request = ReviewRequest(
        operation_id=uuid4().hex, report_id="linked", question="Check whether to stop",
        rationale="Verify the claim and its stop reason",
    )
    child = reviewers.refresh(runtime, ctx, request=request)[0]
    assert set(child["review"]) == {"report:linked", "closure:closure-review"}
    saved = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    reading = reviewers.author_context(runtime, ctx, saved["worker"]["review"])
    assert reading["documents"][0]["report_id"] == "linked"
    assert reading["reasoning"]["closure:closure-review"]["closure_review"]["stop_reason"] == (
        "Insufficient overlap for a joint estimate."
    )
    assert reviewers.refresh(runtime, ctx)[0]["id"] == child["id"]
    assert len(submitted) == 1


def test_saved_predictive_receipt_names_current_reader_without_replacing_history(case, monkeypatch):
    runtime, ctx, _ = case
    from grammosaic.assistant.tasks import session as saved_session

    args = {"input_job_id": "original-input", "kind": "posterior", "result_id": "original-fit"}
    receipt = {
        "tool": "analysis.predictive",
        "input": args,
        "status": "ok",
        "data": {"value": {"status": "running"}},
    }
    monkeypatch.setattr(saved_session, "saved_evidence", lambda *a: receipt)
    item = reviewers.source_evidence_directory(runtime.store.service, ctx, ["receipt"])[0]
    assert item["reading_identity"] == "immutable_saved_receipt"
    assert item["current_read"] == {"tool": "analysis.predictive", "arguments": args}
    assert receipt["data"]["value"]["status"] == "running"


def test_report_reviewer_skipping_actual_document_is_incomplete_and_can_retry(case):
    runtime, ctx, _ = case
    with runtime.store.database.session() as session:
        session.add(
            ReportRow(
                id="unread",
                research_id=ctx.research_id,
                payload={
                    "id": "unread",
                    "html": "<p>Claim</p>",
                    "created_at": "today",
                    "materials": {"narrative": {"title": "Report"}, "evidence": []},
                },
            )
        )
        session.commit()
    child = reviewers.refresh(runtime, ctx)[0]
    row = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    worker = Invocation(
        ctx.owner,
        ctx.research_id,
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
        worker_scope=row["worker"],
    )

    def emit(kind, data):
        return runtime.store.write(row["id"], row["generation"], kind, data)

    tools = DurableTools(runtime, row, row["generation"], emit)

    class Client:
        async def respond(self, **kwargs):
            return {
                "output": [
                    {
                        "type": "function_call",
                        "name": "finish",
                        "call_id": uuid4().hex,
                        "arguments": json.dumps(
                            {
                                "disposition": "answer",
                                "report": {
                                    "worker_output": {
                                        "summary": "No concern",
                                        "actual_read_scope": [],
                                        "findings": [],
                                        "contrary_evidence": [],
                                        "limitations": [],
                                        "evidence_refs": [],
                                        "requests": [],
                                        "review_concerns": [],
                                    }
                                },
                            }
                        ),
                    }
                ]
            }, {}

    try:
        result = asyncio.run(runtime._assist_worker(tools, worker, row, emit, Client()))
        assert result["disposition"] == "blocked"
        assert "Actual saved report body" in result["worker_output"]["limitations"][-1]
        runtime.store.write(row["id"], row["generation"], "result", result, status="succeeded")
        retry = reviewers.refresh(
            runtime,
            ctx,
            request=ReviewRequest(
                operation_id=uuid4().hex,
                question="Read the actual report",
                rationale="The previous reader skipped its document",
                retry_worker_id=row["id"],
            ),
        )
        assert any(item["id"] != row["id"] and item["status"] == "queued" for item in retry)
    finally:
        tools.close()


def test_automatic_nodes_merge_and_ordinary_changes_do_not_retrigger(case, monkeypatch):
    runtime, ctx, submitted = case
    assert reviewers.refresh(runtime, ctx) == []
    record(runtime, ctx)
    record(runtime, ctx, "finding2", 2)
    result = reviewers.refresh(runtime, ctx)
    assert len(result) == 1 and len(submitted) == 1
    assert len(result[0]["review"]) == 2
    child = runtime.store.get(ctx.owner, ctx.research_id, result[0]["id"])
    assert child["worker"]["review"]["facts"]["goal"] == ctx.research["question"]
    assert "A provisional association." not in str(child["worker"]["review"]["facts"])
    assert "A provisional association." in str(child["worker"]["review"]["reasoning"])
    finish(runtime, child)
    original = runtime.store.service.get
    monkeypatch.setattr(
        runtime.store.service,
        "get",
        lambda *a, **kw: {
            **original(*a, **kw),
            "title": "New decorative title",
            "notes": "Different UI note",
        },
    )
    reviewers.refresh(runtime, ctx)
    assert len(submitted) == 1
    reviewers.require_handled(runtime, ctx)


@pytest.mark.parametrize("basis", ["source", "program_fact", "unknown"])
def test_file_observations_do_not_initiate_review_but_remain_consultable(case, basis):
    runtime, ctx, submitted = case
    with runtime.store.database.session() as session:
        session.add(CodeRunRow(
            id="temporary-audit", research_id=ctx.research_id,
            operation_id="temporary-audit",
            payload={
                "status": "succeeded", "inputs": {"records": [1, 2, 3]},
                "code": "print(len(records))",
                "science_choices": {
                    "estimand": "Raw record count", "sample_selection": "All file rows",
                    "method": "Inventory", "weighting": "None",
                    "rationale": "Describe the uploaded file before adoption.",
                },
            },
        ))
        session.commit()
    record(
        runtime, ctx, "file-audit", basis=basis, judgment_kind="observation",
        title="File inventory and field meanings",
        targets=[{"kind": "code", "id": "temporary-audit"}],
    )
    assert reviewers.refresh(runtime, ctx) == []
    assert submitted == []
    consulted = reviewers.refresh(
        runtime, ctx,
        request=ReviewRequest(
            operation_id=uuid4().hex,
            question="Check the saved file audit.", rationale="Expert request.",
        ),
    )
    assert len(consulted) == 1
    child = runtime.store.get(ctx.owner, ctx.research_id, consulted[0]["id"])
    assert "finding:file-audit" in child["worker"]["review"]["nodes"]


@pytest.mark.parametrize("extra", [
    {
        "basis": "researcher_decision", "judgment_kind": "observation",
        "summary": "Adopt a binary measurement of gender for the study.",
        "targets": [{"kind": "material", "id": "adopted-measurement"}],
    },
    {
        "basis": "researcher_decision", "judgment_kind": "observation",
        "summary": "Exclude conflicting source rows from the adopted sample.",
        "targets": [{"kind": "code", "id": "sample-derivation"}],
    },
    {"basis": "inference", "judgment_kind": "interpretation"},
    {"basis": "program_fact", "targets": [{"kind": "result", "id": "analysis-result"}]},
    {"basis": "program_fact", "bindings": [{"analysis_result": "analysis-result"}]},
])
def test_saved_scientific_choices_and_analysis_initiate_review(case, extra):
    runtime, ctx, submitted = case
    record(runtime, ctx, "scientific-checkpoint", **extra)
    assert len(reviewers.refresh(runtime, ctx)) == 1
    assert len(submitted) == 1


def test_resolution_diagnostic_names_ineffective_records_and_keeps_effective_ids(case):
    runtime, ctx, _ = case
    record(runtime, ctx, "original")
    child = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, child)
    record(
        runtime,
        ctx,
        "replacement",
        2,
        action="correct",
        supersedes="original",
        status="needs_review",
        related_record_ids=["missing-dependency"],
        review_reasons=["Changed basis requires judgment check: dependency"],
    )
    record(runtime, ctx, "effective-treatment", 3, record_type="reason", judgment_kind=None)
    with pytest.raises(ConflictError) as error:
        reviewers.resolve(
            runtime,
            ctx,
            ReviewResolve(
                operation_id=uuid4().hex,
                worker_id=child["id"],
                summary="Actual treatment",
                record_ids=["original", "replacement", "effective-treatment"],
                responses=[],
            ),
        )
    message = str(error.value)
    assert '"record_id": "original", "status": "superseded"' in message
    assert '"replacement_id": "replacement", "replacement_status": "needs_review"' in message
    assert '"record_id": "replacement", "status": "needs_review"' in message
    assert "missing-dependency" in message
    assert '"effective_record_ids": ["effective-treatment"]' in message
    saved = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    assert not saved.get("review_resolution")


def test_resolution_reports_replacement_propagation_self_trigger_without_changing_edges(case):
    from grammosaic.research.memory_contracts import ClosureReview

    runtime, ctx, _ = case
    closure = ClosureReview(
        outcome="evidence_limited",
        answer="Evidence remains limited.",
        stop_reason="No further data.",
    )
    record(runtime, ctx, "old-closure", closure_review=closure, source_task=ctx.task_id)
    child = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, child)
    record(runtime, ctx, "new-finding", 2, related_record_ids=["old-closure"])
    record(
        runtime,
        ctx,
        "current-closure",
        3,
        action="correct",
        supersedes="old-closure",
        related_record_ids=["new-finding"],
        closure_review=closure,
        source_task=ctx.task_id,
    )
    with runtime.store.database.session() as session:
        before = {
            identity: dict(session.get(MemoryRow, identity).payload)
            for identity in ("old-closure", "new-finding", "current-closure")
        }
    with pytest.raises(ConflictError) as error:
        reviewers.resolve(
            runtime,
            ctx,
            ReviewResolve(
                operation_id=uuid4().hex,
                worker_id=child["id"],
                summary="Record actual treatment",
                record_ids=["current-closure", "new-finding"],
                responses=[],
            ),
        )
    message = str(error.value)
    details, _ = json.JSONDecoder().raw_decode(message[message.index("{") :])
    current = next(
        item for item in details["invalid_records"] if item["record_id"] == "current-closure"
    )
    assert current["self_trigger"] is True
    assert current["related_record_ids"] == ["new-finding"]
    impact = next(
        item
        for item in current["pending_impacts"]
        if item["trigger_record_id"] == "current-closure"
    )
    assert impact["dependency_record_id"] == "new-finding"
    assert impact["dependency_related_records"] == [
        {"record_id": "old-closure", "status": "superseded", "superseded_by": "current-closure"}
    ]
    assert "Read that finding and correct its actual supporting records" in message
    with runtime.store.database.session() as session:
        for identity, original in before.items():
            assert session.get(MemoryRow, identity).payload == original
        assert not session.get(TaskRow, child["id"]).payload.get("review_resolution")


def test_resolution_covers_explicit_finding_replacement_without_approving_unrelated_science(case):
    runtime, ctx, _ = case
    record(runtime, ctx, "reviewed")
    child = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, child, concerns=[{"question": "Is the scope too broad?"}])
    record(
        runtime, ctx, "revised", 2, action="correct", supersedes="reviewed", source_task=ctx.task_id
    )
    record(runtime, ctx, "unrelated-science", 3)
    args = ReviewResolve(
        operation_id=uuid4().hex,
        worker_id=child["id"],
        summary="Narrowed the reviewed finding",
        record_ids=["revised", "unrelated-science"],
        responses=[ReviewResponse(concern_index=0, disposition="revised", reason="Scope narrowed")],
    )
    with pytest.raises(ConflictError, match="current replacement"):
        reviewers.resolve(runtime, ctx, args.model_copy(update={"record_ids": ["unrelated-science"]}))
    result = reviewers.resolve(runtime, ctx, args)
    with runtime.store.database.session() as session:
        coverage = dict(session.get(TaskRow, child["id"]).payload["review_resolution_nodes"])
    assert set(coverage) == {"finding:revised"}
    assert reviewers.resolve(runtime, ctx, args) == result
    with runtime.store.database.session() as session:
        assert session.get(TaskRow, child["id"]).payload["review_resolution_nodes"] == coverage
    with pytest.raises(ConflictError, match="already has a saved disposition"):
        reviewers.resolve(
            runtime, ctx, args.model_copy(update={"summary": "Different disposition"})
        )
    assert set(reviewers.refresh(runtime, ctx)[0]["review"]) == {"finding:unrelated-science"}


def research_delegation(
    runtime,
    ctx,
    *,
    identity="current-mandate",
    status="active",
    request="Explain the saved evidence.",
):
    from grammosaic.research.delegations import ResearchDelegation, put
    from grammosaic.research.workspace import now

    with runtime.store.database.session() as session:
        research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
        parent = session.get(TaskRow, ctx.task_id)
        parent.payload = {**parent.payload, "delegation_id": identity}
        put(
            research,
            ResearchDelegation(
                id=identity,
                request=request,
                origin="user_action",
                task_id=parent.id,
                deliverable="research",
                status=status,
                created_at=now(),
                updated_at=now(),
            ).model_dump(mode="json"),
        )
        session.commit()


def test_completed_current_delegation_stops_automatic_review_after_delivery(case, monkeypatch):
    runtime, ctx, submitted = case
    research_delegation(runtime, ctx)
    record(runtime, ctx)
    child = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, child)
    record(runtime, ctx, "delivered-report-finding", 2)
    research_delegation(runtime, ctx, status="completed")

    def forbidden(*args, **kwargs):
        pytest.fail("A completed mandate must not scan or restart automatic review")

    monkeypatch.setattr(reviewers, "snapshot", forbidden)
    monkeypatch.setattr(reviewers, "start_worker", forbidden)
    assert reviewers.refresh(runtime, ctx) == []
    assert reviewers.refresh(runtime, ctx, research=ctx.research) == []
    assert len(submitted) == 1


@pytest.mark.parametrize("current", ["active", "new_mandate", "new_task"])
def test_changed_evidence_still_triggers_review_outside_completed_current_mandate(case, current):
    runtime, ctx, submitted = case
    research_delegation(runtime, ctx, identity="previous-mandate", status="completed")
    if current == "active":
        research_delegation(runtime, ctx)
    else:
        with runtime.store.database.session() as session:
            previous = session.get(TaskRow, ctx.task_id)
            next_task = TaskRow(
                id="new-user-task",
                research_id=ctx.research_id,
                kind=previous.kind,
                status="running",
                version=1,
                generation=1,
                payload={
                    key: value
                    for key, value in previous.payload.items()
                    if key not in {"delegation_id", "user_message_event_id", "delegated_request"}
                },
            )
            session.add(next_task)
            session.commit()
        ctx.task_id = next_task.id
        if current == "new_mandate":
            research_delegation(runtime, ctx, identity="new-mandate")
    record(runtime, ctx)
    child = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, child)
    record(runtime, ctx, "changed-evidence", 2)
    changed = reviewers.refresh(runtime, ctx)
    assert len(submitted) == 2
    assert any("finding:changed-evidence" in item["review"] for item in changed)


def test_completed_current_mandate_still_allows_explicit_consultation(case):
    runtime, ctx, submitted = case
    research_delegation(runtime, ctx, status="completed")
    record(runtime, ctx)
    request = ReviewRequest(
        operation_id=uuid4().hex,
        question="Does the delivered answer need reconsideration?",
        rationale="Inspect an explicitly raised scientific question after delivery.",
    )
    child = reviewers.refresh(runtime, ctx, request=request)[0]
    assert len(submitted) == 1
    assert any(key.startswith("consult:") for key in child["review"])
    saved = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    assert saved["worker"]["review"]["consultation"] is True


def test_code_scope_facts_use_manifest_and_sources_without_inline_tables(case):
    runtime, ctx, _ = case
    inputs = {"posterior": {"unit": "probability", "draws": [0.123456789] * 10000}}
    source_refs = [{"result_ref": "result-actual", "tool": "analysis.predictive"}]
    files = [
        {
            "name": "observations",
            "kind": "sample",
            "sha256": "actual-sha",
            "rows": 507,
            "provenance": {
                "unit": "language",
                "input_id": "actual-input",
                "members": ["saved-source-row"] * 10000,
            },
        }
    ]
    with runtime.store.database.session() as session:
        session.add(
            CodeRunRow(
                id="saved-code",
                research_id=ctx.research_id,
                operation_id="saved-code-operation",
                payload={
                    "status": "succeeded",
                    "inputs": inputs,
                    "resolved_files": files,
                    "source_refs": source_refs,
                    "code": "author reasoning",
                },
            )
        )
        session.commit()
    saved = reviewers.snapshot(runtime, ctx)
    key = next(k for k in saved["nodes"] if k.startswith("scope:code:"))
    fact = saved["facts"]["nodes"][key]
    assert "inputs" not in fact
    assert "0.123456789" not in json.dumps(saved["facts"])
    assert "author reasoning" not in json.dumps(saved["facts"])
    assert fact["input_manifest"][0]["object_name"] == "posterior"
    assert fact["source_refs"] == source_refs
    assert fact["files"] == [{key: value for key, value in files[0].items() if key != "provenance"}]
    assert "saved-source-row" not in json.dumps(saved["facts"])
    assert fact["science_choices_declared"] is False and fact["science_choices"] is None
    assert fact["run_id"] == "saved-code"
    with runtime.store.database.session() as session:
        row = session.get(CodeRunRow, "saved-code")
        row.payload = {
            **row.payload,
            "inputs": {"posterior": {"unit": "probability", "draws": [0.5] * 10000}},
        }
        session.commit()
    changed = reviewers.snapshot(runtime, ctx)
    assert changed["nodes"] != saved["nodes"]


@pytest.mark.parametrize(
    ("field", "changed"),
    [
        ("sample_selection", "Include only records with X at least 3."),
        ("weighting", "Give languages equal total weight within each family."),
        ("estimand", "Compare language-level risk differences within regions."),
        ("method", "Estimate uncertainty by resampling whole families."),
    ],
)
def test_code_review_at_scientific_checkpoint_reuses_unchanged_scope(case, field, changed):
    runtime, ctx, submitted = case
    choices = {
        "estimand": "Compare language-level risk differences within families.",
        "sample_selection": "Include only records with X at least 2.",
        "weighting": "Give languages equal weight in the sample.",
        "method": "Estimate uncertainty by resampling languages.",
        "rationale": "A private rationale to read after independent assessment.",
    }

    def save_run(run_id, script, declared, status="succeeded"):
        with runtime.store.database.session() as session:
            session.add(
                CodeRunRow(
                    id=run_id,
                    research_id=ctx.research_id,
                    operation_id=run_id,
                    payload={
                        "status": status,
                        "inputs": {"values": [1, 2, 3]},
                        "code": script,
                        "science_choices": declared,
                        "created_at": run_id,
                    },
                )
            )
            session.commit()

    save_run("00-failed", "estimate()", {**choices, "estimand": "Unfinished."}, status="failed")
    save_run("01-original", "estimate()", choices)
    assert reviewers.refresh(runtime, ctx) == []
    assert not submitted
    record(runtime, ctx)
    child = reviewers.refresh(runtime, ctx)[0]
    original = runtime.store.get(ctx.owner, ctx.research_id, child["id"])["worker"]["review"]
    (key,) = (key for key in original["nodes"] if key.startswith("scope:code:"))
    fact = original["facts"]["nodes"][key]
    assert fact["science_choices_declared"] is True
    assert fact["science_choices"][field] == choices[field]
    assert "rationale" not in fact["science_choices"]
    author = reviewers.author_context(runtime, ctx, original)
    assert author["reasoning"][key] == {"rationale": choices["rationale"]}
    finish(runtime, child)

    save_run("02-replot", "plot(estimate())", {**choices, "rationale": "Different wording."})
    reviewers.refresh(runtime, ctx)
    assert len(submitted) == 1
    assert reviewers.snapshot(runtime, ctx)["facts"]["nodes"][key]["run_id"] == fact["run_id"]

    save_run("03-new-method", "updated_estimate()", {**choices, field: changed})
    reviewers.refresh(runtime, ctx)
    assert len(submitted) == 1
    record(runtime, ctx, "revised-method", revision=2)
    original_child_id = child["id"]
    child = next(
        item for item in reviewers.refresh(runtime, ctx) if item["id"] != original_child_id
    )
    assert len(submitted) == 2
    updated = runtime.store.get(ctx.owner, ctx.research_id, child["id"])["worker"]["review"]
    (updated_key,) = (key for key in updated["nodes"] if key.startswith("scope:code:"))
    assert updated_key != key
    assert updated["facts"]["nodes"][updated_key]["science_choices"][field] == changed


def test_same_node_guidance_change_requires_new_review(case, monkeypatch):
    runtime, ctx, submitted = case
    record(runtime, ctx)
    child = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, child)
    original = runtime.store.service.get
    monkeypatch.setattr(
        runtime.store.service,
        "get",
        lambda *a, **kw: {
            **original(*a, **kw),
            "requirements": [
                {
                    "id": "expert",
                    "version": 1,
                    "status": "active",
                    "text": "Keep norms distinct from behavior.",
                }
            ],
        },
    )
    reviewers.refresh(runtime, ctx)
    assert len(submitted) == 2
    reviewers.refresh(runtime, ctx)
    assert len(submitted) == 2


def test_explicit_consultation_and_failure_are_not_retried_silently(case):
    runtime, ctx, submitted = case
    request = ReviewRequest(
        operation_id=uuid4().hex,
        question="Is this proposed reading biased?",
        rationale="I think evidence from one subgroup is sufficient.",
    )
    child = reviewers.refresh(runtime, ctx, request=request)[0]
    runtime.store.write(
        child["id"],
        child["generation"],
        "error",
        {"message": "Provider unavailable"},
        status="failed",
    )
    result = reviewers.refresh(runtime, ctx, request=request)
    assert len(submitted) == 1
    assert result[0]["status"] == "failed"
    assert result[0]["error"]
    with pytest.raises(ToolFailure) as error:
        reviewers.require_handled(runtime, ctx)
    assert error.value.code == "review_pending"


def test_saved_disposition_keeps_objection_and_accepts_reasoned_disagreement(case):
    runtime, ctx, _ = case
    record(runtime, ctx)
    child = reviewers.refresh(runtime, ctx)[0]
    finish(
        runtime,
        child,
        concerns=[
            dict(
                question="Does this measure norms?",
                basis="Definition",
                possible_answer_change="Limits behavioral interpretation",
                minimal_remedy="Read definition",
            )
        ],
    )
    with pytest.raises(ToolFailure) as error:
        reviewers.require_handled(runtime, ctx)
    assert error.value.code == "review_pending"
    command = dict(
        operation_id=uuid4().hex,
        worker_id=child["id"],
        summary="Scope clarified.",
        responses=[
            ReviewResponse(
                concern_index=0,
                disposition="disagreed",
                reason="The claim is explicitly about norms.",
            )
        ],
    )
    with pytest.raises(ConflictError, match="shared record"):
        reviewers.resolve(runtime, ctx, ReviewResolve(**command))
    record(
        runtime,
        ctx,
        "response",
        2,
        concern=ScientificConcern(
            question="Does this measure norms?",
            why_it_matters="Meaning of the claim",
            status="addressed",
            conclusion_impact="Claim restricted to norms",
            next_step_or_reason="Original definition confirms this interpretation",
        ),
    )
    result = reviewers.resolve(runtime, ctx, ReviewResolve(**command, record_ids=["response"]))
    assert result["resolution"]["responses"][0]["disposition"] == "disagreed"
    saved = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    assert saved["result"]["worker_output"]["review_concerns"][0]["question"]
    assert saved["review_resolution"]["record_ids"] == ["response"]


@pytest.mark.parametrize("assigned_fit", [False, True])
def test_two_native_readings_are_fresh_and_initial_opinions_saved(case, assigned_fit):
    from grammosaic.assistant.tasks.store import TaskResult

    runtime, ctx, submitted = case
    evidence_refs = []
    result_ref = "result:reviewed-fit"
    if assigned_fit:
        with runtime.store.database.session() as session:
            session.add(ArtifactRow(
                task_id=ctx.task_id,
                ref=result_ref,
                payload={
                    "tool": "analysis.result",
                    "status": "ok",
                    "result_ref": result_ref,
                    "input": {"result_id": "published-fit"},
                    "data": {"value": {"result_id": "fit-content"}},
                },
            ))
            session.commit()
        evidence_refs.append(result_ref)
    record(runtime, ctx, evidence_refs=evidence_refs)
    child = reviewers.refresh(runtime, ctx)[0]
    row = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    worker = Invocation(
        ctx.owner,
        ctx.research_id,
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
        worker_scope=row["worker"],
    )

    def emit(kind, data):
        return runtime.store.write(row["id"], row["generation"], kind, data)

    tools = DurableTools(runtime, row, row["generation"], emit)

    class Client:
        calls = 0

        async def respond(self, **kwargs):
            self.calls += 1
            frame = current_frame(kwargs["input"])
            native_tools = {item["name"] for item in kwargs["tools"]}
            assert not {"code__read", "data__wide_page"} & native_tools
            if assigned_fit:
                assert {"analysis__result", "evidence__result"} <= native_tools
                (fit_source,) = frame["evidence_directory"]
                assert fit_source["read"] == {
                    "tool": "evidence.result", "arguments": {"result_ref": result_ref},
                }
                assert fit_source["current_read"] == {
                    "tool": "analysis.result", "arguments": {"result_id": "published-fit"},
                }
            else:
                assert not {"analysis__result", "evidence__result"} & native_tools
            check_worker_call(worker, tools.tools, "evidence.result", {})
            if self.calls == 1:
                assert frame["review_stage"] == "independent"
                assert "coordinator_reasoning" not in frame
                assert "A provisional association." not in str(frame)
                with pytest.raises(ToolFailure):
                    check_worker_call(
                        worker, tools.tools, "research.record.read", {"record_id": "finding"}
                    )
            else:
                assert self.calls == 2
                assert frame["review_stage"] == "informed"
                assert "A provisional association." in str(frame["coordinator_reasoning"])
                assert frame["initial_observations"]["summary"] == "Check the definition."
                assert not any(i.get("type") == "function_call_output" for i in kwargs["input"])
                check_worker_call(
                    worker, tools.tools, "research.record.read", {"record_id": "finding"}
                )
                saved = runtime.store.get(ctx.owner, ctx.research_id, row["id"])
                assert saved["reviewer_initial"]["summary"] == "Check the definition."
            output = dict(
                summary="Check the definition." if self.calls == 1 else "Already addressed.",
                actual_read_scope=["Available evidence"],
                findings=[],
                contrary_evidence=[],
                limitations=["No new computation"],
                evidence_refs=[],
                requests=[],
                review_concerns=[],
            )
            return {
                "output": [
                    {
                        "type": "function_call",
                        "name": "finish",
                        "call_id": str(self.calls),
                        "arguments": json.dumps(
                            {
                                "disposition": "answer",
                                "report": {
                                    "worker_output": output,
                                    "proposals": ["Check whether the measure concerns norms."],
                                },
                            }
                        ),
                    }
                ]
            }, {}

    result = asyncio.run(runtime._assist_worker(tools, worker, row, emit, Client()))
    assert TaskResult.model_validate(result).proposals == []
    assert result["worker_output"]["summary"] == "Already addressed."
    assert result["worker_output"]["review_concerns"] == []
    assert "code.execute" not in row["worker"]["allowed_tools"]
    tools.close()


def test_current_author_context_excludes_unrelated_already_covered_judgments(case):
    runtime, ctx, _ = case
    record(runtime, ctx, "unrelated-finding", text="A separate completed analysis")
    first = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, first)
    record(runtime, ctx, "current-finding", 2, text="Current question only")
    child = next(item for item in reviewers.refresh(runtime, ctx) if item["id"] != first["id"])
    row = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    assert "finding:unrelated-finding" in row["worker"]["review"]["reasoning"]
    current = reviewers.author_context(runtime, ctx, row["worker"]["review"])
    assert set(current["reasoning"]) == {"finding:current-finding"}
    assert "A separate completed analysis" not in str(current)


def test_current_author_context_includes_expert_correction_of_original_result(case):
    from copy import deepcopy

    runtime, ctx, _ = case
    target = {"kind": "result", "id": "original-result"}
    record(runtime, ctx, targets=[target])
    child = reviewers.refresh(runtime, ctx)[0]
    row = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    original_review = deepcopy(row["worker"]["review"])
    record(
        runtime,
        ctx,
        "expert-correction",
        2,
        targets=[target],
        content="Retain the overall association; within-family association is unestablished.",
        concern=ScientificConcern(
            question="Does the overall contrast identify the within-family association?",
            why_it_matters="These are different estimands.",
            status="unavailable",
            conclusion_impact="The overall result remains; within-family direction is unresolved.",
            next_step_or_reason="Existing saved fit does not decompose these contributions.",
        ),
    )
    record(
        runtime,
        ctx,
        "other-result-finding",
        3,
        targets=[{"kind": "result", "id": "other-result"}],
        content="Unrelated result",
    )

    current = reviewers.author_context(runtime, ctx, original_review)
    related = {item["id"]: item for item in current["related_records"]}
    assert related["expert-correction"]["concern"]["status"] == "unavailable"
    assert "within-family" in related["expert-correction"]["content"]
    assert "other-result-finding" not in related
    assert set(current["reviewed_nodes"]) == {"finding:finding"}
    assert original_review == row["worker"]["review"]
    assert (
        original_review
        == runtime.store.get(ctx.owner, ctx.research_id, child["id"])["worker"]["review"]
    )


def test_informed_native_reading_uses_current_related_records_without_extending_coverage(case):
    from copy import deepcopy

    from grammosaic.research.memory_contracts import ClosureReview

    runtime, ctx, _ = case
    concern = ScientificConcern(
        question="Does this measure norms?",
        why_it_matters="Interpretation of the answer",
        status="open",
        conclusion_impact="Behavioral interpretation is uncertain",
        next_step_or_reason="Read the definition",
    )
    record(runtime, ctx, "support", record_type="reason", text="Original supporting reason")
    record(runtime, ctx, revision=2, concern=concern, related_record_ids=["support"])
    record(runtime, ctx, "unchanged", 3)
    record(runtime, ctx, "replaced", 4)
    record(runtime, ctx, "gone", 5)
    record(
        runtime,
        ctx,
        "closure",
        6,
        closure_review=ClosureReview(
            outcome="incomplete",
            answer="Provisional answer",
            stop_reason="Definition unchecked",
        ),
    )
    child = reviewers.refresh(runtime, ctx)[0]
    row = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    original_review = deepcopy(row["worker"]["review"])
    worker = Invocation(
        ctx.owner,
        ctx.research_id,
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
        worker_scope=row["worker"],
    )

    def emit(kind, data):
        return runtime.store.write(row["id"], row["generation"], kind, data)

    tools = DurableTools(runtime, row, row["generation"], emit)

    class Client:
        calls = 0

        async def respond(self, **kwargs):
            self.calls += 1
            frame = current_frame(kwargs["input"])
            if self.calls == 1:
                assert frame["review_stage"] == "independent"
                # Author work can finish while the independent reading is running.
                with runtime.store.database.session() as session:
                    finding = session.get(MemoryRow, "finding")
                    finding.payload = {
                        **finding.payload,
                        "content": "The claim now concerns norms only.",
                        "concern": {
                            **concern.model_dump(mode="json"),
                            "status": "addressed",
                            "next_step_or_reason": "Original definition checked",
                        },
                    }
                    support = session.get(MemoryRow, "support")
                    support.payload = {**support.payload, "text": "Current supporting reason"}
                    closure = session.get(MemoryRow, "closure")
                    closure.payload = {
                        **closure.payload,
                        "closure_review": {
                            "outcome": "evidence_limited",
                            "answer": "Norms only",
                            "stop_reason": "No observed behavior source",
                            "remaining_uncertainties": [],
                        },
                    }
                    session.delete(session.get(MemoryRow, "gone"))
                    session.commit()
                record(
                    runtime,
                    ctx,
                    "replacement",
                    7,
                    action="correct",
                    supersedes="replaced",
                    content="Corrected measurement scope",
                )
                record(
                    runtime,
                    ctx,
                    "new-reason",
                    8,
                    record_type="reason",
                    related_record_ids=["finding"],
                    text="Definition was checked and handled",
                )
                record(
                    runtime,
                    ctx,
                    "unrelated",
                    9,
                    record_type="reason",
                    text="UNRELATED STUDY MUST NOT ENTER",
                )
            else:
                assert self.calls == 2
                assert frame["review_stage"] == "informed"
                current = frame["coordinator_reasoning"]
                assert current["finding:finding"]["concern"]["status"] == "addressed"
                assert current["finding:finding"]["content"] == "The claim now concerns norms only."
                assert current["closure:closure"]["closure_review"]["answer"] == "Norms only"
                basis = frame["current_author_basis"]
                states = basis["reviewed_nodes"]
                assert states["finding:finding"]["status"] == "changed"
                assert states["closure:closure"]["status"] == "changed"
                assert states["finding:unchanged"]["status"] == "unchanged"
                assert states["finding:replaced"]["status"] == "replaced"
                assert states["finding:replaced"]["replacement_record_id"] == "replacement"
                assert states["finding:gone"]["status"] == "removed"
                related = {item["id"]: item for item in basis["related_records"]}
                assert related["replacement"]["content"] == "Corrected measurement scope"
                assert related["support"]["text"] == "Current supporting reason"
                assert related["new-reason"]["text"] == "Definition was checked and handled"
                assert "UNRELATED STUDY MUST NOT ENTER" not in str(frame)
                expected_facts = reviewers.guidance_reference(
                    original_review["facts"], frame["expert_guidance"]
                )
                expected_facts["nodes"] = {
                    key: {field: value for field, value in node.items() if field != "evidence"}
                    for key, node in original_review["facts"]["nodes"].items()
                }
                assert frame["scientific_facts"] == expected_facts
                assert "expert_guidance" not in basis
                assert "expert_guidance_from" in basis
                assert frame["initial_observations"]["summary"] == "Check measurement scope."
                assert "replacement" not in original_review["nodes"]
                assert "unchanged" in basis["coverage_note"]
                assert not any(i.get("type") == "function_call_output" for i in kwargs["input"])
            output = dict(
                summary="Check measurement scope." if self.calls == 1 else "Concern handled.",
                actual_read_scope=["Saved evidence"],
                findings=[],
                contrary_evidence=[],
                limitations=[],
                evidence_refs=[],
                requests=[],
                review_concerns=[],
            )
            return {
                "output": [
                    {
                        "type": "function_call",
                        "name": "finish",
                        "call_id": str(self.calls),
                        "arguments": json.dumps(
                            {"disposition": "answer", "report": {"worker_output": output}}
                        ),
                    }
                ]
            }, {}

    result = asyncio.run(runtime._assist_worker(tools, worker, row, emit, Client()))
    assert result["worker_output"]["summary"] == "Concern handled."
    saved = runtime.store.get(ctx.owner, ctx.research_id, row["id"])
    assert saved["worker"]["review"] == original_review
    assert saved["reviewer_initial"]["summary"] == "Check measurement scope."
    tools.close()


def test_stopped_review_cannot_resolve_or_publish_late_output(case):
    runtime, ctx, _ = case
    record(runtime, ctx)
    child = reviewers.refresh(runtime, ctx)[0]
    with runtime.store.database.session() as session:
        parent = session.get(TaskRow, ctx.task_id)
        parent.status = "stopped"
        parent.generation += 1
        reviewer = session.get(TaskRow, child["id"])
        reviewer.status = "stopped"
        reviewer.generation += 1
        session.commit()
    assert not runtime.store.write(child["id"], 1, "reviewer_initial", {"summary": "Late opinion"})
    with pytest.raises(ConflictError, match="no longer live"):
        reviewers.resolve(
            runtime,
            ctx,
            ReviewResolve(operation_id=uuid4().hex, worker_id=child["id"], summary="Stopped."),
        )


def test_main_loop_reads_existing_review_and_resumes_original_request(case):
    from grammosaic.assistant.tasks.worker_continuation import after_turn
    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements

    runtime, ctx, submitted = case
    record(runtime, ctx)
    row = runtime.store.get(ctx.owner, ctx.research_id, ctx.task_id)

    def emit(kind, data):
        return runtime.store.write(ctx.task_id, ctx.task_generation, kind, data)

    tools = DurableTools(runtime, row, row["generation"], emit)
    agent = ResearchAgent(
        tools,
        ctx,
        TaskRequirements(
            background_delivery=True,
            allowed_tools=[],
            discoverable_tools=["research.worker.read"],
        ),
    )
    runtime.store.write(ctx.task_id, ctx.task_generation, "progress", {}, status="running")
    reviewers.refresh(runtime, ctx)

    class Client:
        async def respond(self, **kwargs):
            frame = current_frame(kwargs["input"])
            assert len(frame["independent_reviews"]) == 1
            review = frame["independent_reviews"][0]
            assert review["status"] == "queued"
            assert "question" not in review
            assert "research__worker__read" in {tool["name"] for tool in kwargs["tools"]}
            feedback = [
                item for item in kwargs["input"] if item.get("type") == "function_call_output"
            ]
            if not feedback:
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "name": "research__worker__read",
                            "call_id": "read-review",
                            "arguments": json.dumps(review["read"]["arguments"]),
                        }
                    ]
                }, {}
            assert json.loads(feedback[-1]["output"])["status"] == "ok"
            return {
                "output": [
                    {
                        "type": "function_call",
                        "name": "finish",
                        "call_id": "wait",
                        "arguments": json.dumps(
                            {
                                "disposition": "wait_background",
                                "report": {"text": "Existing findings are under review."},
                            }
                        ),
                    }
                ]
            }, {}

    result = asyncio.run(agent.run(Client(), {}))
    assert result["disposition"] == "wait_background"
    runtime.store.write(ctx.task_id, ctx.task_generation, "result", result, status="succeeded")
    child = submitted[0][2]
    finish(runtime, child)
    after_turn(runtime, ctx.owner, ctx.research_id, child["id"], child["generation"])
    assert len(submitted) == 2
    continuation = submitted[-1][2]
    assert continuation["parent_id"] == ctx.task_id
    assert not continuation.get("worker")
    after_turn(runtime, ctx.owner, ctx.research_id, child["id"], child["generation"])
    assert len(submitted) == 2
    tools.close()


def test_main_loop_coalesces_scientific_changes_at_stage_delivery(case):
    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
    from tests.fixtures.assistant.native import response

    runtime, ctx, submitted = case
    runtime.store.write(ctx.task_id, ctx.task_generation, "progress", {}, status="running")
    row = runtime.store.get(ctx.owner, ctx.research_id, ctx.task_id)
    tools = DurableTools(runtime, row, row["generation"], lambda *_: True)
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=[]))

    class Client:
        calls = 0

        async def respond(self, **kwargs):
            assert current_frame(kwargs["input"])["independent_reviews"] == []
            assert not submitted
            self.calls += 1
            record(runtime, ctx, f"finding-{self.calls}", revision=self.calls)
            if self.calls < 3:
                return response({"step": {"kind": "skill", "name": "research"}}), {}
            return response({"step": {"kind": "answer", "text": "Stage results."}}), {}

    result = asyncio.run(agent.run(Client(), {}))
    assert result["disposition"] == "answer"
    assert len(submitted) == 1
    review = submitted[0][2]["worker"]["review"]
    assert set(review["nodes"]) == {"finding:finding-1", "finding:finding-2", "finding:finding-3"}
    tools.close()


def test_explicit_retry_replaces_failure_without_automatic_retry(case):
    runtime, ctx, submitted = case
    record(runtime, ctx)
    first = reviewers.refresh(runtime, ctx)[0]
    runtime.store.write(
        first["id"], first["generation"], "error", {"message": "Network failed"}, status="failed"
    )
    request = ReviewRequest(
        operation_id=uuid4().hex,
        question="Review this same evidence.",
        rationale="Retry a failed request.",
        retry_worker_id=first["id"],
    )
    result = reviewers.refresh(runtime, ctx, request=request)
    assert len(submitted) == 2
    assert {r.get("id") for r in result} == {submitted[-1][2]["id"]}
    reviewers.refresh(runtime, ctx, request=request)
    assert len(submitted) == 2


@pytest.fixture
def saved_method(case, monkeypatch):
    from copy import deepcopy

    runtime, _, _ = case
    original = runtime.store.service.get
    plan = {
        "id": "scope",
        "preparation_job_id": None,
        "analysis_plan_id": None,
        "definition": {"response": {"id": "y"}, "terms": []},
        "scope": {"family_roots": ["family-a"]},
        "variables": [
            {
                "id": "y",
                "measurement": {"id": "grambank:y", "sha256": "source"},
                "scope": {"kind": "language"},
            }
        ],
    }
    monkeypatch.setattr(
        runtime.store.service,
        "get",
        lambda *a, **kw: {
            **original(*a, **kw),
            "plans": [deepcopy(plan)],
        },
    )
    return plan


def adopt_method(runtime, ctx, plan, identity="compiled-method"):
    from copy import deepcopy

    plan.update(preparation_job_id="prepared-materials", analysis_plan_id=identity)
    with runtime.store.database.session() as session:
        session.add(
            RelationshipPlanRow(
                id=identity,
                research_id=ctx.research_id,
                revision=1,
                payload={
                    "workspace_plan": deepcopy(plan),
                    "specification": {"scope": deepcopy(plan["scope"])},
                    "preparation": {
                        "preparation_job_id": plan["preparation_job_id"],
                        "preparation_id": "prepared-content",
                        "source_preparation_id": "prepared-content",
                        "catalog_context_id": "original-catalog",
                    },
                },
            )
        )
        session.commit()


def test_method_draft_can_be_consulted_without_automatic_review(case, saved_method):
    runtime, ctx, submitted = case
    assert reviewers.refresh(runtime, ctx) == []
    research_delegation(runtime, ctx)
    saved_method["preparation_job_id"] = "prepared-materials"
    saved_method["scope"]["family_roots"] = ["family-b"]
    assert reviewers.refresh(runtime, ctx) == []
    assert submitted == []
    request = ReviewRequest(
        operation_id=uuid4().hex,
        question="Is the draft scope a reasonable choice?",
        rationale="Consult before adopting the proposed method.",
    )
    child = reviewers.refresh(runtime, ctx, request=request)[0]
    assert len(submitted) == 1
    assert len(child["review"]) == 1
    assert next(iter(child["review"])).startswith("consult:")
    saved = runtime.store.get(ctx.owner, ctx.research_id, child["id"])["worker"]["review"]
    fact = saved["facts"]["nodes"]["scope:plan:scope"]
    assert fact["scope"]["family_roots"] == ["family-b"]
    assert "execution" not in fact
    author = reviewers.author_context(runtime, ctx, saved)
    assert author["reviewed_nodes"]["scope:plan:scope"]["status"] == "context_only"


def test_adopted_scope_changes_but_draft_edits_and_display_changes_do_not_retrigger(
    case, saved_method
):
    runtime, ctx, submitted = case
    plan = saved_method
    adopt_method(runtime, ctx, plan)
    first = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, first)
    plan["title"] = "New label"
    plan["choice_reasons"] = ["Rephrased explanation"]
    reviewers.refresh(runtime, ctx)
    assert len(submitted) == 1
    original_review = runtime.store.get(ctx.owner, ctx.research_id, first["id"])["worker"]["review"]
    current = reviewers.author_context(runtime, ctx, original_review)
    assert current["reasoning"]["scope:plan:scope"]["choices"] == ["Rephrased explanation"]
    assert current["reviewed_nodes"]["scope:plan:scope"]["status"] == "unchanged"
    plan["scope"]["family_roots"] = ["family-b"]
    # The old frozen method is still stored and readable under its original handle.
    assert reviewers.refresh(runtime, ctx) == []
    current = reviewers.author_context(runtime, ctx, original_review)
    assert current["reviewed_nodes"]["scope:plan:scope"]["status"] == "changed"
    assert current["reviewed_nodes"]["scope:plan:scope"]["current_stamp"] is None
    adopt_method(runtime, ctx, plan, "updated-compiled-method")
    second = reviewers.refresh(runtime, ctx)
    assert len(submitted) == 2
    assert any(r["status"] == "queued" for r in second)


def test_current_frozen_input_and_published_result_trigger_scope_review(case, saved_method):
    runtime, ctx, submitted = case
    adopt_method(runtime, ctx, saved_method)
    first = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, first)

    def job(identity, kind, status, **payload):
        return RelationshipJobRow(
            id=identity,
            research_id=ctx.research_id,
            plan_id=saved_method["analysis_plan_id"],
            kind=kind,
            status=status,
            generation=1,
            payload={"revision": 1, **payload},
            binding={},
        )

    with runtime.store.database.session() as session:
        session.add_all(
            [
                job("ready-input", "input", "ready", input_id="sample-content"),
                job("old-input", "input", "ready", revision=2, input_id="different-sample"),
                job("queued-input", "input", "queued", input_id="unfinished-sample"),
            ]
        )
        session.commit()
    second = next(item for item in reviewers.refresh(runtime, ctx) if item["id"] != first["id"])
    saved = runtime.store.get(ctx.owner, ctx.research_id, second["id"])["worker"]["review"]
    execution = saved["facts"]["nodes"]["scope:plan:scope"]["execution"]
    assert execution["inputs"] == [
        {
            "input_id": "sample-content",
            "read": {"tool": "analysis.input", "arguments": {"input_job_id": "ready-input"}},
        }
    ]
    assert execution["results"] == []
    finish(runtime, second)

    binding = {
        "input_job_id": "ready-input",
        "input_id": "sample-content",
        "content_result_id": "fit-content",
    }
    with runtime.store.database.session() as session:
        session.add(job("run", "run", "running", **binding, result_handle="published-fit"))
        session.flush()
        session.add(
            RelationshipResultRow(
                id="published-fit", run_id="run", payload={**binding, "generation": 1}
            )
        )
        session.commit()
    third = next(
        item
        for item in reviewers.refresh(runtime, ctx)
        if item["id"] not in {first["id"], second["id"]}
    )
    saved = runtime.store.get(ctx.owner, ctx.research_id, third["id"])["worker"]["review"]
    execution = saved["facts"]["nodes"]["scope:plan:scope"]["execution"]
    assert execution["results"] == [
        {
            "input_id": "sample-content",
            "content_result_id": "fit-content",
            "read": {"tool": "analysis.result", "arguments": {"result_id": "published-fit"}},
        }
    ]
    finish(runtime, third)
    with runtime.store.database.session() as session:
        session.get(RelationshipJobRow, "run").status = "succeeded"
        session.add(job("recreated-input", "input", "ready", input_id="sample-content"))
        session.commit()
    reviewers.refresh(runtime, ctx)
    assert len(submitted) == 3


@pytest.mark.parametrize("saved_output", ["empty", "initial", "partial", "final"])
def test_obsolete_ended_review_blocks_only_with_saved_scientific_output(
    case, saved_method, saved_output
):
    from grammosaic.assistant.tasks.workers import stop
    from grammosaic.assistant.tools.handlers.workers import WorkerStop

    runtime, ctx, submitted = case
    adopt_method(runtime, ctx, saved_method)
    previous = reviewers.refresh(runtime, ctx)[0]
    concern = {
        "question": "Does the measure support a behavioral interpretation?",
        "basis": "The original definition describes norms.",
        "possible_answer_change": "Limit the interpretation to norms.",
        "minimal_remedy": "Verify the source definition.",
    }
    if saved_output == "initial":
        assert runtime.store.write(
            previous["id"],
            previous["generation"],
            "reviewer_initial",
            {"review_concerns": [concern]},
        )
    elif saved_output == "partial":
        with runtime.store.database.session() as session:
            row = session.get(TaskRow, previous["id"])
            row.payload = {
                **row.payload,
                "partial_delivery": {
                    "status": "partial",
                    "items": [
                        {
                            "id": "source",
                            "description": "Read the original measurement definition.",
                            "state": "fulfilled",
                            "evidence_refs": ["result:original-definition"],
                        }
                    ],
                },
            }
            session.commit()
    if saved_output == "final":
        finish(runtime, previous, concerns=[concern])
    else:
        stop(
            runtime,
            ctx,
            WorkerStop(operation_id=uuid4().hex, worker_id=previous["id"]),
        )
    with pytest.raises(ToolFailure) as error:
        reviewers.require_handled(runtime, ctx)
    assert error.value.code == "review_pending"
    assert len(submitted) == 1

    saved_method["scope"]["family_roots"] = ["family-b"]
    adopt_method(runtime, ctx, saved_method, "updated-compiled-method")
    with pytest.raises(ToolFailure) as error:
        reviewers.require_handled(runtime, ctx)
    assert error.value.code == "review_pending"
    assert len(submitted) == 2
    updated = submitted[-1][2]
    assert updated["worker"]["review"]["nodes"].keys() == previous["review"].keys()
    assert updated["worker"]["review"]["nodes"] != previous["review"]
    finish(runtime, updated)

    if saved_output == "empty":
        reviewers.require_handled(runtime, ctx)
        stored = runtime.store.get(ctx.owner, ctx.research_id, previous["id"])
        assert stored["status"] == "stopped" and not stored.get("review_resolution")
        assert previous["id"] in {
            item["id"] for item in reviewers.status(reviewers.reviews(runtime, ctx))
        }
    else:
        pending = reviewers.refresh(runtime, ctx)
        old = next(item for item in pending if item["id"] == previous["id"])
        assert old["current_basis"] is False
        with pytest.raises(ToolFailure) as error:
            reviewers.require_handled(runtime, ctx)
        assert error.value.code == "review_pending"


def test_changed_closure_and_finding_coalesce_before_final_delivery(case, saved_method):
    from grammosaic.research.memory_contracts import ClosureReview

    runtime, ctx, submitted = case
    record(runtime, ctx)
    record(
        runtime,
        ctx,
        "closure",
        2,
        closure_review=ClosureReview(
            outcome="evidence_limited",
            answer="Limited association.",
            stop_reason="No further available source.",
            remaining_uncertainties=["Measurement fit"],
        ),
    )
    with pytest.raises(ToolFailure) as error:
        reviewers.require_handled(runtime, ctx)
    assert error.value.code == "review_pending"
    assert len(submitted) == 1
    child = submitted[0][2]
    assert set(child["worker"]["review"]["nodes"]) == {"finding:finding", "closure:closure"}
    assert "scope:plan:" + saved_method["id"] not in child["worker"]["review"]["facts"]["nodes"]
    finish(runtime, child)
    reviewers.require_handled(runtime, ctx)


def test_first_reading_cannot_recover_author_prose_through_evidence_wrappers(case):
    from types import SimpleNamespace

    runtime, ctx, _ = case
    record(runtime, ctx)
    child = reviewers.refresh(runtime, ctx)[0]
    row = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    worker = Invocation(
        ctx.owner,
        ctx.research_id,
        row["input"],
        task_id=row["id"],
        task_generation=1,
        worker_scope=row["worker"],
    )
    tools = DurableTools(runtime, row, 1, lambda *a: True)
    worker.results = {
        "result:author": {
            "tool": "research.record.save",
            "status": "ok",
            "data": {"value": {"interpretation": "Author conclusion"}},
        },
        "result:wrapper": {
            "tool": "evidence.result",
            "status": "ok",
            "input": {"result_ref": "result:author"},
            "data": {"value": {"interpretation": "Author conclusion"}},
        },
    }
    for ref in worker.results:
        with pytest.raises(ToolFailure) as error:
            tools.result(worker, SimpleNamespace(result_ref=ref))
        assert error.value.code == "invalid_authorization"
    worker.worker_scope = {**row["worker"], "review_stage": "informed"}
    assert tools.result(worker, SimpleNamespace(result_ref="result:wrapper"))["value"]
    tools.close()


@pytest.mark.parametrize("change", ["support", "support_text", "objection", "proposed_follow_up"])
def test_related_support_and_objection_changes_require_current_node_review(case, change):
    runtime, ctx, submitted = case
    record(runtime, ctx, "support", 1)
    record(runtime, ctx, "answer", 2, related_record_ids=["support"])
    child = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, child)
    initial = reviewers.snapshot(runtime, ctx)["nodes"]["finding:answer"]
    if change in {"support", "support_text"}:
        with runtime.store.database.session() as session:
            support = session.get(MemoryRow, "support")
            field = "text" if change == "support_text" else "content"
            before = dict(support.payload)
            support.payload = {**support.payload, field: "New actual limitation"}
            assert {key: value for key, value in support.payload.items() if key != field} == {
                key: value for key, value in before.items() if key != field
            }
            session.commit()
    else:
        links = (
            {"record_type": "reason", "judgment_kind": None, "related_record_ids": ["answer"]}
            if change == "proposed_follow_up"
            else {"challenges_record_ids": ["answer"]}
        )
        record(
            runtime,
            ctx,
            "objection",
            3,
            **links,
            concern=ScientificConcern(
                question="Is this definition comparable?",
                why_it_matters="The contrast assumes common measurement.",
                status="open",
                conclusion_impact="The contrast may be limited.",
                next_step_or_reason="Check original definitions.",
            ),
        )
    if change == "proposed_follow_up":
        assert reviewers.snapshot(runtime, ctx)["nodes"]["finding:answer"] == initial
        reviewers.refresh(runtime, ctx)
        assert len(submitted) == 1
        return
    assert reviewers.snapshot(runtime, ctx)["nodes"]["finding:answer"] != initial
    reviewers.refresh(runtime, ctx)
    assert len(submitted) == 2


def test_failure_treatment_retains_failure_but_can_cover_current_closure(case):
    from grammosaic.research.memory_contracts import ClosureReview
    from grammosaic.research.records import read_records

    runtime, ctx, _ = case
    record(
        runtime,
        ctx,
        "closure",
        closure_review=ClosureReview(
            outcome="supported",
            answer="The available evidence answers the question.",
            stop_reason="No remaining consequential available work.",
            remaining_uncertainties=[],
        ),
    )
    child = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, child, status="failed")

    def coverage():
        with runtime.store.database.session() as session:
            research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
            records = read_records(session, research)
            closure = next(item for item in records if item.id == "closure")
            return reviewers.require_closure_covered(session, research, closure, records)

    with pytest.raises(ToolFailure, match="recorded treatment"):
        coverage()
    record(runtime, ctx, "failure-treatment", 2)
    reviewers.resolve(
        runtime,
        ctx,
        ReviewResolve(
            operation_id=uuid4().hex,
            worker_id=child["id"],
            summary="The review failed; original source checking remains the basis of this answer.",
            record_ids=["failure-treatment"],
            responses=[],
        ),
    )
    assert "独立审阅未完成" in coverage()[0]
    assert runtime.store.get(ctx.owner, ctx.research_id, child["id"])["status"] == "failed"


@pytest.mark.parametrize(
    "replacement_review", ["unlinked", "none", "active", "concern", "new_mandate"]
)
def test_explicit_review_treatment_applies_to_current_replacement(case, replacement_review):
    from grammosaic.assistant.tasks.workers import stop
    from grammosaic.assistant.tools.handlers.workers import WorkerStop
    from grammosaic.research.memory_contracts import ClosureReview
    from grammosaic.research.records import read_records

    runtime, ctx, submitted = case
    assessment = ClosureReview(
        outcome="evidence_limited",
        answer="Only the original source definition is known.",
        stop_reason="No evidence on use was available.",
    )
    if replacement_review in {"none", "new_mandate"}:
        research_delegation(runtime, ctx)
    record(runtime, ctx, "original-closure", closure_review=assessment, source_task=ctx.task_id)
    original = reviewers.refresh(runtime, ctx)[0]
    stop(runtime, ctx, WorkerStop(operation_id=uuid4().hex, worker_id=original["id"]))
    if replacement_review == "new_mandate":
        research_delegation(runtime, ctx, status="completed")
        research = runtime.store.service.get(ctx.owner, ctx.research_id)
        task = runtime.store.command(
            ctx.owner,
            ctx.research_id,
            "start",
            StartTask(
                operation_id=uuid4().hex,
                expected_version=research["version"],
                question="Assess the actual use beyond the source definition.",
            ),
        )
        ctx = Invocation(
            ctx.owner,
            ctx.research_id,
            task["input"],
            task_id=task["id"],
            task_generation=task["generation"],
        )
        research_delegation(runtime, ctx, identity="new-mandate", request=task["question"])
    record(
        runtime,
        ctx,
        "replacement-closure",
        2,
        action="correct",
        supersedes="original-closure",
        content="The independent review stopped before producing an opinion.",
        closure_review=assessment,
        source_task=ctx.task_id,
    )
    if replacement_review in {"active", "concern"}:
        replacement = reviewers.refresh(runtime, ctx)[0]
        assert replacement["id"] != original["id"]
        assert set(replacement["review"]) == {"closure:replacement-closure"}
        if replacement_review == "concern":
            finish(runtime, replacement, concerns=[{"question": "Is the source incomplete?"}])
    if replacement_review == "unlinked":
        record(runtime, ctx, "unrelated-treatment", 3, record_type="reason", judgment_kind=None)
    reviewers.resolve(
        runtime,
        ctx,
        ReviewResolve(
            operation_id=uuid4().hex,
            worker_id=original["id"],
            summary="Review stopped; the source remains the basis of this limited answer.",
            record_ids=[
                "unrelated-treatment" if replacement_review == "unlinked" else "replacement-closure"
            ],
            responses=[],
        ),
    )

    def coverage():
        with runtime.store.database.session() as session:
            research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
            records = read_records(session, research)
            closure = next(item for item in records if item.id == "replacement-closure")
            return reviewers.require_closure_covered(session, research, closure, records)

    if replacement_review != "none":
        with pytest.raises(ToolFailure, match="recorded treatment"):
            coverage()
        with pytest.raises(ToolFailure, match="Independent review is pending"):
            reviewers.require_handled(runtime, ctx)
        assert len(submitted) == 2
        return
    assert "独立审阅未完成" in coverage()[0]
    reviewers.require_handled(runtime, ctx)
    assert len(submitted) == 1

    with runtime.store.database.session() as session:
        closure = session.get(MemoryRow, "replacement-closure")
        closure.payload = {**closure.payload, "evidence_refs": ["result:new-scientific-source"]}
        session.commit()
    with pytest.raises(ToolFailure, match="recorded treatment"):
        coverage()
    assert set(reviewers.refresh(runtime, ctx)[0]["review"]) == {"closure:replacement-closure"}
    assert len(submitted) == 2


@pytest.mark.parametrize("retry", [False, True])
def test_closure_coverage_keeps_late_concerns_and_supersedes_retried_failure(case, retry):
    from copy import deepcopy

    from grammosaic.research.memory_contracts import ClosureReview
    from grammosaic.research.records import read_records

    runtime, ctx, _ = case
    record(
        runtime,
        ctx,
        "closure",
        closure_review=ClosureReview(
            outcome="evidence_limited",
            answer="A source-based answer.",
            stop_reason="No further source.",
            remaining_uncertainties=["Limited generality"],
        ),
    )
    child = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, child, status="failed" if retry else "succeeded")
    original = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    scope = deepcopy(original["worker"])
    if retry:
        scope["review"]["retry_of"] = child["id"]
    result = deepcopy(original["result"])
    result["worker_output"]["review_concerns"] = [] if retry else [{"question": "Late concern"}]
    with runtime.store.database.session() as session:
        session.add(
            TaskRow(
                id="later-review",
                research_id=ctx.research_id,
                kind="assistant",
                status="succeeded",
                version=1,
                generation=1,
                payload={"worker": scope, "result": result},
            )
        )
        session.commit()
    with runtime.store.database.session() as session:
        research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
        records = read_records(session, research)
        closure = next(item for item in records if item.id == "closure")
        if retry:
            assert reviewers.require_closure_covered(session, research, closure, records) == []
        else:
            with pytest.raises(ToolFailure, match="recorded treatment"):
                reviewers.require_closure_covered(session, research, closure, records)


def test_review_names_saved_measurements_and_reads_only_supplied_source_locations(case):
    from types import SimpleNamespace

    from grammosaic.app.storage import ArtifactRow

    runtime, ctx, _ = case
    source = "result:source-search"
    chapter = source + "#/data/items/0/card/context/chapter_text"
    measurement = {
        "id": "wals:18A",
        "name": "Absence of Common Consonants",
        "definition": "Source definition",
        "object_kind": "language",
        "observation_unit": "original_language_record",
    }
    saved = {
        source: {
            "tool": "variables.keyword",
            "status": "ok",
            "result_ref": source,
            "input": {"query": "consonants"},
            "data": {
                "items": [
                    {
                        "card": {
                            "id": "wals:18A",
                            "context": {
                                "chapter_text": "Exact published source chapter",
                                "private_sibling": "Other text",
                            },
                        }
                    }
                ]
            },
        },
        "result:definition": {
            "tool": "variables.read",
            "status": "ok",
            "result_ref": "result:definition",
            "input": {"ids": ["wals:18A"]},
            "data": {
                "items": [
                    {
                        "measurement": {"id": "wals:18A", "sha256": "definition-content-hash"},
                        "definition": measurement,
                        "interpretations": [],
                        "interpretation_refs": [],
                    }
                ]
            },
        },
    }
    with runtime.store.database.session() as session:
        for ref, payload in saved.items():
            session.add(ArtifactRow(task_id=ctx.task_id, ref=ref, payload=payload))
        session.commit()
    record(runtime, ctx, evidence_refs=["result:definition", chapter])
    child = reviewers.refresh(runtime, ctx)[0]
    row = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    facts = row["worker"]["review"]["facts"]
    directory = facts["nodes"]["finding:finding"]["evidence"]
    assert directory[0]["measurements"] == [
        {key: measurement[key] for key in ("id", "name", "object_kind", "observation_unit")}
    ]
    assert "Source definition" not in str(facts)
    assert directory[1]["read"]["arguments"]["result_ref"] == chapter
    assert "Exact published source chapter" not in str(facts)
    assert "A provisional association." not in str(facts)
    worker = Invocation(
        ctx.owner,
        ctx.research_id,
        row["input"],
        task_id=row["id"],
        task_generation=1,
        worker_scope=row["worker"],
    )
    tools = DurableTools(runtime, row, 1, lambda *a: True)
    check_worker_call(worker, tools.tools, "evidence.result", {"result_ref": chapter})
    assert tools.result(worker, SimpleNamespace(result_ref=chapter))["value"] == (
        "Exact published source chapter"
    )
    # A loaded root does not turn a narrowly supplied chapter into general search access.
    for ref in (
        source,
        source + "#/data/items",
        chapter.rpartition("/")[0],
        source + "#/data/items/0/card/context/private_sibling",
    ):
        with pytest.raises(ToolFailure, match="supplied evidence"):
            tools.result(worker, SimpleNamespace(result_ref=ref))
    for name in (
        "variables.keyword",
        "variables.semantic",
        "code.execute",
        "data.wide_page",
        "research.history",
        "research.record.read",
    ):
        with pytest.raises(ToolFailure):
            check_worker_call(worker, tools.tools, name, {})
    tools.close()


def test_informed_review_reads_current_cited_receipt_without_changing_coverage(case):
    """A replacement citation can become readable without becoming reviewed coverage."""
    from copy import deepcopy

    from grammosaic.app.storage import ArtifactRow

    runtime, ctx, _ = case
    old, new = "result:initial-definition", "result:current-adoption"
    with runtime.store.database.session() as session:
        for ref, tool, value in [
            (old, "variables.read", {"definition": "Original definition"}),
            (new, "materials.categories", {"change": {"included_codes": ["a", "b"]}}),
        ]:
            session.add(
                ArtifactRow(
                    task_id=ctx.task_id,
                    ref=ref,
                    payload={
                        "tool": tool,
                        "status": "ok",
                        "result_ref": ref,
                        "input": (
                            {"operation_basis": {"reason": "AUTHOR REASON"}}
                            if tool == "materials.categories"
                            else {"ids": ["wals:18A"]}
                        ),
                        "data": {"value": value},
                    },
                )
            )
        session.commit()
    record(runtime, ctx, evidence_refs=[old])
    child = reviewers.refresh(runtime, ctx)[0]
    row = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    original = deepcopy(row["worker"]["review"])
    worker = Invocation(
        ctx.owner,
        ctx.research_id,
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
        worker_scope=row["worker"],
    )

    def emit(kind, data):
        return runtime.store.write(row["id"], row["generation"], kind, data)

    tools = DurableTools(runtime, row, row["generation"], emit)

    class Client:
        calls = 0

        async def respond(self, **kwargs):
            self.calls += 1
            frame = current_frame(kwargs["input"])
            if self.calls == 1:
                assert frame["review_stage"] == "independent"
                assert new not in str(frame) and "AUTHOR REASON" not in str(frame)
                with pytest.raises(ToolFailure):
                    tools.references(worker, [new])
                with runtime.store.database.session() as session:
                    finding = session.get(MemoryRow, "finding")
                    finding.payload = {**finding.payload, "evidence_refs": [new]}
                    session.commit()
            elif self.calls == 2:
                basis = frame["current_author_basis"]
                assert basis["reviewed_nodes"]["finding:finding"]["status"] == "changed"
                assert basis["evidence_refs"] == [new]
                directory = {item["reference"]: item for item in frame["evidence_directory"]}
                assert directory[new]["reference"] == new
                assert directory[new]["read"]["tool"] == "evidence.result"
                assert "AUTHOR REASON" in str(directory[new])
                assert row["worker"]["review"] == original
                assert worker.worker_scope["informed_evidence_refs"] == [new]
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "call_id": "receipt",
                            "name": "evidence__result",
                            "arguments": json.dumps({"result_ref": new}),
                        }
                    ]
                }, {}
            else:
                assert self.calls == 3
                feedback = next(
                    i for i in kwargs["input"] if i.get("type") == "function_call_output"
                )
                actual = json.loads(feedback["output"])
                assert actual["status"] == "ok"
                assert actual["data"]["value"]["data"]["value"]["change"]["included_codes"] == [
                    "a",
                    "b",
                ]
                with pytest.raises(ToolFailure):
                    check_worker_call(worker, tools.tools, "materials.categories", {})
            return {
                "output": [
                    {
                        "type": "function_call",
                        "call_id": f"finish-{self.calls}",
                        "name": "finish",
                        "arguments": json.dumps(
                            {
                                "disposition": "answer",
                                "report": {
                                    "worker_output": {
                                        "summary": "Definition checked.",
                                        "actual_read_scope": [],
                                        "findings": [],
                                        "contrary_evidence": [],
                                        "limitations": [],
                                        "evidence_refs": [],
                                        "requests": [],
                                        "review_concerns": [],
                                    }
                                },
                            }
                        ),
                    }
                ]
            }, {}

    result = asyncio.run(runtime._assist_worker(tools, worker, row, emit, Client()))
    assert result["worker_output"]["summary"] == "Definition checked."
    assert runtime.store.get(ctx.owner, ctx.research_id, row["id"])["worker"]["review"] == original
    tools.close()


@pytest.mark.parametrize("review_failed", [False, True])
def test_report_save_pauses_native_batch_and_resumes_with_saved_readers(case, review_failed):
    from grammosaic.app.research.user_messages import bound_user_message
    from grammosaic.assistant.tasks.store import TaskCommand
    from grammosaic.assistant.tasks.worker_continuation import after_turn

    runtime, ctx, submitted = case
    calls = []
    old_history = "Obsolete draft corrections must not return in the continuation."

    def native(name, call_id, arguments):
        return {
            "type": "function_call",
            "name": name,
            "call_id": call_id,
            "arguments": json.dumps(arguments),
        }

    class Reply:
        client = None

        async def respond(self, **kwargs):
            frame = current_frame(kwargs["input"])
            calls.append(frame)
            if len(calls) == 1:
                return {
                    "output": [
                        native(
                            "tools",
                            "open",
                            {
                                "names": ["workspace.read", "workspace.report.generate"],
                            },
                        )
                    ]
                }, {}
            if len(calls) == 2:
                return {"output": [native("workspace__read", "work", {})]}, {}
            if len(calls) == 3:
                value = next(
                    json.loads(item["output"])
                    for item in kwargs["input"]
                    if item.get("call_id") == "work" and item["type"] == "function_call_output"
                )
                return {
                    "output": [
                        native(
                            "workspace__report__generate",
                            "draft",
                            {
                                "complete": False,
                                "report": {
                                    "title": "Original draft",
                                    "answer": {
                                        "basis": "inference",
                                        "text": "A provisional observation.",
                                        "qualification": "The relationship remains open.",
                                        "evidence_refs": [value["result_ref"]],
                                    },
                                },
                            },
                        ),
                        native(
                            "finish", "obsolete", {"disposition": "answer", "text": old_history}
                        ),
                    ]
                }, {}
            assert len(calls) == 4 or review_failed and len(calls) == 5
            assert not any(item.get("type") == "function_call_output" for item in kwargs["input"])
            assert old_history not in str(kwargs["input"])
            assert frame["report_review_resume"]["report"]["arguments"]["report_id"] == report_id
            assert frame["report_review_resume"]["reviews"][0]["status"] == (
                "failed" if review_failed else "succeeded"
            )
            assert frame["delegated_request"]["event_id"] == original_event
            if review_failed and len(calls) == 4:
                raise RuntimeError("Synthetic coordinator interruption after independent review.")
            return {
                "output": [
                    native(
                        "finish",
                        "blocked",
                        {
                            "disposition": "blocked",
                            "text": "The saved draft still requires treatment.",
                        },
                    )
                ]
            }, {}

        async def close(self):
            pass

    runtime.client_factory = Reply
    owner, research_id = ctx.owner, ctx.research_id
    task = runtime.store.get(owner, research_id, ctx.task_id)
    runtime._work(owner, research_id, task)
    assert len(calls) == 3, [
        event["data"]
        for event in runtime.store.events(owner, research_id, ctx.task_id)
        if event["kind"] in {"error", "tool_completed"}
    ]
    parent = runtime.store.get(owner, research_id, ctx.task_id)
    assert parent["result"]["disposition"] == "wait_background"
    waiting = parent["result"]["report_review_wait"]
    report_id = waiting["report_id"]
    (review_id,) = waiting["worker_ids"]
    assert [task["id"] for _, _, task in submitted] == [review_id]
    with runtime.store.database.session() as session:
        original_event = bound_user_message(session, session.get(TaskRow, ctx.task_id)).event_id
        assert session.get(ReportRow, report_id).payload["publication"] == "draft"
        child = session.get(TaskRow, review_id)
        child.status = "failed" if review_failed else "succeeded"
        session.commit()
    after_turn(runtime, owner, research_id, review_id, 1)
    after_turn(runtime, owner, research_id, review_id, 1)
    assert len(submitted) == 2
    continuation = submitted[-1][2]
    runtime._work(owner, research_id, continuation)
    delivered = runtime.store.get(owner, research_id, continuation["id"])
    if review_failed:
        assert delivered["status"] == "failed"
        retry = runtime.store.command(
            owner,
            research_id,
            "continue",
            TaskCommand(operation_id=uuid4().hex, expected_version=delivered["version"]),
            task_id=continuation["id"],
        )
        runtime._work(owner, research_id, retry)
        delivered = runtime.store.get(owner, research_id, retry["id"])
        assert len(submitted) == 2  # The original failed review is reused on recovery.
    assert delivered["status"] == "succeeded", [
        event["data"]
        for event in runtime.store.events(owner, research_id, continuation["id"])
        if event["kind"] == "error"
    ]
    assert delivered["result"]["disposition"] == "blocked"
    assert len(calls) == (5 if review_failed else 4)


def test_publication_requires_coordinator_receipts_for_saved_draft_and_terminal_review(case):
    runtime, ctx, _ = case
    task = runtime.store.get(ctx.owner, ctx.research_id, ctx.task_id)
    assert runtime.store.write(ctx.task_id, ctx.task_generation, "progress", {}, status="running")
    tools = DurableTools(runtime, task, ctx.task_generation, lambda *args: True)
    original = tools.call(ctx, "workspace.read", {})
    draft = tools.call(
        ctx,
        "workspace.report.generate",
        {
            "report": {
                "title": "Evidence brief",
                "answer": {
                    "basis": "inference",
                    "text": "The result is provisional.",
                    "qualification": "Broader populations remain unobserved.",
                    "evidence_refs": [original.result_ref],
                },
            }
        },
    )
    assert draft.status == "ok", draft.error
    report_id = draft.data["value"]["report_id"]
    (worker_id,) = reviewers.request_report(runtime, ctx, report_id)
    child = runtime.store.get(ctx.owner, ctx.research_id, worker_id)
    reviewer_tools = DurableTools(runtime, child, child["generation"], lambda *args: True)
    reviewer = Invocation(
        ctx.owner,
        ctx.research_id,
        child["input"],
        task_id=worker_id,
        task_generation=child["generation"],
        worker_scope={**child["worker"], "review_stage": "informed"},
    )
    reviewed = reviewer_tools.call(
        ctx=reviewer,
        name="workspace.report.read",
        arguments={
            "report_id": report_id,
            "reading": "body",
        },
    )
    assert reviewed.status == "ok", reviewed.error
    finish(runtime, child)
    publish = {"report_id": report_id, "complete": True}
    assert tools.call(ctx, "workspace.report.generate", publish).error.code == "review_pending"
    assert tools.call(ctx, "workspace.report.read", {"report_id": report_id}).status == "ok"
    assert tools.call(ctx, "workspace.report.generate", publish).error.code == "review_pending"
    assert tools.call(ctx, "research.worker.read", {"worker_id": worker_id}).status == "ok"
    published = tools.call(ctx, "workspace.report.generate", publish)
    assert published.status == "ok", published.error
    assert published.data["value"]["publication"] == "published"
    assert published.data["value"]["report_id"] == report_id
    reviewer_tools.close()
    tools.close()
