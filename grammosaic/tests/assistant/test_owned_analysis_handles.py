"""Assistant handles resolve original owned bindings through the shared readers."""
# ruff: noqa: F401,F811

from types import SimpleNamespace

import pytest

from grammosaic.assistant.tools.handlers.analysis import (
    AnalysisTools,
    ContributionsInput,
    FamilyOptionsReference,
    FrozenInput,
    LocationInput,
    MeasurementInput,
    ModelComparisonInput,
    PredictiveInput,
    ResultReference,
    family_evidence,
    issued_locations,
    model_comparison_evidence,
    result_evidence,
)
from grammosaic.errors import InvalidInputError, NotFoundError
from tests.fixtures.relationships import owned, saved
from tests.fixtures.workspace import clients, create


def setup(owned, *, owner=None, research_id=None):
    tools = AnalysisTools()
    tools.service = owned.service.research
    ctx = SimpleNamespace(
        owner=owner or owned.owner, research_id=research_id or owned.research["id"], results={}
    )
    return tools, ctx


def test_scientific_result_input_and_sample_readers_accept_only_owned_handles(owned):
    tools, ctx = setup(owned)
    value = result_evidence(tools.service, ctx, ResultReference(result_id="saved-result"))
    assert value["binding"]["analysis_input_id"] == owned.input_id
    assert value["binding"]["analysis_content_result_id"] == owned.result_id
    frozen = tools.analysis_input(ctx, FrozenInput(input_job_id="input-job"))
    assert frozen["value"]["value"]["input_id"] == owned.input_id
    variable = owned.plan["specification"]["y_id"]
    measurement = tools.analysis_measurement(
        ctx, MeasurementInput(input_job_id="input-job", variable_id=variable)
    )
    assert measurement["value"]
    page = tools.analysis_contributions(ctx, ContributionsInput(input_job_id="input-job", limit=1))
    assert page["value"]
    predictive = tools.analysis_predictive(
        ctx, PredictiveInput(input_job_id="input-job", kind="prior")
    )
    assert predictive.value.input_id == owned.input_id
    assert predictive.value.result_handle is None
    posterior = tools.analysis_predictive(
        ctx, PredictiveInput(input_job_id="input-job", kind="posterior", result_id="saved-result")
    )
    assert posterior.value.content_result_id == owned.result_id
    with pytest.raises(InvalidInputError, match="no family-varying coefficient"):
        family_evidence(tools.service, ctx, FamilyOptionsReference(result_id="saved-result"))
    compared = model_comparison_evidence(
        tools.service,
        ctx,
        ModelComparisonInput(
            left={"result_id": "saved-result"}, right={"result_id": "saved-result"}
        ),
    )
    assert compared["left"]["content_result_id"] == owned.result_id
    ctx.results["input"] = {"status": "ok", "tool": "analysis.input", "data": frozen}
    location = issued_locations(ctx.results)[0]
    detail = tools.analysis_location(
        ctx, LocationInput(input_job_id="input-job", location=location)
    )
    assert detail["value"]


