"""Persisted reduction tool flow on synthetic sources, without a model client."""

# ruff: noqa: F401,F811
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.types import Invocation
from grammosaic.assistant.workflows.tool_feedback import compact
from tests.fixtures.assistant.actions import start
from tests.fixtures.data.derived_preparation import derived_preparation
from tests.fixtures.data.preparation import sources
from tests.fixtures.research_journey import journey
from tests.fixtures.workspace import clients, op


def test_saved_reduction_tools_continue_with_ordinary_processing(journey, monkeypatch):
    f = journey
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.data.measurements.store import content_reference
    from grammosaic.research.measurement_interpretations import SourceMeasurementReading
    from tests.fixtures.data.measurement_readings import selected_readings

    definitions = selected_readings(f.config.data_root, ["dplace:X1"])["measurements"]

    def source_read(service, identifier):
        definition = definitions[identifier]
        interpretation = default_interpretation(definition)
        return SourceMeasurementReading(
            measurement=definition,
            measurement_ref=content_reference(definition),
            interpretations=[interpretation],
            interpretation_refs=[content_reference(interpretation)],
        )

    monkeypatch.setattr("grammosaic.research.measurement_interpretations.source_read", source_read)
    monkeypatch.setattr(f.service.research, "exploration_assets", lambda: f.assets)
    f.runtime = f.a.app.state.assistant
    row = start(f, "Try PCA and keep its first axis, then convert its unit. Do not adopt a plan.")
    f.runtime.store.write(row["id"], row["generation"], "progress", {}, status="running")
    tools = ResearchTools(f.service.research, f.config)
    ctx = Invocation(
        f.owner,
        f.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    fits = []
    from grammosaic.data.exploration import reductions

    original_fit = reductions.fit_reduction

    def fit(*args, **kwargs):
        fits.append(kwargs["calculation_id"])
        return original_fit(*args, **kwargs)

    monkeypatch.setattr(reductions, "fit_reduction", fit)

    def call(name, **kwargs):
        arguments = kwargs if not name.startswith("materials.") else op(**kwargs)
        result = tools.call(ctx, name, arguments).model_dump(mode="json")
        assert result["status"] == "ok", result.get("error")
        return result

    measurement = {key: f.variables.cards["dplace:X1"][key] for key in ("id", "sha256")}
    original = call("workspace.bag.add", variables=[measurement])["data"]["value"]["materials"][0]
    affine = call(
        "materials.transform",
        input_variable_ids=[original["id"]],
        method={"kind": "affine", "multiplier": 2, "offset": 1, "unit": "synthetic"},
    )["data"]["value"]
    before_fit = f.service.research.get(f.owner, f.research["id"])
    fitted = call(
        "materials.transform",
        input_variable_ids=[original["id"], affine["material"]["id"]],
        method={"kind": "reduction", "algorithm": "pca"},
    )["data"]["value"]
    assert len(fits) == 1
    after_fit = f.service.research.get(f.owner, f.research["id"])
    assert after_fit["products"] == before_fit["products"]
    assert after_fit["bag"] == before_fit["bag"]
    calculation = fitted["reduction"]["id"]
    read = call("workspace.reduction.read", calculation_id=calculation)
    assert read["data"]["value"] == f.service.research.reduction(
        f.owner, f.research["id"], calculation
    ).model_dump(mode="json")
    repeated = tools.call(ctx, "workspace.reduction.read", {"calculation_id": calculation})
    assert repeated.status == "ok"
    assert repeated.result_ref == read["result_ref"]
    projected = compact(read)
    assert "scores" not in projected["data"]["value"]
    assert projected["data"]["value"]["components"] == read["data"]["value"]["components"]
    score_read = tools.call(
        ctx, "evidence.result", projected["detail_reads"]["scores"]["arguments"]
    )
    assert score_read.status == "ok"
    assert score_read.data["value"] == read["data"]["value"]["scores"]
    assert read["data"]["value"]["observations"]  # Original data remain in the saved artifact.
    selected = call(
        "materials.reduction.select",
        calculation_id=calculation,
        components=[1],
    )["data"]["value"]
    axis = selected["materials"][0]
    state = f.service.research.get(f.owner, f.research["id"])
    assert axis["id"] in state["bag"]
    assert state["plans"] == []
    converted = call(
        "materials.transform",
        input_variable_ids=[axis["id"]],
        method={"kind": "affine", "multiplier": 2, "offset": 0, "unit": "double score"},
    )["data"]["value"]
    assert len(fits) == 1
    assert converted["product"]["input_variable_ids"] == [axis["measurement"]["id"]]
    assert f.service.research.get(f.owner, f.research["id"])["plans"] == []
