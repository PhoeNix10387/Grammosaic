"""The assistant reads the typed saved family result without recomputation."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.relationship_versions import parse_result_view
from grammosaic.assistant.tools.contracts import ResultInput
from grammosaic.assistant.workflows.result_reading import model_result
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.tools.handlers.workspace import PlanSave
from grammosaic.assistant.workflows.tool_feedback import compact


def test_compact_family_values_are_lossless_in_assistant_read():
    value = json.loads(Path("tests/fixtures/modeling/additive-contract-examples.json").read_text())[
        "result_view"
    ]
    posterior = dict(mean=0.2, sd=0.1, q025=0.01, median=0.19, q975=0.4)
    family = dict(
        focal_variable_id=value["input"]["specification"]["terms"][0]["variable_id"],
        kind="categorical",
        codes=["a", "b"],
        intercept_sigma=posterior,
        coefficient_sigma=posterior,
        support=[
            dict(
                family_root="family-a",
                family_name=None,
                languages=3,
                contributions=4,
                category_languages={"a": 2, "b": 1},
                category_support={"a": 2.0, "b": 1.0},
                continuous_min=None,
                continuous_max=None,
            )
        ],
    )
    value["family_heterogeneity"] = deepcopy(family)
    assert parse_result_view(value).family_heterogeneity.model_dump(mode="json") == family
    projected = compact(
        dict(tool="analysis.result", status="ok", result_ref="saved", data={"value": value})
    )
    shown = projected["data"]["family_heterogeneity"]
    assert {k: v for k, v in shown.items() if k != "support"} == {
        k: v for k, v in family.items() if k != "support"
    }
    support_ref = projected["detail_reads"]["/family_heterogeneity/support"]["arguments"][
        "result_ref"
    ]
    assert (
        resolve({"saved": {"status": "ok", "data": {"value": value}}}, support_ref)
        == family["support"]
    )
    assert shown["support"]["records"] == 1
    assert model_result(value, "saved")["family_heterogeneity"] == family


def test_compact_probability_support_keeps_totals_and_exact_group_read():
    value = json.loads(Path("tests/fixtures/modeling/additive-contract-examples.json").read_text())[
        "result_view"
    ]
    counts = {"languages": 3, "observations": 4, "weight_sum": 3.0}
    support = {"total": counts, "by_family": {"focal-family": counts}, "by_society_area": {}}
    value["category_probabilities"] = {"result": {"continuous": [{"contrast_support": support}]}}
    envelope = dict(tool="analysis.result", status="ok", result_ref="saved", data={"value": value})
    projected = compact(envelope)
    shown = projected["data"]["category_probabilities"]["result"]["continuous"][0][
        "contrast_support"
    ]
    assert shown["total"] == counts
    assert shown["by_family"]["records"] == 1
    assert resolve({"saved": envelope}, shown["by_family"]["evidence_ref"]) == support["by_family"]


def test_selected_comparison_is_issued_as_its_own_evidence():
    from grammosaic.assistant.tools.handlers.analysis import (
        FamilyComparisonReference,
        family_evidence,
    )

    original = dict(
        result_id="owned-result", input_id="frozen-input", content_result_id="content-result"
    )
    selection = dict(family_root="a", comparison_family_root="b", contrast_id="x→y")
    derived = dict(
        result_id="content-result",
        input_id="frozen-input",
        focal_variable_id="x",
        comparison=selection,
    )
    calls = []

    def read(*args):
        calls.append(args)
        return deepcopy(derived)

    ctx = SimpleNamespace(owner="owner", research_id="research", results={}, worker_scope=None)
    data = family_evidence(
        SimpleNamespace(
            relationships=SimpleNamespace(
                family_comparison=read,
                owned_result_reference=lambda *a: {
                    "input_id": "frozen-input",
                    "content_result_id": "content-result",
                },
            )
        ),
        ctx,
        FamilyComparisonReference(result_id=original["result_id"], **selection),
        comparison=True,
    )
    assert calls[0][:5] == ("owner", "research", "owned-result", "frozen-input", "content-result")
    assert calls[0][5].model_dump(mode="json") == selection
    ctx.results["selected"] = dict(status="ok", data=data)
    ref = "selected#/data/value/comparison"
    assert EvidenceTools().result(ctx, ResultInput(result_ref=ref))["value"] == selection
    assert resolve(ctx.results, ref) == derived["comparison"]


def test_unissued_evidence_handle_explains_saved_result_reader(monkeypatch):
    from grammosaic.errors import NotFoundError

    def missing(*args):
        raise NotFoundError("Saved research evidence not found")

    monkeypatch.setattr("grammosaic.assistant.tasks.session.saved_evidence", missing)
    host = EvidenceTools()
    host.service = object()
    ctx = SimpleNamespace(owner="owner", research_id="research", results={}, worker_scope=None)
    with pytest.raises(NotFoundError, match="analysis.result with its actual result_id") as error:
        host.result(ctx, ResultInput(result_ref="application-result-handle"))
    assert "previously issued tool result_ref" in str(error.value)
    assert ctx.results == {}
    assert (
        "application saved-result handle"
        in ResultInput.model_json_schema()["properties"]["result_ref"]["description"]
    )


def test_assistant_plan_save_schema_exposes_same_family_choice():
    definitions = PlanSave.model_json_schema()["$defs"]
    assert "family_heterogeneity" in definitions["PlanDefinition"]["properties"]
    assert set(definitions["FamilyHeterogeneity"]["properties"]) == {
        "intercept_prior",
        "coefficient",
    }
