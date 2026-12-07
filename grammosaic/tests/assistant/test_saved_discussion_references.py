"""Saved report, comparison and reduction attachments reach actual task/model evidence."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from grammosaic.app.research.discussion_contracts import (
    ComparisonReference,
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
    service = a.app.state.relationships.research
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
            plan_id=None,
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
                plans=[],
                analyses=[],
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
    from grammosaic.app.evidence.references import resolve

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


def test_comparison_freezes_both_originals_and_seeds_model_evidence(clients, monkeypatch):
    example = json.loads(
        Path("tests/fixtures/modeling/additive-contract-examples.json").read_text()
    )
    value = example["result_view"]
    plan = dict(
        id="original-plan",
        research_id="study",
        revision=1,
        research_version=1,
        preparation=dict(
            preparation_job_id="p",
            preparation_id="p",
            source_preparation_id="p",
            catalog_context_id="c",
        ),
        specification=value["input"]["specification"],
        created_at="then",
        updated_at="then",
        reason="Original",
    )
    owned = dict(
        id="left-result",
        run_id="run",
        input_job_id="input-job",
        plan=plan,
        current_specification_matches=False,
        value=value,
    )
    reference = dict(
        result_id=owned["id"],
        input_id=value["input"]["input_id"],
        content_result_id=value["result_id"],
    )
    right = {**reference, "result_id": "right-result"}
    comparison = dict(
        old=value,
        new=deepcopy(value),
        comparable=True,
        reasons=[],
        differences=[],
        elpd_new_minus_old=0,
        paired_se=0,
        pointwise=[],
        limitations=["Original limitation"],
    )
    reader = Mock(side_effect=lambda owner, research, result_id, *args: {**owned, "id": result_id})
    service = SimpleNamespace(
        relationships=SimpleNamespace(
            result=reader,
            comparison=Mock(return_value={"left": reference, "right": right, "value": comparison}),
        )
    )
    request = ComparisonReference(left=reference, right=right)
    snapshot = freeze_reference(service, "owner", "study", request)
    assert reader.call_args_list[0].args == (
        "owner",
        "study",
        reference["result_id"],
        reference["input_id"],
        reference["content_result_id"],
    )
    assert snapshot["left"]["id"] == "left-result"
    assert snapshot["right"]["id"] == "right-result"
    a, _, config = clients
    research_service = a.app.state.relationships.research
    research = a.post("/api/researches", json=op(title="Comparison study")).json()
    from grammosaic.app.storage import ResearchRecord

    with research_service.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
    monkeypatch.setattr(
        research_service.relationships, "comparison", service.relationships.comparison
    )
    monkeypatch.setattr(research_service.relationships, "result", reader)
    store = TaskStore(research_service, config)
    task = store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            **op(
                expected_version=research["version"],
                question="Compare original results",
                references=[request],
            )
        ),
    )
    assert store.get(owner, research["id"], task["id"])["references"][0] == snapshot
    ctx = Invocation("owner", "study", {"evidence": None}, references=[snapshot])
    reads = read_discussion(None, ctx)
    result_reads = [item for item in reads if item["tool"] == "analysis.result"]
    assert {item["data"]["binding"]["analysis_result"] for item in result_reads} == {
        "left-result",
        "right-result",
    }
    observed = next(item for item in reads if item["tool"] == "analysis.model_comparison")
    assert compact(observed)["data"]["value"]["value"]["limitations"] == ["Original limitation"]
    service.relationships.comparison.side_effect = NotFoundError("foreign result")
    with pytest.raises(NotFoundError):
        freeze_reference(service, "intruder", "study", request)


@pytest.mark.parametrize("selection", ["contrast", "family"])
def test_result_attachment_uses_one_scientific_overview_with_exact_selection_reads(selection):
    from grammosaic.app.evidence.references import resolve
    from grammosaic.modeling.methods.additive_contracts import FamilyComparisonRead
    from grammosaic.research.objects import ResultDiscussion

    example = json.loads(
        Path("tests/fixtures/modeling/additive-contract-examples.json").read_text()
    )
    value = example["result_view"]
    from grammosaic.modeling.methods.relationship_types import LocatedFact

    value["facts"] = [
        LocatedFact(
            key="intercept-median",
            label="Original saved intercept median",
            value=value["parameters"][0]["posterior"]["median"],
            pointer="/parameters/0/posterior/median",
        ).model_dump(mode="json")
    ]
    owned = dict(
        id="original-result",
        input_job_id="original-input-job",
        plan={
            "id": "original-plan",
            "revision": 2,
            "specification": value["input"]["specification"],
        },
        value=value,
    )
    family_request = dict(
        family_root="original-family",
        comparison_family_root="comparison-family",
        contrast_id="original-contrast",
    )
    posterior = dict(mean=0.2, sd=0.1, q025=0.0, median=0.2, q975=0.4)
    family = FamilyComparisonRead(
        input_id=value["input"]["input_id"],
        result_id=value["result_id"],
        focal_variable_id="original-variable",
        comparison={
            **family_request,
            "log_odds": posterior,
            "odds_ratio": {**posterior, "mean": 1.2, "median": 1.2, "q025": 1.0, "q975": 1.4},
        },
    ).model_dump(mode="json")
    request = ResultDiscussion(
        kind="result",
        result_handle=owned["id"],
        input_id=value["input"]["input_id"],
        content_result_id=value["result_id"],
        contrast_index=0 if selection == "contrast" else None,
        family_comparison=family_request if selection == "family" else None,
    ).model_dump(mode="json")
    snapshot = dict(
        kind="result",
        request=request,
        value=owned,
        family_comparison=family if selection == "family" else None,
    )
    before = deepcopy(snapshot)
    ctx = Invocation("owner", "study", {"evidence": None}, references=[snapshot])
    reads = read_discussion(None, ctx)
    assert len(reads) == 2
    frame = worker_context(
        ctx, {"references": [snapshot]}, "Explain attached result", None, {}, reads
    )
    assert frame["references"][0]["request"] == request
    assert "value" not in frame["references"][0]
    assert (
        resolve(ctx.results, frame["references"][0]["read"]["arguments"]["result_ref"]) == snapshot
    )
    scientific = next(r for r in reads if r["tool"] == "analysis.result")
    assert scientific["data"]["binding"] == {
        "analysis_contract": value["input"]["specification"]["version"],
        "analysis_plan": "original-plan",
        "analysis_revision": 2,
        "analysis_input_job": "original-input-job",
        "analysis_input_id": value["input"]["input_id"],
        "analysis_result": "original-result",
        "analysis_content_result_id": value["result_id"],
    }
    projected = next(r for r in frame["requested_reads"] if r["tool"] == "analysis.result")
    assert projected["binding"] == scientific["data"]["binding"]
    assert projected["data"]["contrasts"]["state"] == "not_expanded"
    for read in projected["detail_reads"].values():
        assert resolve(ctx.results, read["arguments"]["result_ref"]) is not None
    attachment = next(r for r in frame["requested_reads"] if r["tool"] == "workspace.reference")
    selected = attachment["data"]["value"]["selection"][
        selection if selection == "contrast" else "family_comparison"
    ]
    assert resolve(ctx.results, selected["read"]["arguments"]["result_ref"]) == selected["value"]
    assert snapshot == before
    message = SimpleNamespace(model_dump=lambda **kw: {"text": "What does this comparison mean?"})
    ordinary = worker_context(ctx, {"references": [snapshot]}, "", message, {}, reads)
    assert [r["tool"] for r in ordinary["requested_reads"]] == ["workspace.reference"]
    focus = ordinary["requested_reads"][0]["data"]["value"]
    assert focus["selection"] == attachment["data"]["value"]["selection"]
    assert focus["result_read"]["arguments"] == {"result_id": owned["id"], "reading": "findings"}
    # A later turn rebuilds evidence aliases from persisted original artifacts;
    # finish must still expose exactly the original scientific facts.
    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements

    restored = json.loads(json.dumps(ctx.results))
    next_ctx = Invocation("owner", "study", {"evidence": None}, results=restored)
    agent = ResearchAgent(
        SimpleNamespace(tools={}), next_ctx, TaskRequirements(result_ids=[owned["id"]])
    )
    alias = agent.handles.encode(selected["read"]["arguments"]["result_ref"])
    assert resolve(restored, agent.handles.decode(alias)) == selected["value"]
    # Issued facts remain resolvable without being copied into the finish schema.
    schema = agent.report_schema()
    result_schema = schema["$defs"]["ResultInterpretation"]["properties"]
    assert "enum" not in result_schema["result_ref"]
    assert "enum" not in result_schema["fact_refs"]["items"]

    relationships = Mock()
    relationships.result.return_value = owned
    relationships.measurement.return_value = {"variable": {"definition": "Frozen outcome"}}
    relationships.family_comparison.return_value = family
    scoped = freeze_reference(SimpleNamespace(relationships=relationships), "owner", "study",
                              ResultDiscussion.model_validate(request))
    scoped_ctx = Invocation("owner", "study", {"evidence": None}, references=[scoped])
    (receipt,) = read_discussion(None, scoped_ctx)
    focused = compact(receipt)["data"]["value"]["selection"]
    key = "contrast" if selection == "contrast" else "family_comparison"
    expected = value["contrasts"][0] if key == "contrast" else family
    assert focused[key] == expected
    assert resolve(scoped_ctx.results, focused[key+"_ref"]) == expected
    assert receipt["data"]["binding"] == scientific["data"]["binding"]
    assert focused["whole_result_read"]["arguments"] == {"result_id": owned["id"], "reading": "detail"}
    assert "facts" not in scoped["value"]["value"]


def test_report_writing_projection_keeps_body_and_detail_entry_points():

    original = {
        "id": "report",
        "html": "<p>original</p>",
        "narrative": {"summary": "Actual saved answer"},
        "results": [{"result_handle": "actual-input-result"}],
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
    assert not {"records", "narrative", "results"}.intersection(projected)
    assert projected["details_read"]["arguments"] == {"report_id": "report", "reading": "details"}
    assert projected["draft_read"]["arguments"] == {"report_id": "report", "reading": "draft"}
    assert original["records"][1]["content"] == "Old claim"
