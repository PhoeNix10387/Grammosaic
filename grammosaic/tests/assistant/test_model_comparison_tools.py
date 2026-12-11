"""Comparison reads share host values; computation requires a current user request."""

from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from grammosaic.app.relationships.comparison import ModelComparisonRequest
from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tools.handlers.analysis import (
    ModelComparisonInput,
    model_comparison_evidence,
)
from grammosaic.assistant.tools.handlers.workspace import CommonSampleStart, WorkspaceTools
from grammosaic.assistant.tools.types import ToolFailure


def test_comparison_projection_keeps_scores_and_exact_detail_paths():
    from grammosaic.app.evidence.references import resolve
    from grammosaic.assistant.workflows.tool_feedback import compact

    side = {
        "result_id": "content",
        "loo": {"result": {"looic": 12, "reliable": False}},
        "diagnostics": {"warnings": ["approximate"]},
        "parameters": [{"estimand": "within_family"}],
        "input": {
            "input_id": "input",
            "sample": {"languages": 2},
            "specification": {"family_decomposition": {"focal_variable_id": "x"}},
            "design": {"matrix": [[0], [1]]},
        },
    }
    value = {
        "old": side,
        "new": deepcopy(side),
        "comparable": True,
        "reasons": [],
        "differences": [{"field": "prior", "old": 1, "new": 2}],
        "elpd_new_minus_old": 1.5,
        "paired_se": 0.4,
        "pointwise": [{"language": "a"}, {"language": "b"}],
        "limitations": ["Approximate posterior"],
    }
    raw = {
        "tool": "analysis.model_comparison",
        "status": "ok",
        "result_ref": "saved",
        "data": {
            "value": {"left": {"result_id": "a"}, "right": {"result_id": "b"}, "value": value}
        },
    }
    original = deepcopy(raw)
    projected = compact(raw)
    observed = projected["data"]["value"]["value"]
    for key in (
        "comparable",
        "reasons",
        "elpd_new_minus_old",
        "paired_se",
        "limitations",
    ):
        assert observed[key] == value[key]
    assert observed["changed_fields"] == ["prior"]
    assert observed["old"]["loo"]["result"] == {"looic": 12, "reliable": False}
    assert "parameters" not in observed["new"] and "diagnostics" not in observed["new"]
    assert "specification" not in observed["old"]["input"]
    detailed = compact({**raw, "input": {"reading": "detail"}})
    assert detailed["data"]["value"]["value"]["old"]["parameters"] == side["parameters"]
    assert observed["old"]["input"]["sample"] == side["input"]["sample"]
    assert "design" not in observed["old"]["input"]
    assert observed["new"]["model_read"]["arguments"] == {"result_id": "b", "reading": "detail"}
    assert "pointwise" not in observed
    for key, reader in projected["detail_reads"].items():
        assert resolve({"saved": raw}, reader["arguments"]["result_ref"]) == value[key]
    reread = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "expanded",
        "input": {"result_ref": "saved"},
        "data": {"value": raw},
    }
    assert compact(reread)["data"]["value"] == projected
    assert raw == original


@pytest.mark.parametrize("reading", ["scores", "detail"])
def test_same_host_read_and_original_references(reading):
    payload = {
        "value": {"comparable": False, "reasons": ["different weights"], "elpd_new_minus_old": None}
    }
    read = Mock(return_value=payload)
    ref = dict(result_id="r", input_id="i", content_result_id="c")
    arguments = {} if reading == "scores" else {"reading": reading}
    args = ModelComparisonInput(left={"result_id": "r"}, right={"result_id": "r2"}, **arguments)
    resolve = Mock(
        side_effect=lambda owner, research, handle: {"input_id": "i", "content_result_id": "c"}
    )
    ctx = NS(owner="o", research_id="study")
    assert (
        model_comparison_evidence(
            NS(relationships=NS(owned_result_reference=resolve, **{
                "comparison_scores" if reading == "scores" else "comparison": read,
            })), ctx, args
        )
        is payload
    )
    read.assert_called_once_with(
        "o", "study", ModelComparisonRequest(left=ref, right={**ref, "result_id": "r2"})
    )
    assert resolve.call_count == 2


