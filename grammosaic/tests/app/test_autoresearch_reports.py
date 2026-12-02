"""Automatic delivery uses its own saved scope and commits no report after a stop."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app import reports
from grammosaic.app.report_narrative import ReportDraft
from grammosaic.app.report_rendering import predictive_section
from grammosaic.app.storage import (
    ArtifactRow,
    MemoryRow,
    RelationshipJobRow,
    ResearchRecord,
    TaskRow,
)
from grammosaic.assistant.tasks import reviewers
from grammosaic.assistant.tools.types import Invocation
from grammosaic.errors import ConflictError
from grammosaic.research import delegations
from grammosaic.research.claims import Claim
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.objects import Operation
from grammosaic.research.records import SaveResearchRecord, save
from tests.fixtures.assistant.frozen_reviews import finish, save_plan, specification
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.autoresearch import ordinary as ordinary  # noqa: F401
from tests.fixtures.autoresearch import outstanding as outstanding  # noqa: F401
from tests.fixtures.autoresearch import read_reviewed_report
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


@pytest.mark.parametrize("kind", ["prior", "posterior"])
def test_report_predictive_check_renders_family_component(kind):
    from research_methods.models.binary.predictive_types import PredictiveReview

    review = SimpleNamespace(
        kind=kind,
        status="complete",
        value=PredictiveReview.model_construct(
            kind=kind,
            status="replicated_data_check",
            components=("fixed", "phylogeny", "space", "family"),
            language_count=2,
            draw_count=2,
            model_scope="full_model",
            groups=(),
            warnings=(),
            seed=42,
        ),
    )
    relationships = SimpleNamespace(predictive_review=lambda *_: review)
    html = predictive_section(
        relationships,
        "owner",
        "research",
        "job",
        "input",
        kind,
        run={"result_handle": "result", "content_result_id": "content"},
    )
    assert "完整模型：固定效应、谱系、空间、语系" in html
    assert ("先验预测检查" if kind == "prior" else "后验预测检查") in html


@pytest.fixture
def automatic(outstanding, monkeypatch):
    f, actions, plan, _, _ = outstanding
    with actions.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        record.payload = {**record.payload, "delegations": []}
        session.commit()
    monkeypatch.setattr(actions.runtime, "submit", lambda *args: None)
    research = actions.research
    response = f.a.post(
        f"/api/researches/{f.research['id']}/delegations",
        json=op(
            targets=[{"kind": "plan", "id": plan["id"]}],
            request="Explain this selected relationship.",
        ),
    )
    assert response.status_code == 200, response.text
    value = next(d for d in response.json()["delegations"] if d["deliverable"] == "research")
    with research.database.session() as session:
        task = session.get(TaskRow, value["task_id"])
        task.status = "running"
        from grammosaic.research.autoresearch import plan_saved

        plan_saved(
            session.get(ResearchRecord, f.research["id"]),
            session.get(TaskRow, value["task_id"]),
            plan,
        )
        value = next(
            d
            for d in session.get(ResearchRecord, f.research["id"]).payload["delegations"]
            if d["id"] == value["id"]
        )
        record = session.get(ResearchRecord, f.research["id"])
        research.replace_plan(
            record, {**deepcopy(plan), "id": "unrelated-plan", "title": "Unrelated"}
        )
        for revision, (identity, source_task, content) in enumerate(
            (
                ("own-note", task.id, "This delegation's interpretation"),
                ("other-note", None, "Unrelated interpretation"),
            ),
            start=1,
        ):
            session.add(
                MemoryRow(
                    id=identity,
                    research_id=record.id,
                    revision=revision,
                    payload=MemoryEntry(
                        id=identity,
                        kind="researcher_note",
                        source_task=source_task,
                        text=content,
                        content=content,
                    ).model_dump(mode="json"),
                )
            )
        session.commit()
    return f, research, value


def generate(automatic, *, complete=True):
    f, service, value = automatic
    closure = None
    if complete:
        from grammosaic.research.autoresearch import check_background_finished

        with service.database.session() as session:
            record = service.owned(session, f.owner, f.research["id"])
            check_background_finished(
                record, next(d for d in record.payload["delegations"] if d["id"] == value["id"])
            )
        closure = save(
            service,
            f.owner,
            f.research["id"],
            SaveResearchRecord(
                **op(
                    record_type="reason",
                    title="Synthetic closure",
                    summary="Only partial evidence is available.",
                    content="No fitted relationship is available; saved checks bound this answer.",
                    basis="inference",
                    closure_review={
                        "outcome": "evidence_limited",
                        "answer": "No fitted relationship is available.",
                        "stop_reason": "The available synthetic evidence is limited.",
                        "remaining_uncertainties": ["No population association is established."],
                    },
                )
            ),
            task_context={"task_id": value["task_id"], "generation": 1},
        )
        runtime = service.actions.runtime
        ctx = Invocation(
            f.owner,
            f.research["id"],
            service.get(f.owner, f.research["id"]),
            task_id=value["task_id"],
            task_generation=1,
        )
        for child in reviewers.refresh(runtime, ctx):
            if child.get("id") and child["status"] in {"queued", "running"}:
                finish(runtime, child)
    draft = reports.generate_report(
        service,
        service.relationships,
        f.owner,
        f.research["id"],
        delegation_id=value["id"],
        complete=False,
        closure_record_id=closure.id if closure else None,
        narrative=ReportDraft(
            title="Partial research answer",
            answer=Claim(
                text="No fitted relationship is available.",
                basis="inference",
                evidence_refs=[],
                qualification="No calculation has completed.",
            ),
        ),
        task_context={"task_id": value["task_id"], "generation": 1},
    )
    if not complete:
        return draft
    for child in reviewers.refresh(runtime, ctx):
        if child.get("id") and child["status"] in {"queued", "running"}:
            finish(runtime, child)
    report_reviewers = []
    with service.database.session() as session:
        for child in reviewers.refresh(runtime, ctx):
            nodes = (
                session.get(TaskRow, child["id"]).payload.get("worker", {}).get("review") or {}
            ).get("nodes", {})
            for key in nodes:
                if not key.startswith("report:"):
                    continue
                report_id = key.removeprefix("report:")
                report_reviewers.append(child)
                session.add(
                    ArtifactRow(
                        task_id=child["id"],
                        ref="report-body-" + uuid4().hex,
                        payload={
                            "tool": "workspace.report.read",
                            "status": "ok",
                            "input": {"report_id": report_id, "reading": "body"},
                            "data": {
                                "html": reports.read_report_preview(
                                    service,
                                    f.owner,
                                    f.research["id"],
                                    report_id,
                                    include_drafts=True,
                                ).html
                            },
                        },
                    )
                )
        session.commit()
    read_reviewed_report(runtime, ctx, draft.id, report_reviewers)
    final = reports.generate_report(
        service,
        service.relationships,
        f.owner,
        f.research["id"],
        delegation_id=value["id"],
        report_id=draft.id,
        complete=True,
        closure_record_id=closure.id,
        task_context={"task_id": value["task_id"], "generation": 1},
    )
    assert final.id == draft.id
    assert final.html == draft.html
    again = reports.generate_report(
        service,
        service.relationships,
        f.owner,
        f.research["id"],
        delegation_id=value["id"],
        report_id=draft.id,
        complete=True,
        closure_record_id=closure.id,
        task_context={"task_id": value["task_id"], "generation": 1},
    )
    assert again == final
    return final


def test_report_uses_only_delegated_plans_materials_goal_and_records(automatic):
    f, service, value = automatic
    result = generate(automatic)
    assert result.materials.research.question == value["request"]
    assert [p.id for p in result.materials.plans] == [
        t["id"] for t in value["targets"] if t["kind"] == "plan"
    ]
    assert [m.model_dump(mode="json") for m in result.materials.research.bag] == (
        value["plan"]["variables"]
    )
    assert [record.id for record in result.materials.records if record.closure_review is None] == [
        "own-note"
    ]
    assert "Unrelated" not in result.html
    assert "部分进度报告" in result.html  # No fit was fabricated to complete the report.
    assert result.materials.delegations[0].status != "completed"
    assert result.materials.delegations[0].status != "completed"
    saved = service.get(f.owner, f.research["id"])
    work = next(d for d in saved["delegations"] if d["id"] == value["id"])
    assert work["status"] == "completed"
    assert work["status"] == "completed"
    assert reports.read_report(service, f.owner, f.research["id"], result.id) == result


def test_stop_during_report_read_does_not_save_or_complete_late_delivery(automatic, monkeypatch):
    f, service, value = automatic
    original = reports.render_report

    def render_then_stop(*args, **kwargs):
        result = original(*args, **kwargs)
        delegations.control(service, f.owner, f.research["id"], value["id"], Operation(**op()))
        return result

    monkeypatch.setattr(reports, "render_report", render_then_stop)
    with pytest.raises(ConflictError, match="停止"):
        generate(automatic)
    assert reports.list_reports(service, f.owner, f.research["id"]) == []
    work = next(
        d for d in service.get(f.owner, f.research["id"])["delegations"] if d["id"] == value["id"]
    )
    assert work["status"] == "stopped"
    assert work["status"] != "completed"


def test_pending_calculation_cannot_be_hidden_by_report_completion(automatic):
    f, service, value = automatic
    with service.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        delegations.put(
            record,
            {
                **value,
                "status": "waiting",
                "waiting": {"kind": "run", "id": "running", "generation": 1},
            },
        )
        session.commit()
    with pytest.raises(ConflictError, match="后台分析尚未结束"):
        generate(automatic)
    assert reports.list_reports(service, f.owner, f.research["id"]) == []


@pytest.mark.parametrize("status", ["succeeded", "failed", "interrupted"])
def test_terminal_worker_does_not_require_background_callback_to_deliver(automatic, status):
    f, service, value = automatic
    worker_plan = save_plan(f, specification())
    with service.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        session.add(
            RelationshipJobRow(
                id="finished-before-callback",
                research_id=record.id,
                plan_id=worker_plan["id"],
                kind="run",
                status=status,
                generation=1,
                payload={},
                binding={"delegation_id": value["id"]},
            )
        )
        delegations.put(
            record,
            {
                **value,
                "status": "waiting",
                "waiting": {"kind": "run", "id": "finished-before-callback", "generation": 1},
            },
        )
        session.commit()
    report = generate(automatic)
    assert report.materials.delegations[0].status != "completed"
    saved = service.get(f.owner, f.research["id"])["delegations"][0]
    assert saved["status"] == "completed" and saved["waiting"] is None


@pytest.mark.parametrize("boundary", ["running", "foreign", "generation", "sibling"])
def test_report_checks_authoritative_work_and_waiting_ownership(automatic, boundary):
    f, service, value = automatic
    worker_plan = save_plan(f, specification())
    with service.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        session.add(
            RelationshipJobRow(
                id="unresolved",
                research_id=record.id,
                plan_id=worker_plan["id"],
                kind="run",
                status="running" if boundary == "running" else "succeeded",
                generation=2 if boundary == "generation" else 1,
                payload={},
                binding={"delegation_id": "other" if boundary == "foreign" else value["id"]},
            )
        )
        if boundary == "sibling":
            session.add(
                RelationshipJobRow(
                    id="still-running",
                    research_id=record.id,
                    plan_id=worker_plan["id"],
                    kind="run",
                    status="running",
                    generation=1,
                    payload={},
                    binding={"delegation_id": value["id"]},
                )
            )
        # A live job must block even if no waiting pointer was retained.
        if boundary != "running":
            delegations.put(
                record,
                {
                    **value,
                    "waiting": {"kind": "run", "id": "unresolved", "generation": 1},
                },
            )
        session.commit()
    with pytest.raises(ConflictError, match="后台分析尚未结束"):
        generate(automatic)
    assert reports.list_reports(service, f.owner, f.research["id"]) == []


def test_ordinary_planless_research_delivers_narrative_and_completes_original_request(ordinary):
    f, service, value = ordinary
    result = generate(ordinary)
    assert result.materials.research.question == value["request"]
    assert result.materials.plans == []
    assert result.materials.analyses == []
    assert result.materials.delegations[0].status != "completed"
    assert result.materials.delegations[0].deliverable == "research"
    saved = service.get(f.owner, f.research["id"])["delegations"][0]
    assert saved["id"] == value["id"] and saved["request"] == value["request"]
    assert saved["status"] == "completed" and saved["deliverable"] == "research"
    assert reports.read_report(service, f.owner, f.research["id"], result.id) == result


def test_ordinary_report_rejects_stop_during_render(ordinary, monkeypatch):
    f, service, value = ordinary
    original = reports.render_report

    def render_then_stop(*args, **kwargs):
        report = original(*args, **kwargs)
        delegations.control(service, f.owner, f.research["id"], value["id"], Operation(**op()))
        return report

    monkeypatch.setattr(reports, "render_report", render_then_stop)
    with pytest.raises(ConflictError, match="停止"):
        generate(ordinary)
    assert reports.list_reports(service, f.owner, f.research["id"]) == []


def test_ordinary_pending_calculation_blocks_report(ordinary):
    f, service, value = ordinary
    with service.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        delegations.put(
            record,
            {
                **value,
                "status": "waiting",
                "waiting": {
                    "kind": "run",
                    "id": "pending",
                    "generation": 1,
                },
            },
        )
        session.commit()
    with pytest.raises(ConflictError, match="后台分析尚未结束"):
        generate(ordinary)
    assert reports.list_reports(service, f.owner, f.research["id"]) == []


def test_ordinary_report_collects_used_plans_without_a_fixed_material_scope(automatic):
    from grammosaic.research.autoresearch import plan_saved

    f, service, value = automatic
    ordinary = {**value, "deliverable": "research", "targets": []}
    with service.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        delegations.put(record, ordinary)
        task = session.get(TaskRow, value["task_id"])
        plan_saved(record, task, value["plan"])
        session.commit()
    result = generate((f, service, ordinary))
    assert [plan.id for plan in result.materials.plans] == [value["plan"]["id"]]
    assert "Unrelated" not in result.html
    assert [entry.id for entry in result.materials.records if entry.closure_review is None] == [
        "own-note"
    ]
    assert result.materials.delegations[0].deliverable == "research"
    assert result.materials.delegations[0].status != "completed"


def test_authored_interim_report_saves_without_completing_delegation(ordinary):
    f, service, value = ordinary
    interim = generate(ordinary, complete=False)
    current = service.get(f.owner, f.research["id"])
    delegation = next(d for d in current["delegations"] if d["id"] == value["id"])
    assert delegation["status"] in {"active", "delivering", "waiting"}
    assert interim.materials.delegations[0].status != "completed"
    assert reports.read_report(service, f.owner, f.research["id"], interim.id) == interim
    final = generate(ordinary, complete=True)
    assert final.id != interim.id
    current = service.get(f.owner, f.research["id"])
    assert (
        next(d for d in current["delegations"] if d["id"] == value["id"])["status"] == "completed"
    )
    assert len(reports.list_reports(service, f.owner, f.research["id"])) == 2


def test_interim_report_preserves_unfinished_background_work(ordinary):
    f, service, value = ordinary
    with service.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        delegations.put(
            record,
            {
                **value,
                "status": "waiting",
                "waiting": {"kind": "run", "id": "running", "generation": 1},
            },
        )
        session.commit()
    interim = generate(ordinary, complete=False)
    assert interim.materials.delegations[0].status == "waiting"
    with pytest.raises(ConflictError, match="后台分析尚未结束"):
        generate(ordinary, complete=True)
    assert len(reports.list_reports(service, f.owner, f.research["id"])) == 1


@pytest.mark.parametrize(
    "status,scope,blocks",
    [
        ("running", "current", True),
        ("queued", "earlier_task", True),
        ("running", "other_delegation", False),
        ("queued", "other_research", False),
        ("running", "stale_generation", False),
        ("running", "no_delegation", False),
        ("succeeded", "current", False),
    ],
)
def test_final_report_waits_only_for_current_delegation_background_code(
    ordinary, status, scope, blocks
):
    from grammosaic.app.research.contracts import CreateResearch
    from grammosaic.app.storage import CodeRunRow

    f, service, value = ordinary
    research_id = f.research["id"]
    task_id, generation = value["task_id"], 1
    with service.database.session() as session:
        if scope in {"earlier_task", "other_delegation", "no_delegation"}:
            task_id = "synthetic-code-origin"
            session.add(
                TaskRow(
                    id=task_id,
                    research_id=research_id,
                    kind="assistant",
                    status="succeeded",
                    version=1,
                    generation=1,
                    payload={
                        "delegation_id": value["id"]
                        if scope == "earlier_task"
                        else "other"
                        if scope == "other_delegation"
                        else None
                    },
                )
            )
            session.commit()
    if scope == "other_research":
        other = service.command(f.owner, "create", CreateResearch(**op()))
        research_id = other["id"]
    if scope == "stale_generation":
        generation += 1
    with service.database.session() as session:
        session.add(
            CodeRunRow(
                id="synthetic-pending-code",
                research_id=research_id,
                operation_id="synthetic-pending-code",
                payload={
                    "status": status,
                    "background": True,
                    "task_context": {"task_id": task_id, "generation": generation},
                },
            )
        )
        session.commit()
    interim = generate(ordinary, complete=False)
    assert interim.id
    if blocks:
        with pytest.raises(ConflictError, match="后台代码尚未结束"):
            generate(ordinary, complete=True)
        assert len(reports.list_reports(service, f.owner, f.research["id"])) == 1
        current = service.get(f.owner, f.research["id"])
        assert (
            next(d for d in current["delegations"] if d["id"] == value["id"])["status"]
            != "completed"
        )
    else:
        assert generate(ordinary, complete=True).id != interim.id


def test_background_code_started_during_render_blocks_final_storage(ordinary, monkeypatch):
    from grammosaic.app.storage import CodeRunRow

    f, service, value = ordinary
    original = reports.render_report

    def render_with_new_work(*args, **kwargs):
        report = original(*args, **kwargs)
        with service.database.session() as session:
            session.add(
                CodeRunRow(
                    id="late-background-code",
                    research_id=f.research["id"],
                    operation_id="late-background-code",
                    payload={
                        "status": "queued",
                        "background": True,
                        "task_context": {"task_id": value["task_id"], "generation": 1},
                    },
                )
            )
            session.commit()
        return report

    monkeypatch.setattr(reports, "render_report", render_with_new_work)
    with pytest.raises(ConflictError, match="后台代码尚未结束"):
        generate(ordinary, complete=True)
    assert len(reports.list_reports(service, f.owner, f.research["id"])) == 1


def test_final_delivery_requires_saved_report_instead_of_new_prose(ordinary):
    f, service, value = ordinary
    draft = generate(ordinary, complete=False)
    with pytest.raises(ConflictError, match="Save the authored report"):
        reports.generate_report(
            service,
            service.relationships,
            f.owner,
            f.research["id"],
            delegation_id=value["id"],
            complete=True,
            narrative=ReportDraft.model_validate(draft.materials.narrative),
            task_context={"task_id": value["task_id"], "generation": 1},
        )
    assert reports.read_report(service, f.owner, f.research["id"], draft.id) == draft
