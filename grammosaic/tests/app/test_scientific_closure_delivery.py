"""Final delivery rechecks actual scientific basis after rendering, without calculations."""

# ruff: noqa: F401,F811
from copy import deepcopy

import pytest

from grammosaic.app import reports
from grammosaic.assistant.tasks import reviewers
from grammosaic.assistant.tools.types import Invocation
from grammosaic.errors import InvalidInputError
from grammosaic.research.claims import Claim
from grammosaic.research.memory_contracts import ClosureReview, MemoryEntry
from grammosaic.research.report_content import ReportDraft
from grammosaic.storage.workspace import MemoryRow, ResearchRecord
from tests.fixtures.assistant.actions import finish_review as finish
from tests.fixtures.autoresearch import ordinary, read_reviewed_report
from tests.fixtures.workspace import clients

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


@pytest.fixture
def delivery(ordinary):
    f, service, delegation = ordinary
    runtime = service.actions.runtime
    ctx = Invocation(
        f.owner,
        f.research["id"],
        service.get(f.owner, f.research["id"]),
        task_id=delegation["task_id"],
        task_generation=1,
    )
    with service.database.session() as session:
        for revision, entry in enumerate(
            (
                MemoryEntry(
                    id="support",
                    kind="evidence",
                    record_type="finding",
                    source_task=ctx.task_id,
                    text="Synthetic source observation",
                    content="Synthetic source observation",
                    basis="source",
                ),
                MemoryEntry(
                    id="closure",
                    kind="evidence",
                    record_type="finding",
                    source_task=ctx.task_id,
                    text="Limited source-based answer",
                    content="Limited source-based answer",
                    basis="inference",
                    related_record_ids=["support"],
                    closure_review=ClosureReview(
                        outcome="evidence_limited",
                        answer="Only the source definition is known.",
                        stop_reason="No outcome data available.",
                        remaining_uncertainties=["Population association is unknown."],
                    ),
                ),
            ),
            start=1,
        ):
            session.add(
                MemoryRow(
                    id=entry.id,
                    research_id=ctx.research_id,
                    revision=revision,
                    payload=entry.model_dump(mode="json"),
                )
            )
        session.commit()
    child = reviewers.refresh(runtime, ctx)[0]
    finish(runtime, child)
    return f, service, delegation


def generate(delivery, complete=False):
    f, service, delegation = delivery
    return reports.generate_report(
        service,
        f.owner,
        f.research["id"],
        delegation_id=delegation["id"],
        complete=complete,
        closure_record_id="closure",
        task_context={"task_id": delegation["task_id"], "generation": 1},
        narrative=ReportDraft(
            title="Source-based answer",
            answer=Claim(
                text="Only the source definition is known.",
                basis="inference",
                evidence_refs=[],
                qualification="Population association is unknown.",
            ),
        ),
    )


def read_for_delivery(delivery, report):
    from grammosaic.assistant.tasks.execution import DurableTools

    f, service, delegation = delivery
    runtime = service.actions.runtime
    ctx = Invocation(
        f.owner,
        f.research["id"],
        service.get(f.owner, f.research["id"]),
        task_id=delegation["task_id"],
        task_generation=1,
    )
    children = reviewers.refresh(runtime, ctx)
    for child in children:
        if child.get("id") and child["status"] in {"queued", "running"}:
            tools = DurableTools(runtime, child, child["generation"], lambda *_: None)
            review_ctx = tools.begin(f.owner, f.research["id"])
            review_ctx.task_id, review_ctx.task_generation = child["id"], child["generation"]
            assert (
                tools.call(review_ctx, "workspace.report.read", {"report_id": report.id}).status
                == "ok"
            )
            finish(runtime, child)
    read_reviewed_report(runtime, ctx, report.id, [child for child in children if child.get("id")])


def publish(delivery, report):
    f, service, delegation = delivery
    return reports.generate_report(
        service,
        f.owner,
        f.research["id"],
        complete=True,
        report_id=report.id,
        delegation_id=delegation["id"],
        task_context={"task_id": delegation["task_id"], "generation": 1},
        closure_record_id="closure",
    )


def finalize(delivery, report):
    read_for_delivery(delivery, report)
    return publish(delivery, report)


def test_simultaneous_final_deliveries_publish_once(delivery, clients, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from grammosaic.research import autoresearch

    f, _, delegation = delivery
    report = generate(delivery)
    read_for_delivery(delivery, report)

    completions = []
    original_finalize = autoresearch.finalize

    def count_completion(record, task, **kwargs):
        original_finalize(record, task, **kwargs)
        completions.append(task.id)

    monkeypatch.setattr(autoresearch, "finalize", count_completion)
    ready = Barrier(2)

    def deliver():
        ready.wait(timeout=10)
        return publish(delivery, report)

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(deliver) for _ in range(2)]
        for future in pending:
            published = future.result(timeout=30)
            assert published.id == report.id
            assert published.publication == "published"
            assert published.html == report.html

    assert completions == [delegation["task_id"]]
    response = clients[0].get(f"/api/researches/{f.research['id']}/delivery")
    assert response.status_code == 200
    assert response.json()["report_id"] == report.id


def test_final_report_is_visible_without_an_assistant_tool_receipt(delivery, clients):
    f, _, delegation = delivery
    interim = generate(delivery, complete=False)
    report = generate(delivery)
    original_html = report.html
    report = finalize(delivery, report)
    assert report.html == original_html
    client, _, _ = clients
    response = client.get(f"/api/researches/{f.research['id']}/delivery")
    assert response.status_code == 200
    assert response.json()["report_id"] == report.id != interim.id
    assert response.json()["delegation_id"] == delegation["id"]