@pytest.mark.parametrize("message", [None, "只解释，不拟合", "读取已保存结果"])
def test_no_background_or_read_request_can_start(message, monkeypatch):
    monkeypatch.setattr(
        "grammosaic.assistant.tasks.actions.read_user_request",
        lambda *a: None if message is None else NS(text=message),
    )
    tools = WorkspaceTools()
    tools._workspace_write = Mock()
    args = CommonSampleStart(
        operation_id="common-operation",
        plans=[
            {"plan_id": "a", "expected_version": 1},
            {"plan_id": "b", "expected_version": 2},
        ],
        excerpt="在共同样本上拟合",
    )
    with pytest.raises(ToolFailure):
        tools.workspace_start_common_sample(NS(), args)
    tools._workspace_write.assert_not_called()


@pytest.mark.parametrize("number_of_plans", [2, 5])
def test_explicit_start_preserves_order_and_every_plan_version(monkeypatch, number_of_plans):
    monkeypatch.setattr(
        "grammosaic.assistant.tasks.actions.read_user_request",
        lambda *a: NS(text="请在共同样本上拟合这两个方案"),
    )
    tools = WorkspaceTools()
    tools._workspace_write = Mock(return_value={"value": {"preparation": {"id": "queued"}}})
    plans = [
        {"plan_id": f"plan-{number}", "expected_version": number + 1}
        for number in range(number_of_plans)
    ]
    args = CommonSampleStart(
        operation_id="common-operation",
        plans=plans,
        excerpt="在共同样本上拟合",
    )
    tools.workspace_start_common_sample(NS(), args)
    command = tools._workspace_write.call_args.args[2].model_dump()
    assert command == {"operation_id": "common-operation", "plans": plans}


@pytest.mark.parametrize("changed", ["result_id", "input_id", "content_result_id"])
def test_comparison_delivery_rejects_rebound_results(changed):
    tool = object.__new__(DurableTools)
    tool.check = Mock()
    tool.tools = {"analysis.model_comparison": NS(effect="read")}
    reference = dict(result_id="original", input_id="input", content_result_id="content")
    original = {"left": reference, "right": {**reference, "result_id": "other"}}
    tool.comparison_delivery = [
        original,
        {"left": reference, "right": {**reference, "result_id": "third"}},
    ]
    request = {
        **original,
        "right": {**original["right"], changed: "changed"},
    }
    with pytest.raises(ToolFailure, match="original result pairs"):
        tool.call(NS(), "analysis.model_comparison", request)


def test_comparison_background_delivery_cannot_write():
    tool = object.__new__(DurableTools)
    tool.check = Mock()
    tool.comparison_delivery = [{"left": {"result_id": "a"}, "right": {"result_id": "b"}}]
    tool.comparison_delivery_bindings = []
    tool.row = {"background_delivery": True}
    tool.tools = {"workspace.plan.compare_start": NS(effect="workspace_write")}
    with pytest.raises(ToolFailure, match="may read"):
        tool.call(NS(), "workspace.plan.compare_start", {})


def test_comparison_delivery_keeps_resolved_input_job_guard():
    tool = object.__new__(DurableTools)
    tool.check = Mock()
    tool.tools = {"analysis.input": NS(effect="read")}
    tool.comparison_delivery = [
        {
            "left": {"result_id": "left"},
            "right": {"result_id": "right"},
        }
    ]
    tool.comparison_delivery_bindings = [
        {
            "analysis_input_job": "original-input-job",
            "analysis_input_id": "original-input",
            "analysis_content_result_id": "original-content",
            "analysis_result": "left",
        }
    ]
    with pytest.raises(ToolFailure, match="original inputs and results"):
        tool.call(NS(), "analysis.input", {"input_job_id": "different-input-job"})
