"""Saved report and reduction attachments reach actual task/model evidence."""

from types import SimpleNamespace

import pytest

from grammosaic.app.research.discussion_contracts import (
    ReductionReference,
    ReportReference,
)
from grammosaic.app.research.discussions import freeze_reference
from grammosaic.app.storage import ReductionRow, ReportRow
from grammosaic.assistant.tasks.actions import read_discussion
from grammosaic.assistant.tasks.context import worker_context
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.tools.types import Invocation
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.errors import ConflictError, NotFoundError
from tests.fixtures.transforms import product
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def saved_reduction():
    return dict(
        id="saved-pca",
        request=dict(input_variable_ids=["x", "z"], method=dict(kind="reduction", algorithm="pca")),
        read_assets_id="original-assets",
        input_definitions=[product().definition.model_dump(mode="json")],
        source_variable_ids=["x", "z"],
        fixed_parameters={"center": [12, 34]},
        estimation_members=["original-society"],
        counts={"usable": 1},
        components=[
            dict(
                index=1,
                name="PC1",
                eigenvalue=1,
                explained_ratio=1,
                cumulative_ratio=1,
                coefficients=[],
            )
        ],
        scores=[dict(object_key="original-society", values=[3], status="defined", reason=None)],
        observations=[],
        operation_chain=[],
    )


def test_saved_objects_start_task_and_expose_original_evidence(clients):
    a, b, config = clients
    service = a.app.state.research
    # HTTP creates the research under the real isolated authenticated account.
    response = a.post("/api/researches", json=op(title="Original study"))
    assert response.status_code == 200, response.text
    research = response.json()
    with service.database.session() as session:
        from grammosaic.app.storage import ResearchRecord

        owner = session.get(ResearchRecord, research["id"]).owner_id
        report = dict(
            id="saved-report",
            research_id=research["id"],
            publication="published",
            final_review_limitations=[],
            title="Original title",
            created_at="original-time",
            html="<h1>Original conclusion</h1>",
            materials=dict(
                research=dict(
                    id=research["id"],
                    title="Original title",
                    question="Original question",
                    notes="",
                    version=1,
                    bag=[],
                ),
                records=[],
                delegations=[],
            ),
        )
        session.add(ReportRow(id=report["id"], research_id=research["id"], payload=report))
        reduction = saved_reduction()
        session.add(ReductionRow(id=reduction["id"], research_id=research["id"], payload=reduction))
        session.commit()
    store = TaskStore(service, config)
    task = store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            **op(
                expected_version=research["version"],
                question="Explain original objects",
                references=[
                    dict(kind="report", report_id="saved-report"),
                    dict(kind="reduction", calculation_id="saved-pca", component_index=1),
                ],
            )
        ),
    )
    row = store.get(owner, research["id"], task["id"])
    refs = row["references"]
    from grammosaic.app.report_contracts import ReportDiscussion

    assert refs[0]["value"] == ReportDiscussion.model_validate(
        {
            **{key: value for key, value in report.items() if key != "materials"},
            "narrative": None,
            "results": [],
            "records": [],
        }
    ).model_dump(mode="json")
    assert "materials" not in refs[0]["value"]
    assert "html" not in refs[0]["value"]
    from grammosaic.data.exploration.types import ReductionFit

    assert refs[1]["value"] == ReductionFit.model_validate(reduction).model_dump(mode="json")
    ctx = Invocation(owner, research["id"], row["input"], references=refs, task_id=task["id"])
    reads = read_discussion(None, ctx)
    frame = worker_context(ctx, row, "Explain original objects", None, {}, reads)
    assert all("value" not in ref for ref in frame["references"])
    assert len(reads) == 2 and all(r["tool"] == "workspace.reference" for r in reads)
    report_read, reduction_read = reads
    overview = compact(report_read)["data"]["value"]["value"]
    from grammosaic.research.evidence_readings import resolve

    original_read = overview["original_html"]
    assert original_read == {
        "tool": "workspace.report.read",
        "arguments": {"report_id": report["id"], "reading": "html"},
    }
    from grammosaic.assistant.tools.handlers.workspace import ReportRead, WorkspaceTools

    full = WorkspaceTools.workspace_report_read(
        SimpleNamespace(service=service), ctx, ReportRead(**original_read["arguments"])
    )
    assert full["value"]["html"] == report["html"]
    full_receipt = {"tool": "workspace.report.read", "input": {}, "status": "ok",
                    "result_ref": "result:full-report", "data": full}
    ctx.results[full_receipt["result_ref"]] = full_receipt
    detail = compact(full_receipt)["data"]["value"]["original_html"]
    assert resolve(ctx.results, detail["arguments"]["result_ref"]) == report["html"]
    wrapped = {
        **full_receipt,
        "tool": "evidence.result",
        "input": {"result_ref": full_receipt["result_ref"]},
        "result_ref": "result:wrapped-report",
        "data": {"value": full_receipt},
    }
    assert compact(wrapped)["data"]["value"] == compact(full_receipt)
    with service.database.session() as session:
        from grammosaic.app.storage import EventRow, TaskRow

        saved = session.get(TaskRow, task["id"])
        assert "html" not in saved.payload["references"][0]["value"]
        assert "html" not in saved.payload["session_context"]["references"][0]["value"]
        message = session.get(EventRow, saved.payload["user_message_event_id"])
        assert "html" not in message.payload["data"]["references"][0]["value"]
        assert session.get(ReportRow, report["id"]).payload == report
    projection = compact(reduction_read)
    assert "scores" not in projection["data"]["value"]["value"]
    assert (
        resolve(ctx.results, projection["detail_reads"]["scores"]["arguments"]["result_ref"])
        == reduction["scores"]
    )
    with pytest.raises(ConflictError):
        freeze_reference(
            service,
            owner,
            research["id"],
            ReductionReference(calculation_id="saved-pca", component_index=2),
        )
    other = b.post("/api/researches", json=op(title="Other study")).json()
    with service.database.session() as session:
        other_owner = session.get(ResearchRecord, other["id"]).owner_id
    for reference in (
        ReportReference(report_id="saved-report"),
        ReductionReference(calculation_id="saved-pca"),
    ):
        with pytest.raises(NotFoundError):
            freeze_reference(service, other_owner, research["id"], reference)
        with pytest.raises(NotFoundError):
            freeze_reference(service, other_owner, other["id"], reference)


def test_report_writing_projection_keeps_body_and_detail_entry_points():

    original = {
        "id": "report",
        "html": "<p>original</p>",
        "narrative": {"summary": "Actual saved answer"},
        "records": [
            {
                "id": "current",
                "status": "needs_review",
                "content": "Full argument",
                "text": "Full argument",
                "summary": "Limited association",
                "qualification": "No causal inference",
                "limitations": ["Sparse support"],
                "reconsider_when": "New measurements arrive",
                "concern": {"question": "Definition fit?", "status": "open"},
            },
            {
                "id": "superseded",
                "status": "superseded",
                "content": "Old claim",
                "text": "Old claim",
                "summary": "Old claim",
                "qualification": "Old limits",
            },
        ],
    }
    receipt = {
        "tool": "workspace.report.read",
        "result_ref": "result:report",
        "data": {"value": original},
        "status": "ok",
    }
    projected = compact(receipt)["data"]["value"]
    assert projected["body"] == "original"
    assert not {"records", "narrative"}.intersection(projected)
    assert projected["details_read"]["arguments"] == {"report_id": "report", "reading": "details"}
    assert projected["draft_read"]["arguments"] == {"report_id": "report", "reading": "draft"}
    assert original["records"][1]["content"] == "Old claim"