def test_publishing_a_report_cannot_end_a_different_agreement(delivery, clients):
    from grammosaic.research.delegations import find, put

    f, service, delegation = delivery
    report = generate(delivery)
    read_for_delivery(delivery, report)
    with service.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        put(record, {**find(record, delegation["id"]), "requested_outputs": []})
        session.commit()
    with pytest.raises(InvalidInputError, match="does not request a formal report"):
        publish(delivery, report)
    assert clients[0].get(f"/api/researches/{f.research['id']}/delivery").json() is None


def test_report_and_delivered_table_share_the_original_among_diagnostic_tables(delivery, clients):
    from grammosaic.research.delegations import find, put
    from grammosaic.storage.workspace import CodeRunRow

    f, service, delegation = delivery
    task_id = delegation["task_id"]
    research_id = f.research["id"]
    with service.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        put(record, {**find(record, delegation["id"]), "requested_outputs": ["table", "report"]})
        session.add(CodeRunRow(
            id="run", research_id=research_id, operation_id="run",
            payload={
                "status": "succeeded",
                "task_context": {"task_id": task_id, "generation": 1},
                "artifacts": [
                    {"name": name, "media_type": "text/csv", "size": 20}
                    for name in ("diagnostic.csv", "main.csv", "other.csv")
                ],
            },
        ))
        session.commit()
    assert service.actions.runtime.store.write(task_id, 1, "progress", {
        "text": "[查看两个分母](T2)", "disposition": "continue",
        "reply_links": {"T2": {"kind": "evidence", "id": "source", "location": {
            "kind": "code", "id": "run", "artifact_name": "main.csv",
        }}},
    })
    url = f"/api/researches/{research_id}/delivery"
    assert clients[0].get(url).json() is None
    report = finalize(delivery, generate(delivery))
    response = clients[0].get(url).json()
    assert response["report_id"] == report.id
    assert [item["target"]["artifact_name"] for item in response["artifacts"]] == ["main.csv"]


@pytest.mark.parametrize("change", ["support", "guidance", "unrelated"])
def test_report_render_rechecks_related_basis_but_ignores_unrelated_notes(
    delivery, monkeypatch, change
):
    f, service, _ = delivery
    original = reports.render_report

    def render_then_change(*args, **kwargs):
        result = original(*args, **kwargs)
        with service.database.session() as session:
            if change == "support":
                row = session.get(MemoryRow, "support")
                row.payload = {**row.payload, "content": "The source definition was corrected."}
            elif change == "guidance":
                row = session.get(ResearchRecord, f.research["id"])
                row.payload = {
                    **row.payload,
                    "requirements": [
                        {
                            "id": "new-guidance",
                            "origin": {"actor": "user"},
                            "text": "Interpret only explicit constructions.",
                            "status": "active",
                            "version": 1,
                            "targets": [],
                        }
                    ],
                }
            else:
                session.add(
                    MemoryRow(
                        id="unrelated",
                        research_id=f.research["id"],
                        revision=3,
                        payload=MemoryEntry(
                            id="unrelated", kind="researcher_note", text="An unrelated future topic"
                        ).model_dump(mode="json"),
                    )
                )
            session.commit()
        return result

    monkeypatch.setattr(reports, "render_report", render_then_change)
    if change == "unrelated":
        assert generate(delivery).id
    else:
        with pytest.raises(InvalidInputError, match="basis changed"):
            generate(delivery)
        assert reports.list_reports(service, f.owner, f.research["id"]) == []


def test_report_keeps_review_failure_visible_after_actual_treatment(delivery):
    from uuid import uuid4

    from grammosaic.assistant.tools.handlers.workers import ReviewResolve
    from grammosaic.assistant.tools.types import ToolFailure
    from grammosaic.storage.workspace import TaskRow

    f, service, delegation = delivery
    runtime = service.actions.runtime
    ctx = Invocation(
        f.owner,
        f.research["id"],
        service.get(f.owner, f.research["id"]),
        task_id=delegation["task_id"],
        task_generation=1,
    )
    review = reviewers.reviews(runtime, ctx)[0]
    with service.database.session() as session:
        task = session.get(TaskRow, review["id"])
        task.status = "failed"
        entry = MemoryEntry(
            id="failure-treatment",
            kind="evidence",
            record_type="reason",
            source_task=ctx.task_id,
            text="The reviewer failed; saved source checks still support only a definition.",
            content="The reviewer failed; saved source checks still support only a definition.",
            qualification="Independent review is unfinished.",
        )
        session.add(
            MemoryRow(
                id=entry.id,
                research_id=ctx.research_id,
                revision=3,
                payload=entry.model_dump(mode="json"),
            )
        )
        session.commit()
    interim = generate(delivery, complete=False)
    assert reports.read_report(service, f.owner, f.research["id"], interim.id).id == interim.id
    with pytest.raises(ToolFailure, match="recorded treatment"):
        finalize(delivery, interim)
    reviewers.resolve(
        runtime,
        ctx,
        ReviewResolve(
            operation_id=uuid4().hex,
            worker_id=review["id"],
            record_ids=["failure-treatment"],
            responses=[],
            summary="Independent review failed; the answer remains source-definition only.",
        ),
    )
    report = finalize(delivery, generate(delivery))
    assert report.final_review_limitations
    assert any("独立审阅未完成" in warning for warning in report.final_review_limitations)
    assert "审阅通过" not in report.html