def test_result_read_paths_reach_frozen_definitions_sample_and_checks(owned):
    from copy import deepcopy

    from grammosaic.assistant.tools.handlers.wide_inclusion import WideInput
    from grammosaic.assistant.workflows.tool_feedback import compact

    tools, ctx = setup(owned)
    evidence = result_evidence(tools.service, ctx, ResultReference(result_id="saved-result"))
    raw = {
        "tool": "analysis.result",
        "status": "ok",
        "result_ref": "result:owned",
        "data": evidence,
    }
    original = deepcopy(raw)
    shown = compact(raw)
    reads = shown["source_reads"]
    for pointer, value, expected in (
        ("/data", evidence, {"value": shown["data"], "binding": shown["binding"]}),
        ("/data/value", evidence["value"], shown["data"]),
    ):
        parent = compact(
            {
                "tool": "evidence.result",
                "status": "ok",
                "input": {"result_ref": raw["result_ref"] + "#" + pointer},
                "data": {"value": value},
            },
            result_lookup={raw["result_ref"]: raw}.__getitem__,
        )
        assert parent["data"]["value"] == expected
        assert parent["binding"] == shown["binding"]
        assert parent["source_reads"] == reads
        assert parent["method_read"] == shown["method_read"]
    frozen = tools.analysis_input(ctx, FrozenInput(**reads["input"]["arguments"]))
    assert frozen["value"]["value"]["input_id"] == owned.input_id
    input_reads = compact(
        {
            "tool": "analysis.input",
            "status": "ok",
            "result_ref": "result:input",
            "data": frozen,
        }
    )["source_reads"]
    population_query = WideInput(**input_reads["source_population"]["arguments"])
    provenance_query = WideInput(**input_reads["source_provenance"]["arguments"])
    assert provenance_query.preparation_job_id == population_query.preparation_job_id
    assert (
        "verify returned population.id and matching.id"
        in input_reads["source_provenance"]["returns"]
    )
    assert population_query.preparation_job_id == "preparation-job"
    assert population_query.query.scope.model_dump() == owned.plan["specification"]["scope"]
    assert population_query.query.variable_ids == [
        owned.plan["specification"]["y_id"],
        *[term["variable_id"] for term in owned.plan["specification"]["terms"]],
    ]
    assert reads["measurements"] == input_reads["measurements"]
    for read in reads["measurements"]:
        measurement = tools.analysis_measurement(ctx, MeasurementInput(**read["arguments"]))[
            "value"
        ]
        assert measurement["input_id"] == owned.input_id
        assert measurement["variable"]["id"] == read["variable_id"]
        assert measurement["variable"]["definition"] == "Synthetic fixture only"
        assert "categories" in measurement["variable"]["value_domain"]
    contributions = tools.analysis_contributions(
        ctx, ContributionsInput(**reads["contributions"]["arguments"])
    )["value"]
    assert contributions["input_id"] == owned.input_id
    assert (
        contributions["coverage"]["totals"]["languages"]
        == evidence["value"]["input"]["sample"]["languages"]
    )
    for kind in ("prior", "posterior"):
        check = tools.analysis_predictive(
            ctx, PredictiveInput(**reads[kind + "_predictive"]["arguments"])
        )
        assert check.value.input_id == owned.input_id
        assert check.value.status == "not_performed"
        assert check.value.content_result_id == (owned.result_id if kind == "posterior" else None)
    assert raw == original


@pytest.mark.parametrize("foreign", ["owner", "research"])
def test_result_based_readers_reject_foreign_handle_before_scientific_read(owned, foreign):
    tools, ctx = setup(
        owned,
        owner=owned.b.get("/api/auth/me").json()["id"] if foreign == "owner" else None,
        research_id=create(owned.a)["id"] if foreign == "research" else None,
    )
    reads = [
        lambda: result_evidence(tools.service, ctx, ResultReference(result_id="saved-result")),
        lambda: tools.analysis_input(ctx, FrozenInput(input_job_id="input-job")),
        lambda: family_evidence(
            tools.service, ctx, FamilyOptionsReference(result_id="saved-result")
        ),
        lambda: model_comparison_evidence(
            tools.service,
            ctx,
            ModelComparisonInput(
                left={"result_id": "saved-result"}, right={"result_id": "saved-result"}
            ),
        ),
        lambda: tools.analysis_predictive(
            ctx,
            PredictiveInput(input_job_id="input-job", kind="posterior", result_id="saved-result"),
        ),
    ]
    for read in reads:
        with pytest.raises(NotFoundError):
            read()


def test_lightweight_references_and_derived_readers_do_not_reread_full_views(owned, monkeypatch):
    from unittest.mock import Mock

    from grammosaic.modeling.methods import additive_service

    def forbidden(*args, **kwargs):
        pytest.fail("Identity lookup and derived readers must not load full input/result views")

    tools, ctx = setup(owned)
    monkeypatch.setattr(owned.service, "resolve_input", forbidden)
    monkeypatch.setattr(owned.service, "resolve_result", forbidden)
    monkeypatch.setattr(additive_service, "read_input_view", forbidden)
    monkeypatch.setattr(additive_service, "read_result_view", forbidden)
    input_reference = owned.service.owned_input_reference(owned.owner, ctx.research_id, "input-job")
    result_reference = owned.service.owned_result_reference(
        owned.owner, ctx.research_id, "saved-result"
    )
    assert input_reference == {"input_job_id": "input-job", "input_id": owned.input_id}
    assert result_reference["content_result_id"] == owned.result_id
    measurement = Mock(wraps=additive_service.read_measurement)
    contributions = Mock(wraps=additive_service.read_contribution_page)
    monkeypatch.setattr(additive_service, "read_measurement", measurement)
    monkeypatch.setattr(additive_service, "read_contribution_page", contributions)
    tools.analysis_measurement(
        ctx,
        MeasurementInput(input_job_id="input-job", variable_id=owned.plan["specification"]["y_id"]),
    )
    tools.analysis_contributions(ctx, ContributionsInput(input_job_id="input-job", limit=1))
    assert measurement.call_count == contributions.call_count == 1
