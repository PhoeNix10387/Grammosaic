"""Owned read consumption only: existing miniature material or saved inclusion outputs."""

# ruff: noqa: F401,F811
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.app.relationships import inclusion_contracts as owned
from grammosaic.app.relationships.contracts import JobOut
from grammosaic.app.storage import PreparationRow
from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tasks.preparation_overview import read_overview, refresh_overview
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.handlers.variables import VariablesTools
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.data.exploration.transforms import execute_transform
from grammosaic.data.samples.analysis_wide import prepare_analysis_wide, write_analysis_wide
from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader
from grammosaic.modeling.methods import inclusion_service as domain
from grammosaic.research.transforms import product_sha256
from tests.fixtures.assistant.frozen_reviews import clients, frozen
from tests.fixtures.assistant.relationships import install_synthetic_measurements
from tests.fixtures.assistant.wide import begin, use_wide  # noqa: F401
from tests.fixtures.data.derived_preparation import derived_preparation
from tests.fixtures.data.preparation import sources
from tests.fixtures.modeling.additive import fixture, slim
from tests.fixtures.modeling.inclusion import saved as inclusion_saved


def test_new_wide_original_values_subsets_page_and_no_internal_ids(frozen, monkeypatch):
    f = frozen
    reader = use_wide(f, monkeypatch)
    tools, ctx = begin(f)
    ref = dict(
        source_preparation_id=reader.header.id,
        preparation_id=reader.header.id,
        expected_generation=1,
    )
    try:
        for tool, endpoint, arguments in (
            ("data.wide_schema", "/wide/schema", {}),
            (
                "data.wide_measurement",
                "/wide/measurement",
                {"variable_id": reader.header.response_variable_id},
            ),
            ("data.wide_summary", "/wide/summary", {"query": {"variable_ids": []}}),
            ("data.wide_page", "/wide/page", {"query": {"variable_ids": []}, "limit": 1}),
            ("data.availability", "/availability", {"query": {"variable_ids": []}}),
        ):
            result = tools.call(ctx, tool, {"preparation_job_id": f.payload["id"], **arguments})
            assert result.status == "ok", result.error
            assert (
                result.data["value"]
                == f.a.post(f.base + endpoint, json={**ref, **arguments}).json()
            )
            if tool == "data.wide_schema":
                meaning = result.data["value"]["value"]["column_sources"]["society_area"]
                assert "matched society" in meaning and "not substituted" in meaning
            assert not {"source_preparation_id", "expected_generation", "preparation_id"} & set(
                tools.tools[tool].input.model_fields
            )
        handles = EvidenceHandles()
        handles.register(result.model_dump(mode="json"))
        assert handles.decode("E1.known_eligible_languages").endswith(
            "#/data/value/value/known_eligible_languages"
        )
        driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["data.wide_page"]))
        schema = driver.native_surface()[0]
        assert "source_preparation_id" not in json.dumps(schema)
    finally:
        tools.close()


def test_new_overview_reads_wide_facts_and_definitions_without_readable_context(
    frozen, monkeypatch
):
    f = frozen
    use_wide(f, monkeypatch)
    monkeypatch.setattr(
        VariablesTools,
        "read_variables",
        lambda self, ctx, arguments: {
            "items": [{"card": {"id": identity}} for identity in arguments.ids]
        },
    )
    tools, ctx = begin(f)
    saved = f.payload
    target = {k: saved[k] for k in ("source_preparation_id", "preparation_id")}
    target.update(preparation_job_id=saved["id"], expected_generation=1)
    try:
        overview = read_overview(tools, ctx, target, lambda *a: True)
        assert not overview.data_gaps
        assert overview.wide_summary.status == "ok"
        assert {v["tool"] for v in ctx.results.values()} == {
            "data.wide_schema",
            "data.wide_summary",
            "data.availability",
        }
        projected = compact(overview.availability.model_dump(mode="json"))
        brief = projected["data"]["value"]
        assert "pairs" not in brief
        read = next(item for item in projected["additional_reads"] if item["content"] == "pairs")
        expanded = tools.call(ctx, read["tool"], read["arguments"])
        assert expanded.status == "ok"
        assert expanded.data["value"] == overview.availability.data["value"]["value"]["pairs"]
        assert read["records"] == len(expanded.data["value"])
        assert projected["additional_reads"][0]["tool"] == "data.wide_summary"
        assert (
            brief["known_eligible_languages"]
            == overview.availability.data["value"]["value"]["known_eligible_languages"]
        )
        permitted = set(tools.tools)
        assert "data.wide_page" in permitted and "data.records" not in permitted
        assert "data.context" not in permitted
        assert "preparation_job_id" in tools.tools["data.wide_page"].input.model_fields
        skills = SkillRegistry()
        assert "tools" not in skills.load("materials", "data")
        assert "tools" not in skills.load("analysis", "inclusion")
    finally:
        tools.close()


