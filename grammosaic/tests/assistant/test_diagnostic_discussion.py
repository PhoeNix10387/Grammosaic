"""Formal graphical discussions read their original requests through registered tools."""

import json
from copy import deepcopy
from types import SimpleNamespace

from grammosaic.app.relationships.contracts import OwnedPredictiveReview
from grammosaic.app.research.discussion_contracts import (
    PredictiveDiscussion,
    PredictiveDiscussionSnapshot,
)
from grammosaic.assistant.tasks.actions import read_discussion
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.types import Invocation
from grammosaic.config import ResourceConfig
from tests.fixtures.modeling.predictive_review import request as synthetic_prediction


def test_selected_predictive_check_attachment_projects_exact_statistic_and_readable_details():
    from grammosaic.app.evidence.references import resolve
    from grammosaic.assistant.workflows.tool_feedback import compact

    review = synthetic_prediction()
    check = next(c for c in review.checks if c.kind == "category_contrast")
    snapshot = PredictiveDiscussionSnapshot(
        request=PredictiveDiscussion(
            kind="predictive",
            input_job_id="input-job",
            input_id=review.input_id,
            result_handle="result-handle",
            content_result_id=review.result_id,
            prediction_kind="posterior",
            check_id=check.check_id,
        ),
        selected_check_id=check.check_id,
        value=dict(
            input_job_id="input-job",
            input_id=review.input_id,
            result_handle="result-handle",
            content_result_id=review.result_id,
            kind="posterior",
            status="complete",
            value=review.model_dump(mode="json"),
        ),
    ).model_dump(mode="json")
    raw = dict(
        tool="workspace.reference",
        status="ok",
        result_ref="result:attachment",
        data={"value": snapshot},
    )
    original = deepcopy(raw)
    shown = compact(raw)["data"]["value"]
    assert shown["selected"]["check_id"] == check.check_id
    assert shown["selected"]["statistic"] == check.statistic.model_dump(
        mode="json", exclude={"draws"}
    )
    assert "replicated_language_y" not in shown["value"]["value"]
    assert "draws" not in shown["selected"]["statistic"]
    detail = shown["selected"]["detail_read"]["arguments"]["result_ref"]
    assert resolve({raw["result_ref"]: raw}, detail) == check.model_dump(mode="json")
    for ref in shown["value"]["deferred_evidence_refs"]:
        resolve({raw["result_ref"]: raw}, ref)
    assert raw == original


def test_predictive_attachment_preserves_original_group_while_explicit_reader_returns_current():
    review = synthetic_prediction()
    original_value = dict(
        input_job_id="input-job",
        input_id=review.input_id,
        result_handle="result-handle",
        content_result_id=review.result_id,
        kind="posterior",
        status="complete",
        value=review.model_dump(mode="json"),
    )
    group = review.groups[0]
    discussion = PredictiveDiscussionSnapshot(
        request=PredictiveDiscussion(
            kind="predictive",
            input_job_id="input-job",
            input_id=review.input_id,
            result_handle="result-handle",
            content_result_id=review.result_id,
            prediction_kind="posterior",
            group=group.model_dump(include={"dimension", "variable_id", "value"}),
        ),
        value=original_value,
        selected_group_index=0,
    ).model_dump(mode="json")
    ctx = Invocation(
        "owner",
        "study",
        {
            "evidence": None,
            "view": {
                "center": "analysis",
                "analysis_contract": "wide-additive-binary-relationship-v3",
                "analysis_input_job": "input-job",
                "analysis_input_id": review.input_id,
                "analysis_result": "result-handle",
                "analysis_content_result_id": review.result_id,
            },
        },
        references=[discussion],
    )
    current = deepcopy(original_value)
    current["value"]["groups"].reverse()
    service = SimpleNamespace(
        evidence=None,
        get=lambda *a: ctx.research,
        relationships=SimpleNamespace(
            owned_input_reference=lambda *a: {"input_id": review.input_id},
            owned_result_reference=lambda *a: {"content_result_id": review.result_id},
            predictive_review=lambda *a, **kw: OwnedPredictiveReview.model_validate_json(
                json.dumps(current), strict=True
            ),
        ),
    )
    tools = ResearchTools(service, ResourceConfig())
    tools.resource_versions = lambda: {}
    try:
        attached = read_discussion(tools, ctx)
        assert len(attached) == 1
        captured = attached[0]["data"]["value"]
        assert captured == discussion
        assert captured["value"] == original_value
        assert captured["value"]["value"]["groups"][
            captured["selected_group_index"]
        ] == group.model_dump(mode="json")
        request = discussion["request"]
        reread = tools.call(
            ctx,
            "analysis.predictive",
            {
                "input_job_id": request["input_job_id"],
                "result_id": request["result_handle"],
                "kind": request["prediction_kind"],
            },
        )
        assert reread.status == "ok", reread
        assert reread.data["value"] == current
        assert ctx.references == [discussion]
        current["value"]["groups"] = []
        assert read_discussion(tools, ctx)[0]["data"]["value"] == discussion
    finally:
        tools.close()
