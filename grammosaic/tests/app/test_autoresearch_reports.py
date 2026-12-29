"""Automatic delivery uses its own saved scope and commits no report after a stop."""

from uuid import uuid4

import pytest

from grammosaic.app import reports
from grammosaic.assistant.tasks import reviewers
from grammosaic.assistant.tools.types import Invocation
from grammosaic.errors import ConflictError
from grammosaic.research import delegations
from grammosaic.research.claims import Claim
from grammosaic.research.objects import Operation
from grammosaic.research.records import SaveResearchRecord, save
from grammosaic.research.report_content import ReportDraft
from grammosaic.storage.workspace import (
    ArtifactRow,
    ResearchRecord,
    TaskRow,
)
from tests.fixtures.assistant.actions import finish_review as finish
from tests.fixtures.autoresearch import ordinary as ordinary  # noqa: F401
from tests.fixtures.autoresearch import read_reviewed_report
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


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


def test_ordinary_research_delivers_narrative_and_completes_original_request(ordinary):
    f, service, value = ordinary
    result = generate(ordinary)
    assert result.materials.research.question == value["request"]
    assert result.materials.delegations[0].status != "completed"
    saved = service.get(f.owner, f.research["id"])["delegations"][0]
    assert saved["id"] == value["id"] and saved["request"] == value["request"]
    assert saved["status"] == "completed"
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
    from grammosaic.storage.workspace import CodeRunRow

    with service.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        delegations.put(record, {**value, "status": "waiting"})
        session.add(
            CodeRunRow(
                id="work",
                research_id=f.research["id"],
                operation_id="work",
                payload={
                    "status": "running",
                    "background": True,
                    "task_context": {"task_id": value["task_id"], "generation": 1},
                },
            )
        )
        session.commit()
    interim = generate(ordinary, complete=False)
    assert interim.materials.delegations[0].status == "waiting"
    with pytest.raises(ConflictError, match="后台代码尚未结束"):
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
    from grammosaic.research.workbench.state import CreateResearch
    from grammosaic.storage.workspace import CodeRunRow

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
    from grammosaic.storage.workspace import CodeRunRow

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
            f.owner,
            f.research["id"],
            delegation_id=value["id"],
            complete=True,
            narrative=ReportDraft.model_validate(draft.materials.narrative),
            task_context={"task_id": value["task_id"], "generation": 1},
        )
    assert reports.read_report(service, f.owner, f.research["id"], draft.id) == draft