def test_resumed_overview_keeps_the_original_frozen_measurement_readings(frozen, monkeypatch):
    f = frozen
    use_wide(f, monkeypatch)

    def read_variables(self, ctx, arguments):
        pytest.fail("Frozen prepared overview must not read current source definitions")

    monkeypatch.setattr(VariablesTools, "read_variables", read_variables)
    target = {k: f.payload[k] for k in ("source_preparation_id", "preparation_id")}
    target.update(preparation_job_id=f.payload["id"], expected_generation=1)
    tools, ctx = begin(f)
    try:
        original = read_overview(tools, ctx, target, lambda *args: True)
    finally:
        tools.close()
    tools, ctx = begin(f)
    try:
        events = []
        resumed = read_overview(
            tools,
            ctx,
            target,
            lambda kind, data: events.append((kind, data)) or True,
            previous=original.model_dump(mode="json"),
        )
        assert resumed.wide_schema.data == original.wide_schema.data
        assert resumed.wide_summary == original.wide_summary
        assert resumed.availability == original.availability
        assert "variable_definitions" not in resumed.model_dump()
        assert not any(value["tool"] == "variables.read" for value in ctx.results.values())
        assert {data["tool"] for kind, data in events if kind == "overview_evidence_reused"} == {
            "data.wide_summary",
            "data.availability",
        }
    finally:
        tools.close()


def test_overview_reads_derived_measurement_from_original_wide_job(
    frozen, derived_preparation, monkeypatch, tmp_path
):
    f = frozen
    assets, variables, catalog = derived_preparation
    identity = "derived:frozen_axis"
    response = "grambank:Y1"
    product = execute_transform(
        assets,
        variables,
        {
            "input_variable_ids": ["dplace:X1"],
            "output_variable_id": identity,
            "method": {"kind": "affine", "multiplier": -1.0, "unit": "axis units"},
        },
    )
    product_sha = product_sha256(product.model_dump(mode="json"))
    data_root = assets.manifest["data_root"]
    from grammosaic.data.exploration.measurement_reading import load_measurement
    from grammosaic.data.measurements.models import Adoption, ExecutionInput
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.data.measurements.store import content_reference
    from grammosaic.data.samples.frozen_review_types import GroupScope

    measurements = {response: load_measurement(assets, response), identity: product.definition}
    interpretations = {
        response: [default_interpretation(measurements[response])],
        identity: [product.interpretation],
    }
    execution_input = ExecutionInput(
        research_id=f.research["id"],
        execution_id="saved-derived-wide",
        parameters={"scope": GroupScope().model_dump(mode="json")},
        materials=[
            Adoption(
                research_id=f.research["id"],
                material_id=identifier,
                measurement=content_reference(definition),
                interpretations=[content_reference(value) for value in interpretations[identifier]],
            )
            for identifier, definition in measurements.items()
        ],
    )
    header, table = prepare_analysis_wide(
        data_root,
        [response, identity],
        response_variable_id=response,
        society_collection_id="sample",
        catalog=catalog,
        read_assets=assets,
        products={identity: product},
        measurements=measurements,
        interpretations=interpretations,
        execution_input=execution_input,
    )
    output = tmp_path / "derived-wide"
    write_analysis_wide(header, table, output)
    monkeypatch.setattr(
        "grammosaic.data.samples.analysis_wide_reader.open_analysis_context",
        lambda *args, **kwargs: catalog,
    )
    reader = AnalysisWideReader.open(
        output, tmp_path / "catalog", expected_preparation_id=header.id
    )
    monkeypatch.setattr(f.service, "_open", lambda snapshot: reader)
    tools, ctx = begin(f)
    try:
        refs = install_synthetic_measurements(tools.evidence, reader, monkeypatch)
        monkeypatch.delitem(tools.evidence.cards, identity)
        monkeypatch.delitem(tools.evidence._payloads, identity)
        saved = {
            **f.payload,
            "source_preparation_id": header.id,
            "preparation_id": header.id,
            "catalog_context_id": catalog.id,
            "frozen_binding": reader.binding().model_dump(mode="json"),
            "input": {
                **f.payload["input"],
                "response_variable_id": response,
                "variables": [response, identity],
                "measurements": [refs[response], {"id": identity, "sha256": product_sha}],
                "society_collection_id": "sample",
                "catalog_context_id": catalog.id,
            },
        }
        with f.a.app.state.database.session() as session:
            row = session.get(PreparationRow, saved["id"])
            row.payload = saved
            session.commit()
        target = {
            "preparation_job_id": saved["id"],
            "source_preparation_id": header.id,
            "preparation_id": header.id,
            "expected_generation": saved["generation"],
        }
        overview = read_overview(tools, ctx, target, lambda *a: True)
        assert overview.predictor_variable_ids == [identity]
        assert "variable_definitions" not in overview.model_dump()
        frozen = tools.call(
            ctx,
            "data.wide_measurement",
            {"preparation_job_id": saved["id"], "variable_id": identity},
        )
        assert frozen.status == "ok", frozen.error
        assert frozen.data["value"]["value"]["variable"] == product.definition.model_dump(
            mode="json"
        )
        derived = overview.wide_schema.data["value"]["value"]["derived_measurements"][identity]
        assert derived["definition"] == product.definition.model_dump(mode="json")
        assert derived["operation_chain"] == product.operation_chain
        original = reader.read_location(derived["source"])
        assert product_sha256(original) == product_sha
        assert {"observations", "estimation_members"}.isdisjoint(derived)
        assert len(json.dumps(derived)) < len(json.dumps(original))
        refresh_overview(tools, ctx, overview, lambda *a: True)
        assert not overview.data_gaps
        assert f.service.preparations.get(f.owner, f.research["id"], saved["id"]) == saved
    finally:
        tools.close()


