"""Diagnostic reading keeps the real target and unperformed/failed work distinct."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.handlers import analysis
from grammosaic.assistant.tools.types import Invocation
from grammosaic.assistant.workflows.frozen_reviews import diagnostic_items, progress_items
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.config import ResourceConfig
from grammosaic.errors import ConflictError
from tests.fixtures.assistant.native import native_parameters


def invocation():
    return Invocation("owner", "research", {"view": {}})


@pytest.mark.parametrize("kind", ["prior", "posterior"])
def test_predictive_uses_explicit_owned_input_and_only_the_posterior_result(kind):
    ctx = invocation()
    calls = []

    def read(owner, research, job, input_id, kind, **bindings):
        calls.append((owner, research, job, input_id, kind, bindings))
        return dict(
            input_job_id=job,
            input_id=input_id,
            kind=kind,
            status="not_performed",
            value=None,
            **{k: v for k, v in bindings.items() if k != "overview"},
        )

    tools = analysis.AnalysisTools()
    tools.service = SimpleNamespace(
        relationships=SimpleNamespace(
            predictive_review=read,
            owned_input_reference=lambda *a: {"input_id": "input-original"},
            owned_result_reference=lambda *a: {"content_result_id": "result-original"},
        )
    )
    args = analysis.PredictiveInput(
        input_job_id="input-job",
        kind=kind,
        result_id="result-handle" if kind == "posterior" else None,
    )
    result = tools.analysis_predictive(ctx, args)
    assert result.value.status == "not_performed" and result.value.value is None
    assert calls == [
        (
            "owner",
            "research",
            "input-job",
            "input-original",
            kind,
            {
                "overview": True,
                "result_handle": args.result_id,
                "content_result_id": "result-original" if kind == "posterior" else None,
            },
        )
    ]


def test_predictive_rejects_foreign_return_and_propagates_owned_read_stop():
    ctx = invocation()
    args = analysis.PredictiveInput(input_job_id="input-job", kind="prior")
    reply = dict(
        input_job_id="input-job",
        input_id="other-input",
        kind="prior",
        result_handle=None,
        content_result_id=None,
        status="not_performed",
        value=None,
    )
    tools = analysis.AnalysisTools()
    tools.service = SimpleNamespace(
        relationships=SimpleNamespace(
            predictive_review=lambda *a, **kw: reply,
            owned_input_reference=lambda *a: {"input_id": "input-original"},
        )
    )
    with pytest.raises(ConflictError):
        tools.analysis_predictive(ctx, args)

    def stopped(*args, **kwargs):
        raise ConflictError("Original job stopped during the read")

    tools.service.relationships.predictive_review = stopped
    with pytest.raises(ConflictError, match="stopped"):
        tools.analysis_predictive(ctx, args)


def test_native_predictive_schema_requires_explicit_ids_independent_of_browser():
    tools = ResearchTools(SimpleNamespace(evidence=None, proposals=lambda *a: []), ResourceConfig())
    ctx = invocation()
    driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["analysis.predictive"]))
    schema = native_parameters(driver, "analysis.predictive")
    assert schema["properties"]["kind"]["enum"] == ["prior", "posterior"]
    assert {"input_job_id", "kind"} <= set(schema["required"])
    args = {"kind": "prior", "input_job_id": "explicit-job"}
    assert driver.trusted_arguments("analysis.predictive", args) == args
    with pytest.raises(ValidationError) as error:
        tools.tools["analysis.predictive"].input.model_validate({"kind": "prior"})
    assert "input_job_id" in str(error.value)

    functions, _, dispatch = driver.native_surface()
    native = next(f for f in functions if f["name"] == "analysis__predictive")
    # The actual provider-bound JSON retains null as a type, not a string enum.
    parameters = json.loads(json.dumps(native))["parameters"]
    for field in ("result_id",):
        assert {"type": "null"} in parameters["properties"][field]["anyOf"]
        assert field in parameters["required"]
    assert dispatch["analysis__predictive"] == {"kind": "tool", "name": "analysis.predictive"}


def test_unperformed_prediction_and_failed_read_do_not_become_complete_progress():
    result = {
        "tool": "analysis.predictive",
        "status": "ok",
        "result_ref": "result:prior",
        "data": {"value": {"kind": "prior", "status": "not_performed", "value": None}},
    }
    failed = {"tool": "analysis.predictive", "status": "error", "error": {"code": "stale_version"}}
    results = {"result:prior": result, "failure": failed}
    original = deepcopy(results)
    items = diagnostic_items(results)
    assert [item.state for item in items] == ["missing", "blocked"]
    assert "not performed" in items[0].description
    assert progress_items({}, results) == items
    assert results == original


def test_predictive_overview_keeps_group_directory_and_locates_selected_details():
    from grammosaic.app.evidence.references import resolve
    from grammosaic.assistant.workflows.tool_feedback import compact, review_feedback

    distribution = {"draws": [0.1, 0.9], "median": 0.5, "interval": [0.1, 0.9], "observed": 0.4}
    groups = [
        {
            "dimension": "overall",
            "unit": "language",
            "denominator": 5,
            "event_fraction": deepcopy(distribution),
        },
        {
            "dimension": "society_area",
            "unit": "weighted_society_contribution",
            "denominator": 2.5,
            "event_fraction": deepcopy(distribution),
        },
    ]
    for group in groups:
        group.update(
            language_object_keys=["l"],
            society_object_keys=["s"],
            contribution_indices=[0],
            denominator_kind="distinct_languages"
            if group["dimension"] == "overall"
            else "original_contribution_weight_sum",
            variable_id=None,
            value=None if group["dimension"] == "overall" else "Area A",
        )
    groups[1]["event_fraction"]["observed"] = 0.95
    raw = {
        "tool": "analysis.predictive",
        "status": "ok",
        "result_ref": "result:check",
        "data": {
            "value": {
                "status": "complete",
                "kind": "posterior",
                "value": {
                    "model_scope": "full_model",
                    "groups": groups,
                    "joint_probability_draws": [[0.2] * 5],
                    "replicated_language_y": [[0] * 5],
                    "contributions": [{"source": "original"}],
                    "language_probabilities": [{"key": "language1"}],
                    "language_object_keys": ["language1"],
                    "extreme_probability_share": deepcopy(distribution),
                    "probability_histogram": {
                        "edges": [0, 0.5, 1],
                        "denominator": 5,
                        "counts_by_draw": [[2, 3]],
                    },
                    "provenance": {"input_id": "original"},
                    "warnings": ["Not a calibrated test"],
                },
            }
        },
    }
    original = deepcopy(raw)
    review = review_feedback(raw)["data"]
    assert review["overall_event_fraction"] == [
        {"observed": 0.4, "median": 0.5, "interval": [0.1, 0.9]}
    ]
    assert review["grouped_checks"]["society_area"]["outside_saved_interval_count"] == 1
    assert "Area A" not in str(review)
    assert "detail_read" not in str(review) and "replicated_language_y" not in str(review)
    assert raw == original
    view = compact(raw)["data"]
    assert len(view["value"]["groups"]) == 1
    for observed, saved in zip(view["value"]["groups"], groups[:1], strict=True):
        assert observed["denominator"] == saved["denominator"] and observed["unit"] == saved["unit"]
        assert observed["event_fraction"] == {
            key: value for key, value in saved["event_fraction"].items() if key != "draws"
        }
        assert "draws" not in observed["event_fraction"]
        assert (
            not {"language_object_keys", "society_object_keys", "contribution_indices"}
            & observed.keys()
        )
    for ref in view["deferred_evidence_refs"]:
        assert resolve({raw["result_ref"]: raw}, ref) is not None
    for i, item in enumerate(view["value"]["groups"]):
        assert item["denominator"] == groups[i]["denominator"]
        assert item["unit"] == groups[i]["unit"]
        assert item["denominator_kind"] == groups[i]["denominator_kind"]
        assert item["variable_id"] == groups[i]["variable_id"]
        assert item["value"] == groups[i]["value"]
        assert (
            resolve({raw["result_ref"]: raw}, item["detail_read"]["arguments"]["result_ref"])
            == groups[i]
        )
    overview = view["value"]["group_overview"]["society_area"]
    assert overview["group_count"] == overview["outside_saved_interval_count"] == 1
    assert overview["support_range"]["denominator"] == [2.5, 2.5]
    assert (
        resolve(
            {raw["result_ref"]: raw},
            overview["outside_saved_interval"][0]["detail_read"]["arguments"]["result_ref"],
        )
        == groups[1]
    )
    assert view["value"]["provenance"] == original["data"]["value"]["value"]["provenance"]
    assert "joint_probability_draws" not in view["value"]
    assert "language_object_keys" not in view["value"]
    reread = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "expanded",
        "input": {"result_ref": raw["result_ref"]},
        "data": {"value": raw},
    }
    assert compact(reread)["data"]["value"] == compact(raw)
    exact = {
        **reread,
        "input": {"result_ref": raw["result_ref"] + "#/data/value/value/groups/0"},
        "data": {"value": groups[0]},
    }
    assert compact(exact)["data"]["value"] == view["value"]["groups"][0]
    for pointer, expected in (
        ("/groups/0/event_fraction/draws", groups[0]["event_fraction"]["draws"]),
        ("/groups/1/language_object_keys", groups[1]["language_object_keys"]),
        ("/probability_histogram/counts_by_draw", [[2, 3]]),
    ):
        ref = raw["result_ref"] + "#/data/value/value" + pointer
        detail = {
            **reread,
            "input": {"result_ref": ref},
            "data": {"value": resolve({raw["result_ref"]: raw}, ref)},
        }
        assert compact(detail)["data"]["value"] == expected
    assert raw == original

    prior = deepcopy(raw)
    prior["data"]["value"].update(
        kind="prior", result_handle=None, input_job_id="original-job", input_id="original-input"
    )
    choices = compact(prior)["data"]["value"]["report_figure_choices"]
    assert "result_handle" not in choices
    assert choices["input_id"] == "original-input"
    assert "same input" in choices["binding_note"]


@pytest.mark.parametrize("kind", ["prior", "posterior"])
def test_predictive_presentation_keeps_unperformed_status_and_failed_read_reason(kind):
    from grammosaic.assistant.workflows.tool_feedback import compact

    owned = {
        "input_id": "original-input",
        "kind": kind,
        "status": "not_performed",
        "value": None,
        "issues": [{"code": "original_check_unavailable", "message": "Saved check unavailable"}],
    }
    raw = {
        "tool": "analysis.predictive",
        "status": "ok",
        "result_ref": "result:check",
        "data": {"value": owned},
    }
    original = deepcopy(raw)
    assert compact(raw)["data"] == owned
    assert raw == original
    failed = {
        **raw,
        "status": "error",
        "data": None,
        "error": {"code": "stopped", "message": "Original job stopped"},
    }
    assert compact(failed) == failed


def test_predictive_group_overview_uses_saved_inclusive_intervals_without_group_limit():
    from grammosaic.app.evidence.references import resolve
    from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
    from grammosaic.assistant.workflows.tool_feedback import compact

    groups = [
        {
            "dimension": "family",
            "value": f"family-{i}",
            "unit": "language",
            "denominator": 3,
            "event_fraction": {"draws": [0.2, 0.8], "interval": [0.2, 0.8], "observed": observed},
        }
        for i, observed in enumerate([0.2, 0.8, None, 0.1, 0.9] * 30)
    ]
    raw = {
        "tool": "analysis.predictive",
        "status": "ok",
        "result_ref": "result:original-predictive-check",
        "data": {
            "value": {
                "status": "complete",
                "kind": "posterior",
                "value": {
                    "status": "replicated_data_check",
                    "groups": groups,
                    "extreme_probability_share": {"draws": [0.1], "median": 0.1},
                    "probability_histogram": {"counts_by_draw": [[3]], "denominator": 3},
                },
            }
        },
    }
    original = deepcopy(raw)
    handles = EvidenceHandles()
    handles.register(raw)
    model_view = handles.encode(compact(raw))
    view = model_view["data"]["value"]
    assert model_view["result_ref"] == "E1"
    assert handles.encode(raw["result_ref"] + "#/data/value/value/groups") == "E1.groups"
    assert view["groups"] == []
    overview = view["group_overview"]["family"]
    assert overview["group_count"] == 150
    assert overview["outside_saved_interval_count"] == 60
    assert len(overview["outside_saved_interval"]) == 60
    indices = [i for i in range(150) if i % 5 in {3, 4}]
    for index, row in zip(indices, overview["outside_saved_interval"], strict=True):
        arguments = handles.decode(row["detail_read"]["arguments"])
        assert resolve({raw["result_ref"]: raw}, arguments["result_ref"]) == groups[index]
        assert row["event_fraction"]["interval"] == groups[index]["event_fraction"]["interval"]
    assert raw == original
    raw["data"]["value"]["value"]["groups"] = []
    raw["data"]["value"]["value"]["status"] = "probabilities_only"
    probability_view = compact(raw)["data"]["value"]
    assert probability_view["status"] == "probabilities_only"
    assert probability_view["groups"] == []
    assert probability_view["group_overview"] == {}
