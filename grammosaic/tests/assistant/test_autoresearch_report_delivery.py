"""Report composition preserves evidence without creating scientific judgments."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select


from grammosaic.app import reports
from grammosaic.app.report_narrative import ReportDraft, ReportFigure, ReportFinding
from grammosaic.app.storage import MemoryRow, ResearchRecord, TaskRow
from grammosaic.assistant.tasks import reviewers
from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tasks.memory import snapshot
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.tools.handlers.workspace import ReportGenerate, WorkspaceTools
from grammosaic.assistant.tools.types import Invocation, ToolFailure
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.modeling.methods.additive_contracts import ResultView
from grammosaic.research import delegations
from grammosaic.research.claims import Claim
from grammosaic.research.objects import Operation
from grammosaic.research.records import SaveResearchRecord, save
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.autoresearch import outstanding as outstanding  # noqa: F401
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


class Host(WorkspaceTools, EvidenceTools):
    def workspace_generate_report(self, ctx, args):
        # Evidence-focused legacy cases use the real two-step delivery protocol.
        if args.complete and args.report is not None:
            # Final-closure validation is a separate pre-save step in these legacy cases.
            from grammosaic.research.records import read_records

            with self.service.database.session() as session:
                record = self.service.owned(session, ctx.owner, ctx.research_id)
                entries = read_records(session, record)
                closure = next((e for e in entries if e.id == args.closure_record_id), None)
                if closure is None or (
                    closure.closure_review and closure.closure_review.outcome == "incomplete"
                ):
                    reports.closure_record(entries, args.closure_record_id, complete=True)
            draft = super().workspace_generate_report(
                ctx, args.model_copy(update={"complete": False})
            )
            report_id = draft["value"]["id"]
            if not reports.list_reports(self.service, ctx.owner, ctx.research_id):
                return draft  # A binding-only unit substitutes report persistence.
            runtime = self.service.actions.runtime
            review_ctx = Invocation(
                ctx.owner,
                ctx.research_id,
                self.service.get(ctx.owner, ctx.research_id),
                task_id=ctx.task_id,
                task_generation=ctx.task_generation,
            )
            for child in reviewers.refresh(runtime, review_ctx):
                if child.get("id") and child["status"] in {"queued", "running"}:
                    finish_review_with_report_reads(ctx, runtime, child)
            coordinator = runtime.store.get(ctx.owner, ctx.research_id, ctx.task_id)
            read_delivery(
                runtime,
                review_ctx,
                coordinator,
                "workspace.report.read",
                report_id=report_id,
                reading="body",
            )
            for worker_id in reviewers.request_report(runtime, review_ctx, report_id):
                read_delivery(
                    runtime, review_ctx, coordinator, "research.worker.read", worker_id=worker_id
                )
            args = ReportGenerate(
                complete=True, report_id=report_id, closure_record_id=args.closure_record_id
            )
        return super().workspace_generate_report(ctx, args)


def finish_review(runtime, child):
    runtime.store.write(
        child["id"],
        child["generation"],
        "result",
        {
            "worker_output": {
                "summary": "Synthetic evidence checked.",
                "actual_read_scope": ["Synthetic report evidence"],
                "findings": [],
                "contrary_evidence": [],
                "limitations": [],
                "evidence_refs": [],
                "requests": [],
                "review_concerns": [],
            },
            "disposition": "answer",
            "status": "answered",
        },
        status="succeeded",
    )


def read_delivery(runtime, ctx, task, name, **arguments):
    tools = DurableTools(runtime, task, task["generation"], lambda *args: True)
    try:
        observed = tools.call(ctx, name, arguments)
        assert observed.status == "ok", observed.error
        return observed
    finally:
        tools.close()


def finish_review_with_report_reads(ctx, runtime, child):
    task = runtime.store.get(ctx.owner, ctx.research_id, child["id"])
    informed = Invocation(
        ctx.owner,
        ctx.research_id,
        task["input"],
        task_id=task["id"],
        task_generation=task["generation"],
        worker_scope={**task["worker"], "review_stage": "informed"},
    )
    for node in task["worker"]["review"]["nodes"]:
        if not node.startswith("report:"):
            continue
        report_id = node.removeprefix("report:")
        read_delivery(
            runtime, informed, task, "workspace.report.read", report_id=report_id, reading="body"
        )
    finish_review(runtime, child)


@pytest.fixture
def delivery(outstanding, monkeypatch):
    f, actions, plan, _, _ = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        record.payload = {**record.payload, "delegations": []}
        session.commit()
    monkeypatch.setattr(actions.runtime, "submit", lambda *args: None)
    response = f.a.post(
        f"/api/researches/{f.research['id']}/delegations",
        json=op(
            targets=[{"kind": "plan", "id": plan["id"]}],
            request="Explain the available relationship and limitations.",
        ),
    )
    assert response.status_code == 200, response.text
    delegation = next(d for d in response.json()["delegations"] if d["deliverable"] == "research")
    with actions.database.session() as session:
        session.get(TaskRow, delegation["task_id"]).status = "running"
        from grammosaic.research.autoresearch import plan_saved

        plan_saved(
            session.get(ResearchRecord, f.research["id"]),
            session.get(TaskRow, delegation["task_id"]),
            plan,
        )
        delegation = next(
            d
            for d in session.get(ResearchRecord, f.research["id"]).payload["delegations"]
            if d["id"] == delegation["id"]
        )
        session.commit()
    monkeypatch.setattr("grammosaic.assistant.tasks.autoresearch.current", lambda *a: delegation)
    host = Host()
    host.service = actions.research
    ctx = Invocation(
        owner=f.owner,
        research_id=f.research["id"],
        research=host.service.get(f.owner, f.research["id"]),
        task_id=delegation["task_id"],
        task_generation=1,
        results={
            "read": {"status": "ok", "tool": "workspace.read", "data": {"value": "available"}}
        },
    )
    ctx.fixture_closure_ids = set()
    return f, host, ctx, delegation


def finding(reference="read#/data/value"):
    return Claim(
        text="Available evidence cannot yet resolve the research relationship.",
        basis="inference",
        evidence_refs=[reference],
        analysis_fact_refs=[],
        qualification="No fitted estimate is claimed; this is a partial delivery.",
    )


def draft(claim):
    return ReportDraft(title="Research relationship", answer=claim)


def save_closure(delivery, *, outcome="evidence_limited", related_record_ids=(), evidence_refs=()):
    _, host, ctx, _ = delivery
    entry = save(
        host.service,
        ctx.owner,
        ctx.research_id,
        SaveResearchRecord(
            **op(
                record_type="reason",
                title="Synthetic stopping assessment",
                summary="The synthetic answer is bounded by the available evidence.",
                content="This fixture records the stopping judgment before report rendering.",
                basis="inference",
                evidence_refs=list(evidence_refs),
                related_record_ids=list(related_record_ids),
                closure_review={
                    "outcome": outcome,
                    "answer": "The synthetic evidence supports only a bounded answer.",
                    "stop_reason": "Unavailable synthetic evidence prevents further useful work.",
                    "remaining_uncertainties": ["Synthetic evidence has no scientific acceptance."],
                },
            )
        ),
        task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
    )
    ctx.fixture_closure_ids.add(entry.id)
    runtime = host.service.actions.runtime
    review_ctx = Invocation(
        ctx.owner,
        ctx.research_id,
        host.service.get(ctx.owner, ctx.research_id),
        task_id=ctx.task_id,
        task_generation=ctx.task_generation,
    )
    for child in reviewers.refresh(runtime, review_ctx):
        if child.get("id") and child["status"] in {"queued", "running"}:
            finish_review_with_report_reads(ctx, runtime, child)
    return entry


def final_report(delivery, *, report):
    return ReportGenerate(complete=True, closure_record_id=save_closure(delivery).id, report=report)


def assert_no_findings(delivery):
    _, host, ctx, _ = delivery
    with host.service.database.session() as session:
        assert [
            row
            for row in session.scalars(select(MemoryRow))
            if row.id not in ctx.fixture_closure_ids
        ] == []


def stored(delivery):
    f, host, ctx, delegation = delivery
    with host.service.database.session() as session:
        memory = snapshot(session, host.service.owned(session, f.owner, ctx.research_id))
        task = session.get(TaskRow, ctx.task_id)
        assert task.payload.get("result") is None
    state = host.service.get(f.owner, ctx.research_id)
    work = next(d for d in state["delegations"] if d["id"] == delegation["id"])
    return memory, work


def test_authored_claim_is_in_report_without_implicitly_saving_a_shared_finding(delivery):
    f, host, ctx, _ = delivery
    narrative = draft(finding())
    receipt = host.workspace_generate_report(ctx, final_report(delivery, report=narrative))
    report = reports.read_report(host.service, f.owner, ctx.research_id, receipt["value"]["id"])
    assert report.materials.narrative == narrative.model_dump(mode="json")
    assert finding().text in report.html
    assert_no_findings(delivery)
    _, work = stored(delivery)
    assert work["status"] == "completed"


def test_interim_prose_gets_document_review_without_creating_scientific_records(
    delivery,
):
    from grammosaic.research.path import read as read_path

    _, host, ctx, _ = delivery
    save_closure(delivery, outcome="incomplete")
    runtime = host.service.actions.runtime
    review_ctx = Invocation(
        ctx.owner,
        ctx.research_id,
        host.service.get(ctx.owner, ctx.research_id),
        task_id=ctx.task_id,
        task_generation=ctx.task_generation,
    )

    def identities():
        with host.service.database.session() as session:
            memory = set(session.scalars(select(MemoryRow.id)))
            tasks = set(session.scalars(select(TaskRow.id)))
        nodes = {
            node.id
            for node in read_path(host.service, ctx.owner, ctx.research_id).nodes
            if node.role in {"finding", "reason"}
        }
        return memory, tasks, nodes

    before = identities()
    original = draft(finding())
    first = host.workspace_generate_report(ctx, ReportGenerate(report=original))
    host.workspace_generate_report(ctx, ReportGenerate(report=original))
    # Changed source and qualification remain document claims, never semantic
    # deduplication keys for a shared scientific judgment.
    ctx.results["other-read"] = {
        "status": "ok",
        "tool": "workspace.read",
        "data": {"value": "different evidence"},
    }
    changed = draft(
        finding("other-read#/data/value").model_copy(update={"qualification": "A different scope."})
    )
    latest = host.workspace_generate_report(ctx, ReportGenerate(report=changed))
    report_reviews = reviewers.refresh(runtime, review_ctx)
    assert any(child["status"] in {"queued", "running"} for child in report_reviews)
    for child in report_reviews:
        if child["status"] in {"queued", "running"}:
            finish_review(runtime, child)
    after = identities()
    assert after[0] == before[0]
    assert after[2] == before[2]
    saved = reports.read_report(host.service, ctx.owner, ctx.research_id, first["value"]["id"])
    assert saved.materials.narrative == original.model_dump(mode="json")
    revised = reports.read_report(host.service, ctx.owner, ctx.research_id, latest["value"]["id"])
    assert revised.materials.narrative == changed.model_dump(mode="json")
    assert saved.materials.evidence[0].value == "available"
    assert revised.materials.evidence[0].value == "different evidence"

    entry = save(
        host.service,
        ctx.owner,
        ctx.research_id,
        SaveResearchRecord(
            **op(
                record_type="finding",
                judgment_kind="interpretation",
                title="New scientific judgment",
                summary=finding().text,
                content=finding().text,
                basis="inference",
                qualification=finding().qualification,
                related_record_ids=list(ctx.fixture_closure_ids),
            )
        ),
        task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
    )
    children = [
        child
        for child in reviewers.refresh(runtime, review_ctx)
        if child["status"] in {"queued", "running"}
    ]
    assert len(children) == 1
    child = runtime.store.get(ctx.owner, ctx.research_id, children[0]["id"])
    assert f"finding:{entry.id}" in child["worker"]["review"]["nodes"]
    assert identities()[0] == before[0] | {entry.id}

    # A later writing turn reuses that shared judgment without reattributing it,
    # including when the judgment has no model-result binding.
    from grammosaic.assistant.tools.handlers.records import RecordTools, ResearchRecordRead
    from grammosaic.research.delegations import put

    for child in children:
        finish_review(runtime, child)
    source_task_id = ctx.task_id
    with host.service.database.session() as session:
        source = session.get(TaskRow, source_task_id)
        source.status = "succeeded"
        continuation = TaskRow(
            id="later-report-writer",
            research_id=ctx.research_id,
            kind=source.kind,
            status="running",
            version=1,
            generation=1,
            payload={**source.payload, "id": "later-report-writer", "parent_id": source.id},
        )
        session.add(continuation)
        delegation = delivery[3]
        delegation.update(task_id=continuation.id)
        put(session.get(ResearchRecord, ctx.research_id), delegation)
        session.commit()
    ctx.task_id = continuation.id
    ctx.results["shared-read"] = {
        "status": "ok",
        "tool": "research.record.read",
        "input": {"record_id": entry.id},
        "data": RecordTools.research_record_read(host, ctx, ResearchRecordRead(record_id=entry.id)),
    }
    before_reuse = identities()
    for _ in range(2):
        receipt = host.workspace_generate_report(
            ctx, ReportGenerate(report=draft(finding("shared-read#/data/value/content")))
        )
        report = reports.read_report(
            host.service, ctx.owner, ctx.research_id, receipt["value"]["id"]
        )
        retained = next(item for item in report.materials.records if item.id == entry.id)
        assert retained.source_task == source_task_id
        assert retained.content == entry.content
        assert retained.qualification == entry.qualification
        assert retained.bindings == entry.bindings == []
    assert identities() == before_reuse
    original_report = report.model_dump(mode="json")
    corrected = save(
        host.service,
        ctx.owner,
        ctx.research_id,
        SaveResearchRecord(
            **op(
                record_type="finding",
                title="Narrowed scientific judgment",
                summary=entry.summary,
                content=entry.content,
                basis="inference",
                qualification="Different scientific scope.",
                related_record_ids=list(ctx.fixture_closure_ids),
                supersedes=entry.id,
                action="correct",
            )
        ),
        task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
    )
    assert corrected.id != entry.id
    assert corrected.qualification != entry.qualification
    assert (
        reports.read_report(host.service, ctx.owner, ctx.research_id, report.id).model_dump(
            mode="json"
        )
        == original_report
    )


def test_unknown_reference_is_correctable_and_saves_nothing(delivery):
    f, host, ctx, _ = delivery
    with pytest.raises(ToolFailure, match="issued valid evidence"):
        host.workspace_generate_report(
            ctx, final_report(delivery, report=draft(finding("unknown#/value")))
        )
    assert_no_findings(delivery)
    assert reports.list_reports(host.service, f.owner, ctx.research_id) == []
    _, work = stored(delivery)
    assert work["status"] != "completed"
    host.workspace_generate_report(ctx, final_report(delivery, report=draft(finding())))
    assert stored(delivery)[1]["status"] == "completed"


@pytest.mark.parametrize("failure", ["stop", "render"])
def test_stop_or_render_failure_leaves_no_findings_or_completion(delivery, monkeypatch, failure):
    f, host, ctx, delegation = delivery
    original = reports.render_report

    def fail(*args, **kwargs):
        if failure == "render":
            raise RuntimeError("synthetic rendering failure")
        result = original(*args, **kwargs)
        delegations.control(
            host.service, f.owner, ctx.research_id, delegation["id"], Operation(**op())
        )
        return result

    monkeypatch.setattr(reports, "render_report", fail)
    with pytest.raises((ConflictError, RuntimeError)):
        host.workspace_generate_report(ctx, final_report(delivery, report=draft(finding())))
    assert_no_findings(delivery)
    assert reports.list_reports(host.service, f.owner, ctx.research_id) == []
    assert stored(delivery)[1]["status"] != "completed"


def test_foreign_result_binding_cannot_complete_report(delivery):
    f, host, ctx, _ = delivery
    ctx.results["foreign"] = {
        "status": "ok",
        "tool": "analysis.result",
        "data": {"binding": {"analysis_plan": "outside-plan", "analysis_result": "outside-result"}},
    }
    with pytest.raises(ConflictError, match="本次研究之外的结果"):
        host.workspace_generate_report(
            ctx, final_report(delivery, report=draft(finding("foreign#/data/binding")))
        )
    assert reports.list_reports(host.service, f.owner, ctx.research_id) == []
    assert_no_findings(delivery)


def save_frozen_input(session, research_id, plan, job_id, input_id):
    from grammosaic.app.relationships.contracts import JobOut
    from grammosaic.app.storage import RelationshipJobRow

    frozen = JobOut(
        id=job_id, research_id=research_id, plan_id=plan["id"], revision=plan["revision"],
        kind="input", status="ready", generation=1, created_at="synthetic",
        updated_at="synthetic", input_id=input_id,
    )
    session.add(RelationshipJobRow(
        id=job_id, research_id=research_id, plan_id=plan["id"], kind="input", status="ready",
        generation=1, binding={"plan": plan}, payload=frozen.model_dump(mode="json"),
    ))


@pytest.mark.parametrize("same_delegation", [True, False])
def test_selected_plan_can_reuse_its_original_result_from_an_earlier_delegation(
    delivery, monkeypatch, same_delegation
):
    from grammosaic.app.storage import RelationshipJobRow, RelationshipResultRow, ResearchRecord
    from tests.fixtures.assistant.frozen_reviews import save_plan, specification

    f, host, ctx, delegation = delivery
    plan = save_plan(f, specification())
    with host.service.database.session() as session:
        record = session.get(ResearchRecord, ctx.research_id)
        workspace_plan = record.payload["plans"][0]
        save_frozen_input(session, ctx.research_id, plan, "synthetic-input-job", "synthetic-input")
        host.service.replace_plan(record, {**workspace_plan, "analysis_plan_id": plan["id"]})
        session.add(
            RelationshipJobRow(
                id="synthetic-run",
                research_id=ctx.research_id,
                plan_id=plan["id"],
                kind="run",
                status="succeeded",
                generation=1,
                payload={
                    "id": "synthetic-run",
                    "research_id": ctx.research_id,
                    "plan_id": plan["id"],
                    "revision": 1,
                    "kind": "run",
                    "status": "succeeded",
                    "generation": 1,
                    "created_at": "synthetic",
                    "updated_at": "synthetic",
                    "input_job_id": "synthetic-input-job",
                    "input_id": "synthetic-input",
                    "result_handle": "synthetic-result",
                    "content_result_id": "synthetic-content",
                },
                binding={
                    "delegation_id": delegation["id"] if same_delegation else "other",
                    "plan": plan,
                },
            )
        )
        session.flush()
        session.add(
            RelationshipResultRow(
                id="synthetic-result",
                run_id="synthetic-run",
                payload={
                    "input_job_id": "synthetic-input-job",
                    "input_id": "synthetic-input",
                    "content_result_id": "synthetic-content",
                    "generation": 1,
                },
            )
        )
        session.commit()
    binding = dict(
        analysis_contract=plan["specification"]["version"],
        analysis_plan=plan["id"],
        analysis_revision=1,
        analysis_input_job="synthetic-input-job",
        analysis_input_id="synthetic-input",
        analysis_result="synthetic-result",
        analysis_content_result_id="synthetic-content",
    )
    ctx.results["result"] = {
        "status": "ok",
        "tool": "analysis.result",
        "data": {"binding": binding},
    }

    # Rendering is a synthetic substitute: this test checks persistence and scope,
    # never opens or fabricates a numerical model artifact.
    def render(materials, relationships, owner, *, plan_id, report_id):
        return reports.ProgressReport(
            id=report_id,
            research_id=ctx.research_id,
            plan_id=None,
            title="Synthetic report",
            html="synthetic",
            created_at="synthetic",
            materials=materials,
        )

    monkeypatch.setattr(reports, "render_report", render)
    command = final_report(delivery, report=draft(finding("result#/data/binding")))
    receipt = host.workspace_generate_report(ctx, command)
    report = reports.read_report(host.service, f.owner, ctx.research_id, receipt["value"]["id"])
    assert report.materials.evidence[0].binding == binding
    assert receipt["value"]["fulfilled_result_ids"] == ["synthetic-result"]
    assert_no_findings(delivery)
    assert stored(delivery)[1]["status"] == "completed"


def test_comparison_finding_retains_both_original_result_bindings(delivery, monkeypatch):
    f, host, ctx, _ = delivery
    selections = [dict(result_id=side) for side in ("left-result", "right-result")]
    from grammosaic.app.storage import RelationshipJobRow, RelationshipResultRow
    from tests.fixtures.assistant.frozen_reviews import save_plan, specification

    plan = save_plan(f, specification())
    with host.service.database.session() as session:
        for selection in selections:
            identity = selection["result_id"]
            save_frozen_input(session, ctx.research_id, plan, f"{identity}-input-job", f"{identity}-input")
            session.add(
                RelationshipJobRow(
                    id=f"{identity}-run",
                    research_id=ctx.research_id,
                    plan_id=plan["id"],
                    kind="run",
                    status="succeeded",
                    generation=1,
                    payload={
                        "input_id": f"{identity}-input",
                        "content_result_id": f"{identity}-content",
                        "input_job_id": f"{identity}-input-job",
                        "result_handle": identity,
                    },
                    binding={"plan": plan},
                )
            )
            session.flush()
            session.add(
                RelationshipResultRow(
                    id=identity,
                    run_id=f"{identity}-run",
                    payload={
                        "input_id": f"{identity}-input",
                        "content_result_id": f"{identity}-content",
                        "input_job_id": f"{identity}-input-job",
                        "generation": 1,
                    },
                )
            )
        session.commit()
    ctx.results["comparison"] = {
        "status": "ok",
        "tool": "analysis.model_comparison",
        "input": dict(left=selections[0], right=selections[1]),
        "data": {
            "value": dict(left=selections[0], right=selections[1], value={"comparable": True})
        },
    }

    def no_scientific_reread(*args, **kwargs):
        pytest.fail("Report binding must use saved identity envelopes")

    monkeypatch.setattr(host.service.relationships, "result", no_scientific_reread)
    monkeypatch.setattr(host.service.relationships, "input", no_scientific_reread)
    captured = {}

    def generate(*args, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(materials=SimpleNamespace(evidence=kwargs["evidence"]),
                               model_dump=lambda **kwargs: {"id": "synthetic"})

    monkeypatch.setattr(reports, "generate_report", generate)
    receipt = host.workspace_generate_report(
        ctx, final_report(delivery, report=draft(finding("comparison#/data/value/value")))
    )
    assert receipt["value"]["fulfilled_result_ids"] == ["left-result", "right-result"]
    assert [(b.analysis_result, b.analysis_input_job, b.analysis_input_id)
            for b in captured["cited_bindings"]] == [
        (side, f"{side}-input-job", f"{side}-input") for side in ("left-result", "right-result")
    ]


@pytest.mark.parametrize(
    ("reader", "defect"),
    [
        ("result", None),
        ("result", "binding"),
        ("result", "material"),
        ("result", "missing_input"),
        ("result", "wrong_input"),
        ("record", None),
        ("record", "binding"),
        ("record", "material"),
        ("record", "foreign_record"),
        ("record", "forged_record"),
        ("record", "forged_qualification"),
        ("record", "forged_source"),
        ("record", "stale_record"),
    ],
)
def test_report_reuses_cited_prior_analysis_without_granting_plan_write_scope(
    delivery, monkeypatch, reader, defect
):
    from grammosaic.app.storage import ArtifactRow, RelationshipJobRow, RelationshipResultRow
    from tests.fixtures.assistant.frozen_reviews import save_plan, specification

    f, host, ctx, delegation = delivery
    saved = save_plan(f, specification())
    original = deepcopy(delegation["plan"])
    original.update(id="prior-workspace-plan", title="Prior analysis")
    if defect == "material":
        original["variables"][0]["name"] = "Different saved material"
    saved["workspace_plan"] = original
    value = json.loads(Path("tests/fixtures/modeling/additive-contract-examples.json").read_text())[
        "result_view"
    ]
    value = ResultView.model_validate(value).model_dump(mode="json")
    input_id, content_id = value["input"]["input_id"], value["result_id"]
    binding = dict(
        analysis_contract=saved["specification"]["version"],
        analysis_plan=saved["id"],
        analysis_revision=1,
        analysis_input_job="prior-input",
        analysis_input_id=input_id,
        analysis_result="prior-result",
        analysis_content_result_id=content_id,
    )
    payload = dict(
        id="prior-run",
        research_id=ctx.research_id,
        plan_id=saved["id"],
        revision=1,
        kind="run",
        status="succeeded",
        generation=1,
        created_at="synthetic",
        updated_at="synthetic",
        input_job_id="prior-input",
        input_id=input_id,
        result_handle="prior-result",
        content_result_id=content_id,
    )
    with host.service.database.session() as session:
        if defect != "missing_input":
            save_frozen_input(session, ctx.research_id, saved, "prior-input",
                              "another-input" if defect == "wrong_input" else input_id)
        session.add(
            RelationshipJobRow(
                id="prior-run",
                research_id=ctx.research_id,
                plan_id=saved["id"],
                kind="run",
                status="succeeded",
                generation=1,
                payload=payload,
                binding={"plan": saved},
            )
        )
        session.flush()
        session.add(
            RelationshipResultRow(
                id="prior-result",
                run_id="prior-run",
                payload={
                    "input_job_id": "prior-input",
                    "input_id": input_id,
                    "content_result_id": "changed" if defect == "binding" else content_id,
                    "generation": 1,
                },
            )
        )
        session.commit()
    prior_read = {
        "tool": "analysis.result",
        "status": "ok",
        "research_id": ctx.research_id,
        "result_ref": "prior-read",
        "data": {"binding": binding},
    }
    if reader == "result":
        with host.service.database.session() as session:
            parent = session.get(TaskRow, ctx.task_id)
            earlier = TaskRow(
                id="prior-evidence-task",
                research_id=ctx.research_id,
                kind=parent.kind,
                status="succeeded",
                version=1,
                generation=1,
                payload={**parent.payload, "id": "prior-evidence-task"},
            )
            session.add(earlier)
            session.flush()
            session.add(ArtifactRow(task_id=earlier.id, ref="prior-read", payload=prior_read))
            session.commit()
    else:
        ctx.results["prior-read"] = prior_read
    # Only the scientific saved readers are substituted; collect/render/save are real.
    monkeypatch.setattr(
        host.service.relationships,
        "result",
        lambda *a: {
            "id": "prior-result",
            "input_job_id": "prior-input",
            "plan": saved,
            "value": value,
            "current_specification_matches": True,
        },
    )
    monkeypatch.setattr(
        host.service.relationships,
        "predictive_review",
        lambda *a, **kwargs: SimpleNamespace(
            kind=a[4],
            status="not_performed",
            value=None,
        ),
    )
    claim = finding("prior-read#/data/binding")
    if reader == "record":
        from grammosaic.assistant.tools.handlers.records import RecordTools, ResearchRecordRead
        from grammosaic.research.delegations import put

        input_binding = {**binding, "analysis_result": None, "analysis_content_result_id": None}
        ctx.results["prior-input-read"] = {
            "tool": "analysis.input",
            "status": "ok",
            "data": {"binding": input_binding},
        }
        original_refs = ["prior-input-read#/data/binding", "prior-read#/data/binding"]
        with host.service.database.session() as session:
            for ref in ("prior-input-read", "prior-read"):
                session.add(ArtifactRow(task_id=ctx.task_id, ref=ref, payload=ctx.results[ref]))
            session.commit()
        entry = save(
            host.service,
            ctx.owner,
            ctx.research_id,
            SaveResearchRecord(
                **op(
                    record_type="finding",
                    title="Original saved finding",
                    summary="The original saved result supports a bounded relationship.",
                    content="The saved original result supports only a bounded relationship.",
                    basis="inference",
                    evidence_refs=original_refs,
                )
            ),
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
        )
        assert [b.model_dump() for b in entry.bindings] == [input_binding, binding]
        closure = save_closure(
            delivery, related_record_ids=[entry.id], evidence_refs=[original_refs[-1]]
        )
        assert [b.model_dump() for b in closure.bindings] == [binding]
        with host.service.database.session() as session:
            parent = session.get(TaskRow, ctx.task_id)
            parent.status = "succeeded"
            continuation = TaskRow(
                id="report-continuation",
                research_id=ctx.research_id,
                kind=parent.kind,
                status="running",
                version=1,
                generation=1,
                payload={**parent.payload, "id": "report-continuation", "parent_id": parent.id},
            )
            session.add(continuation)
            delegation.update(task_id=continuation.id)
            put(session.get(ResearchRecord, ctx.research_id), delegation)
            session.commit()
        ctx.task_id = continuation.id
        ctx.results = {
            "shared-read": {
                "status": "ok",
                "tool": "research.record.read",
                "input": {"record_id": entry.id},
                "data": RecordTools.research_record_read(
                    host, ctx, ResearchRecordRead(record_id=entry.id)
                ),
            }
        }
        if defect == "foreign_record":
            from tests.fixtures.workspace import create

            foreign = create(f.b)
            with host.service.database.session() as session:
                session.get(MemoryRow, entry.id).research_id = foreign["id"]
                session.commit()
        elif defect == "forged_record":
            ctx.results["shared-read"]["data"]["value"]["bindings"][1]["analysis_input_id"] = (
                "fabricated-input"
            )
        elif defect == "forged_qualification":
            ctx.results["shared-read"]["data"]["value"]["qualification"] = "Different population."
        elif defect == "forged_source":
            ctx.results["shared-read"]["data"]["value"]["source_task"] = ctx.task_id
        elif defect == "stale_record":
            with host.service.database.session() as session:
                row = session.get(MemoryRow, entry.id)
                changed = deepcopy(row.payload)
                changed["bindings"][1]["analysis_input_id"] = "changed-input"
                row.payload = changed
                session.commit()
        claim = finding("shared-read#/data/value/content")
    narrative = ReportDraft(
        title="Read-only revision",
        answer=claim,
        findings=[
            ReportFinding(
                title="Prior relationship",
                claim=claim,
                figures=[
                    ReportFigure(
                        result_handle="prior-result", variable_id="X1", kind="relationship"
                    )
                ],
            )
        ],
    )
    command = (
        ReportGenerate(complete=True, closure_record_id=closure.id, report=narrative)
        if reader == "record"
        else final_report(delivery, report=narrative)
    )
    if defect in {
        "foreign_record",
        "forged_record",
        "forged_qualification",
        "forged_source",
        "stale_record",
    }:
        with pytest.raises(ToolFailure, match="Original research record identity changed"):
            host.workspace_generate_report(ctx, command)
        assert reports.list_reports(host.service, f.owner, ctx.research_id) == []
        return
    if defect in {"binding", "missing_input", "wrong_input"}:
        with pytest.raises(ConflictError):
            host.workspace_generate_report(ctx, command)
        assert reports.list_reports(host.service, f.owner, ctx.research_id) == []
        return
    receipt = host.workspace_generate_report(ctx, command)
    report = reports.read_report(host.service, f.owner, ctx.research_id, receipt["value"]["id"])
    assert "<svg" in report.html
    assert [r.result_handle for r in report.materials.results] == ["prior-result"]
    assert report.materials.analyses[0].plan.workspace_plan.id == "prior-workspace-plan"
    assert [v.model_dump(mode="json") for v in report.materials.result_views] == [value]
    if reader == "result":
        assert ctx.loaded_evidence_refs == {"prior-read"}
        assert ctx.results["prior-read"] == prior_read
    if reader == "record":
        assert receipt["value"]["fulfilled_result_ids"] == ["prior-result"]
        retained = next(item for item in report.materials.records if item.id == entry.id)
        assert retained.bindings == entry.bindings
        assert retained.source_task == entry.source_task != ctx.task_id
        assert retained.content == entry.content
        assert len([item for item in report.materials.records if item.id == entry.id]) == 1
        assert report.materials.closure_record_id == closure.id
    _, work = stored(delivery)
    assert [t["id"] for t in work["targets"] if t["kind"] == "plan"] == [
        t["id"] for t in delegation["targets"] if t["kind"] == "plan"
    ]
    assert "prior-workspace-plan" not in [t["id"] for t in work["targets"] if t["kind"] == "plan"]


def test_failed_job_is_operational_evidence_for_a_report_without_results(delivery):
    f, host, ctx, _ = delivery
    ctx.results["failed-job"] = {
        "status": "ok",
        "tool": "analysis.job",
        "input": {"job_id": "failed-run"},
        "data": {
            "value": {
                "id": "failed-run",
                "status": "failed",
                "error": "Synthetic calculation failed",
            }
        },
    }
    claim = Claim(
        text="The calculation failed; no fitted relationship can be reported.",
        basis="program_fact",
        evidence_refs=["failed-job#/data/value/status", "failed-job#/data/value/error"],
        analysis_fact_refs=[],
        qualification="The failure is an execution limitation, not a scientific result.",
    )
    receipt = host.workspace_generate_report(ctx, final_report(delivery, report=draft(claim)))
    report = reports.read_report(host.service, f.owner, ctx.research_id, receipt["value"]["id"])
    saved_claim = report.materials.narrative["answer"]
    assert {k: v for k, v in saved_claim.items() if k in Claim.model_fields} == {
        **claim.model_dump(mode="json"), "citation_status": "resolved",
    }
    assert claim.text in report.html
    assert_no_findings(delivery)
    _, work = stored(delivery)
    assert work["status"] == "completed"


def test_all_narrative_claims_retain_evidence_and_original_saved_report(delivery, monkeypatch):
    from html.parser import HTMLParser

    f, host, ctx, _ = delivery
    answer = finding()
    process = answer.model_copy(
        update={"text": "The original evidence was inspected before interpreting it."}
    )
    result = answer.model_copy(
        update={"text": "Available evidence supports only a bounded answer."}
    )
    limit = answer.model_copy(
        update={"text": "An unexecuted fit cannot support a numerical association."}
    )
    narrative = ReportDraft(
        title="A bounded research answer",
        answer=answer,
        process=[process],
        findings=[ReportFinding(title="Evidence boundary", claim=result)],
        limitations=[limit, answer],
    )
    receipt = host.workspace_generate_report(ctx, final_report(delivery, report=narrative))
    saved = reports.read_report(host.service, f.owner, ctx.research_id, receipt["value"]["id"])
    assert saved.materials.narrative == narrative.model_dump(mode="json")
    for claim in (answer, process, result, limit):
        assert not any(entry.content == claim.text for entry in saved.materials.records)
        assert claim.text in saved.html
    assert_no_findings(delivery)
    evidence = saved.materials.evidence
    assert len(evidence) == 1
    assert evidence[0].reference == "read#/data/value"
    assert evidence[0].tool == "workspace.read"
    assert evidence[0].value == "available"

    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.targets = set()
            self.links = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if "id" in attrs:
                self.targets.add(attrs["id"])
            if tag == "a" and attrs.get("href", "").startswith("#"):
                self.links.append(attrs["href"][1:])

    parsed = Links()
    parsed.feed(saved.html)
    assert parsed.links and all(target in parsed.targets for target in parsed.links)
    assert "read#/data/value" not in saved.html  # Exact identity stays in saved evidence.
    assert "<svg" not in saved.html  # No fitted result was available to plot.

    def forbidden(*args, **kwargs):
        pytest.fail("Reading/exporting a saved report must not read current scientific results")

    monkeypatch.setattr(host.service.relationships, "result", forbidden)
    monkeypatch.setattr(host.service.relationships, "input", forbidden)
    ctx.results["read"]["data"]["value"] = "changed after report delivery"
    reread = reports.read_report(host.service, f.owner, ctx.research_id, saved.id)
    assert reread == saved
    download = f.a.get(f"/api/researches/{ctx.research_id}/reports/{saved.id}")
    assert download.status_code == 200, download.text
    assert download.json()["html"] == saved.html


@pytest.mark.parametrize("section", ["process", "findings", "limitations"])
def test_invalid_evidence_in_any_section_prevents_the_entire_delivery(delivery, section):
    f, host, ctx, _ = delivery
    draft = ReportDraft(title="No partial delivery", answer=finding())
    from grammosaic.app.report_narrative import ReportClaim

    invalid = ReportClaim.model_validate(finding("unknown#/data/value"))
    if section == "findings":
        draft.findings = [ReportFinding(title="Unsupported finding", claim=invalid)]
    else:
        setattr(draft, section, [invalid])
    with pytest.raises(ToolFailure, match="issued valid evidence"):
        host.workspace_generate_report(ctx, final_report(delivery, report=draft))
    assert reports.list_reports(host.service, f.owner, ctx.research_id) == []
    assert_no_findings(delivery)
    assert stored(delivery)[1]["status"] != "completed"


def test_figure_without_a_saved_result_cannot_leave_a_delivery(delivery):
    f, host, ctx, _ = delivery
    narrative = ReportDraft(
        title="Unavailable figure",
        answer=finding(),
        findings=[
            ReportFinding(
                title="Cannot invent a result",
                claim=finding(),
                figures=[
                    ReportFigure(
                        result_handle="nonexistent-result",
                        variable_id="dplace:X1",
                        kind="relationship",
                    )
                ],
            )
        ],
    )
    with pytest.raises(ToolFailure) as failure:
        host.workspace_generate_report(ctx, final_report(delivery, report=narrative))
    assert failure.value.code == "invalid_input"
    assert reports.list_reports(host.service, f.owner, ctx.research_id) == []
    assert_no_findings(delivery)
    assert stored(delivery)[1]["status"] != "completed"


def test_default_authored_report_receipt_does_not_complete_mandate(delivery):
    _, host, ctx, _ = delivery
    receipt = host.workspace_generate_report(ctx, ReportGenerate(report=draft(finding())))
    value = receipt["value"]
    assert value["report_id"] == value["id"]
    assert value["complete"] is False
    assert value["fulfilled_result_ids"] == []
    assert stored(delivery)[1]["status"] != "completed"
    final = host.workspace_generate_report(ctx, final_report(delivery, report=draft(finding())))
    assert final["value"]["complete"] is True
    assert final["value"]["report_id"] != value["report_id"]
    assert stored(delivery)[1]["status"] == "completed"


@pytest.mark.parametrize("outcome", ["supported", "evidence_limited"])
def test_final_delivery_uses_saved_scientific_review_and_retains_its_outcome(delivery, outcome):
    f, host, ctx, _ = delivery
    review = save_closure(delivery, outcome=outcome)
    receipt = host.workspace_generate_report(
        ctx,
        ReportGenerate(complete=True, closure_record_id=review.id, report=draft(finding())),
    )
    report = reports.read_report(host.service, f.owner, ctx.research_id, receipt["value"]["id"])
    assert report.materials.closure_record_id == review.id
    saved = next(item for item in report.materials.records if item.id == review.id)
    assert saved.closure_review == review.closure_review
    assert finding().text in report.html
    assert saved.closure_review.answer not in report.html
    assert saved.closure_review.stop_reason not in report.html
    assert saved.closure_review.remaining_uncertainties[0] in report.html
    assert stored(delivery)[1]["status"] == "completed"


@pytest.mark.parametrize("defect", ["absent", "incomplete", "missing", "wrong_delegation"])
def test_final_delivery_rejects_absent_incomplete_or_foreign_closure(delivery, defect):
    f, host, ctx, delegation = delivery
    identity = None
    if defect == "missing":
        identity = "nonexistent-review"
    elif defect == "incomplete":
        identity = save_closure(delivery, outcome="incomplete").id
    elif defect == "wrong_delegation":
        identity = save_closure(delivery).id
        previous_id = delegation["id"]
        delegations.control(host.service, f.owner, ctx.research_id, previous_id, Operation(**op()))
        response = f.a.post(
            f"/api/researches/{ctx.research_id}/delegations",
            json=op(
                targets=delegation["targets"],
                request="A different synthetic research question.",
            ),
        )
        assert response.status_code == 200, response.text
        other = response.json()["delegations"][-1]
        assert other["id"] != previous_id
        with host.service.database.session() as session:
            source = session.get(TaskRow, other["task_id"])
            source.status = "running"
            generation = source.generation
            saved = session.get(MemoryRow, identity)
            original_source = session.get(TaskRow, saved.payload["source_task"])
            assert original_source.payload["delegation_id"] == previous_id
            session.commit()
        ctx.task_id, ctx.task_generation = other["task_id"], generation
        delegation.clear()
        delegation.update(other)
    messages = {
        "absent": "closure_record_id for final delivery",
        "incomplete": "incomplete scientific review",
        "missing": "must name a saved review",
        "wrong_delegation": "must name a saved review in this research delegation",
    }
    with pytest.raises(InvalidInputError, match=messages[defect]):
        host.workspace_generate_report(
            ctx,
            ReportGenerate(complete=True, closure_record_id=identity, report=draft(finding())),
        )
    assert reports.list_reports(host.service, f.owner, ctx.research_id) == []
    assert_no_findings(delivery)
    assert stored(delivery)[1]["status"] != "completed"


def save_guidance(delivery):
    f, _, ctx, _ = delivery
    response = f.a.post(
        f"/api/researches/{ctx.research_id}/requirements",
        json=op(text="Treat the synthetic measurement as observed behavior."),
    )
    assert response.status_code == 200, response.text
    return response.json()["requirements"][-1]


def correct_guidance(delivery, guidance):
    f, _, ctx, _ = delivery
    response = f.a.post(
        f"/api/researches/{ctx.research_id}/requirements",
        json=op(
            requirement_id=guidance["id"],
            expected_version=guidance["version"],
            text="The measurement records norms, not observed behavior.",
        ),
    )
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("during_render", [False, True])
def test_expert_correction_requires_review_before_final_delivery(
    delivery, monkeypatch, during_render
):
    f, host, ctx, _ = delivery
    guidance = save_guidance(delivery)
    review = save_closure(
        delivery,
        related_record_ids=[f"requirement:{guidance['id']}:{guidance['version']}"],
    )
    if during_render:
        original = reports.render_report

        def render(*args, **kwargs):
            report = original(*args, **kwargs)
            correct_guidance(delivery, guidance)
            return report

        monkeypatch.setattr(reports, "render_report", render)
    else:
        correct_guidance(delivery, guidance)
    with pytest.raises(InvalidInputError, match="need review|changed while rendering"):
        host.workspace_generate_report(
            ctx,
            ReportGenerate(complete=True, closure_record_id=review.id, report=draft(finding())),
        )
    assert len(reports.list_reports(host.service, f.owner, ctx.research_id)) == (
        0 if during_render else 1
    )
    assert_no_findings(delivery)
    memory, work = stored(delivery)
    current = next(item for item in memory.entries if item.id == review.id)
    assert current.status == "needs_review"
    assert current.closure_review == review.closure_review
    assert work["status"] != "completed"


def test_incomplete_review_can_be_saved_with_an_interim_report(delivery):
    f, host, ctx, _ = delivery
    review = save_closure(delivery, outcome="incomplete")
    receipt = host.workspace_generate_report(
        ctx, ReportGenerate(closure_record_id=review.id, report=draft(finding()))
    )
    report = reports.read_report(host.service, f.owner, ctx.research_id, receipt["value"]["id"])
    assert receipt["value"]["complete"] is False
    assert report.materials.closure_record_id == review.id
    assert stored(delivery)[1]["status"] != "completed"


@pytest.mark.parametrize("reader_tool", ["literature.read", "literature.keyword"])
def test_report_bibliography_survives_evidence_reader_wrappers(reader_tool):
    from grammosaic.app.evidence.references import resolve

    source = dict(work_id="actual-work", title="Actual source", authors=["Actual author"])
    original = dict(
        tool=reader_tool,
        status="ok",
        data=dict(
            value=dict(
                items=[
                    dict(
                        source=source,
                        content=dict(page_label="17", text="Large selected source body"),
                    ),
                    dict(
                        source=dict(work_id="other", title="Unselected source"),
                        content=dict(page_label="99", text="Other source body"),
                    ),
                ]
            )
        ),
    )
    selected = "literature#/data/value/items/0/content/text"
    first = dict(
        tool="evidence.result",
        status="ok",
        input=dict(result_ref="literature"),
        data=dict(value=original),
    )
    second = dict(
        tool="evidence.result",
        status="ok",
        input=dict(result_ref="first#/data/value/data/value/items/0"),
        data=dict(value=original["data"]["value"]["items"][0]),
    )
    scalar = dict(
        tool="evidence.result",
        status="ok",
        input=dict(result_ref=selected),
        data=dict(value="Large selected source body"),
    )
    ctx = SimpleNamespace(
        results=dict(literature=original, first=first, second=second, scalar=scalar),
        worker_scope=None,
    )
    before = deepcopy(ctx.results)
    host = Host()
    direct = host._report_evidence(ctx, selected)
    for reference in (
        "first#/data/value/data/value/items/0/content/text",
        "second#/data/value/content/text",
        "scalar#/data/value",
        "scalar",
    ):
        projected = host._report_evidence(ctx, reference)
        assert projected.reference == reference
        assert projected.tool == reader_tool
        assert projected.value == direct.value
        assert projected.value["source"] == source
        assert projected.value["location"] == dict(page_label="17")
        assert "source body" not in str(projected.value)
        assert "Unselected source" not in str(projected.value)
        assert resolve(ctx.results, reference) is not None
    assert ctx.results == before


def test_evidence_reader_does_not_turn_worker_source_shaped_text_into_bibliography():
    original = dict(
        tool="worker.result",
        status="ok",
        data=dict(
            value=dict(
                source=dict(title="Worker assertion"),
                text="Unverified generated prose",
            )
        ),
    )
    wrapper = dict(
        tool="evidence.result",
        status="ok",
        input=dict(result_ref="worker"),
        data=dict(value=original),
    )
    ctx = SimpleNamespace(
        owner="owner", research_id="research", results=dict(worker=original, wrapper=wrapper),
        worker_scope=None,
    )
    projected = Host()._report_evidence(ctx, "wrapper#/data/value/data/value")
    assert projected.tool == "evidence.result"
    assert projected.value is None


def test_saved_report_cites_reread_literature_without_retaining_source_body(delivery):
    f, host, ctx, _ = delivery
    original = dict(
        tool="literature.read",
        status="ok",
        data=dict(
            value=dict(
                source=dict(work_id="paper", title="Actual paper", authors=["Source author"]),
                content=dict(page_label="17", text="Source-body sentinel"),
            )
        ),
    )
    ctx.results["paper-read"] = original
    ctx.results["paper-reread"] = dict(
        tool="evidence.result",
        status="ok",
        input=dict(result_ref="paper-read#/data/value/content/text"),
        data=dict(value="Source-body sentinel"),
    )
    reference = "paper-reread#/data/value"
    narrative = ReportDraft(
        title="Scientific question",
        answer=Claim(
            text="Qualified literature interpretation",
            qualification="Limited to the cited passage.",
            basis="inference",
            evidence_refs=[reference],
        ),
    )
    receipt = host.workspace_generate_report(ctx, ReportGenerate(report=narrative))
    report = reports.read_report(host.service, f.owner, ctx.research_id, receipt["value"]["id"])
    assert "Actual paper" in report.html and "Source author" in report.html
    assert 'data-report-target="report-source-1"' in report.html
    assert report.materials.evidence[0].reference == reference
    assert report.materials.evidence[0].tool == "literature.read"
    assert "Source-body sentinel" not in report.model_dump_json()