def test_inclusion_owned_reads_and_located_facts_keep_original_ids(frozen, inclusion_saved):
    f = frozen
    inp, run, binding = inclusion_saved
    reader = domain.open_inclusion(inp, run, **binding)
    view = reader.result_view()
    tools, ctx = begin(f)
    job = JobOut(
        id="saved-inclusion",
        research_id=ctx.research_id,
        plan_id="saved-plan",
        revision=1,
        kind="inclusion",
        status="succeeded",
        generation=1,
        created_at="synthetic",
        updated_at="synthetic",
        input_job_id="original-relationship-input",
        input_id=view.input.relationship_input_id,
        inclusion_input_id=view.input.input_id,
        content_result_id=view.result_id,
    ).model_dump(mode="json")
    calls = []

    def read(owner, research, identity, command, operation):
        assert (owner, research, identity) == (ctx.owner, ctx.research_id, job["id"])
        assert command.inclusion_input_id == view.input.input_id
        assert command.content_result_id == view.result_id
        calls.append((operation, command.model_dump(mode="json")))
        if operation == "result":
            return owned.OwnedInclusion(job=job, relationship_input_id=job["input_id"], value=view)
        if operation == "members":
            return owned.OwnedInclusionMembers(
                job_id=identity,
                value=reader.page(command.query, offset=command.offset, limit=command.limit),
            )
        if operation == "source":
            return owned.OwnedInclusionSource(
                job_id=identity, value=reader.read_location(command.location)
            )
        return owned.OwnedInclusionPredictive(job_id=identity, status="not_performed")

    tools.service.inclusions = SimpleNamespace(
        read=read,
        relationships=SimpleNamespace(
            plans=lambda *a: [{"id": job["plan_id"]}],
            jobs=lambda *a: [job],
            job=lambda *a: job,
        ),
    )
    try:
        ctx.references = [{
            "kind": "inclusion",
            "request": {
                "job_id": job["id"],
                "read": {
                    "inclusion_input_id": job["inclusion_input_id"],
                    "content_result_id": job["content_result_id"],
                },
            },
        }]
        driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["inclusion.result"]))
        with pytest.raises(ValueError, match="attached or read"):
            driver.trusted_arguments("inclusion.result", {"job_id": "unissued-job"})
        args = driver.trusted_arguments("inclusion.result", {"job_id": job["id"]})
        result = tools.call(ctx, "inclusion.result", args)
        assert result.status == "ok", result.error
        listed = tools.call(ctx, "inclusion.list", {})
        assert listed.status == "ok" and listed.data["value"]["jobs"] == [job]
        assert result.data["value"]["value"] == view.model_dump(mode="json")
        assert result.data["value"]["relationship_input_id"] == job["input_id"]
        handles = EvidenceHandles()
        handles.register(result.model_dump(mode="json"))
        for index, fact in enumerate(view.facts, 1):
            reference = handles.decode("E1.fact" + str(index))
            assert reference == result.result_ref + "#/data/value/value" + fact.pointer
            assert resolve(ctx.results, reference) == fact.value
        driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["inclusion.source"]))
        schema = driver.model_arguments(
            "inclusion.source", tools.tools["inclusion.source"].input.model_json_schema()
        )
        assert "enum" not in schema["properties"]["evidence_ref"]
        location_ref = next(
            ref
            for ref in driver.handles.locations.values()
            if resolve(ctx.results, ref) == view.y_odds_ratio.source.model_dump(mode="json")
        )
        source = tools.call(ctx, "inclusion.source", {"evidence_ref": location_ref})
        assert source.status == "ok", source.error
        assert source.data["value"]["value"] == reader.read_location(view.y_odds_ratio.source)
        members = tools.call(
            ctx, "inclusion.members", {"job_id": job["id"], "query": {"included": True}, "limit": 1}
        )
        assert members.status == "ok", members.error
        assert members.data["value"]["value"] == reader.page(
            {"included": True}, limit=1
        ).model_dump(mode="json")
        handles.register(members.model_dump(mode="json"))
        area = tools.call(
            ctx, "inclusion.source", {"evidence_ref": handles.decode("E2.member1.area_source")}
        )
        assert area.status == "ok", area.error
        prediction = tools.call(ctx, "inclusion.predictive", {"job_id": job["id"], "kind": "prior"})
        assert prediction.status == "ok" and prediction.data["value"]["status"] == "not_performed"
        assert not {"inclusion_input_id", "content_result_id"} & set(
            tools.tools["inclusion.members"].input.model_fields
        )
        job["status"] = "stopped"
        blocked = tools.call(ctx, "inclusion.result", {"job_id": job["id"]})
        assert blocked.error.code == "insufficient_evidence"
        assert len(calls) == 5
    finally:
        tools.close()
