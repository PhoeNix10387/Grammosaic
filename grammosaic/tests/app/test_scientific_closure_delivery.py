"""Final delivery rechecks actual scientific basis after rendering, without calculations."""

# ruff: noqa: F401,F811
import pytest

from grammosaic.app import reports
from grammosaic.assistant.tools.types import Invocation
from grammosaic.errors import InvalidInputError
from grammosaic.research.claims import Claim
from grammosaic.research.memory_contracts import ClosureReview, MemoryEntry
from grammosaic.research.report_content import ReportDraft
from grammosaic.storage.workspace import MemoryRow, ResearchRecord
from tests.fixtures.autoresearch import ordinary, read_authored_report
from tests.fixtures.workspace import clients


@pytest.fixture
def delivery(ordinary):
    f, service, delegation = ordinary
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
            blocks=[
                {
                    "kind": "paragraph",
                    "claims": [
                        Claim(
                            text="Only the source definition is known.",
                            basis="inference",
                            evidence_refs=[],
                            qualification="Population association is unknown.",
                        )
                    ],
                }
            ],
        ),
    )


def read_for_delivery(delivery, report, *, reading="body"):
    f, service, delegation = delivery
    ctx = Invocation(
        f.owner,
        f.research["id"],
        service.get(f.owner, f.research["id"]),
        task_id=delegation["task_id"],
        task_generation=1,
    )
    read_authored_report(service.actions.runtime, ctx, report.id, reading=reading)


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


def test_only_exact_live_handover_can_be_acknowledged_again(delivery):
    from grammosaic.errors import InvalidAuthorizationError, StaleVersionError
    from grammosaic.research.mandates import performing
    from grammosaic.storage.workspace import TaskRow

    f, service, delegation = delivery
    earlier = generate(delivery)
    report = finalize(delivery, generate(delivery))
    with performing(delegation["task_id"], 1, {"report"}):
        assert publish(delivery, report).edition == report.edition
        with pytest.raises(StaleVersionError):
            publish(delivery, earlier)
        with pytest.raises(StaleVersionError):
            publish((f, service, {**delegation, "id": "different"}), report)

    with service.database.session() as session:
        task = session.get(TaskRow, delegation["task_id"])
        task.payload = {**task.payload, "withdrawn": True}
        session.commit()
    with pytest.raises(InvalidAuthorizationError):
        publish(delivery, report)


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


@pytest.mark.parametrize("reading", ["draft", "figures", "revision"])
def test_non_body_read_cannot_authorize_publication(delivery, reading):
    from grammosaic.assistant.tools.types import ToolFailure

    draft = generate(delivery)
    read_for_delivery(delivery, draft, reading=reading)
    with pytest.raises(ToolFailure, match="rendered body"):
        publish(delivery, draft)
    assert finalize(delivery, draft).id == draft.id


def test_prior_report_read_does_not_authorize_a_new_edition(delivery):
    from grammosaic.assistant.tools.types import ToolFailure

    prior = generate(delivery)
    read_for_delivery(delivery, prior)
    current = generate(delivery)
    assert prior.id != current.id
    with pytest.raises(ToolFailure, match="rendered body"):
        publish(delivery, current)
    assert finalize(delivery, current).html == current.html


def test_corrected_source_invalidates_a_checked_draft(delivery):
    _, service, _ = delivery
    draft = generate(delivery)
    read_for_delivery(delivery, draft)
    with service.database.session() as session:
        support = session.get(MemoryRow, "support")
        support.payload = {**support.payload, "content": "The example was misclassified."}
        session.commit()
    with pytest.raises(InvalidInputError, match="basis changed"):
        publish(delivery, draft)


def test_checked_draft_cannot_be_published_for_another_mandate(delivery):
    from grammosaic.storage.workspace import ReportRow

    _, service, _ = delivery
    draft = generate(delivery)
    read_for_delivery(delivery, draft)
    with service.database.session() as session:
        row = session.get(ReportRow, draft.id)
        row.payload = {**row.payload, "authored_for_delegation_id": "another-mandate"}
        session.commit()
    with pytest.raises(InvalidInputError, match="saved for this mandate"):
        publish(delivery, draft)
