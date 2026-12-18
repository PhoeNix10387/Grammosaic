"""Persisted reduction tool flow on synthetic sources, without a model client."""

# ruff: noqa: F401,F811
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.types import Invocation
from grammosaic.assistant.workflows.tool_feedback import compact
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.research_journey import journey
from tests.fixtures.workspace import clients, op


def test_saved_reduction_tools_continue_with_ordinary_processing(journey, monkeypatch):
    f = journey
    f.runtime = f.a.app.state.assistant
    row = f.runtime.store.command(
        f.owner,
        f.research["id"],
        "start",
        StartTask(
            **op(
                expected_version=f.research["version"],
                question="Try PCA and keep its first axis, then convert its unit.",
            )
        ),
    )
    f.runtime.store.write(row["id"], row["generation"], "progress", {}, status="running")
    tools = ResearchTools(f.service, f.config)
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
    before_fit = f.service.get(f.owner, f.research["id"])
    fitted = call(
        "materials.transform",
        input_variable_ids=[original["id"], affine["material"]["id"]],
        method={"kind": "reduction", "algorithm": "pca"},
    )["data"]["value"]
    assert len(fits) == 1
    after_fit = f.service.get(f.owner, f.research["id"])
    assert after_fit["products"] == before_fit["products"]
    assert after_fit["bag"] == before_fit["bag"]
    calculation = fitted["reduction"]["id"]
    read = call("workspace.reduction.read", calculation_id=calculation)
    assert read["data"]["value"] == f.service.reduction(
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
    state = f.service.get(f.owner, f.research["id"])
    assert axis["id"] in state["bag"]
    assert "plans" not in state
    converted = call(
        "materials.transform",
        input_variable_ids=[axis["id"]],
        method={"kind": "affine", "multiplier": 2, "offset": 0, "unit": "double score"},
    )["data"]["value"]
    assert len(fits) == 1
    assert converted["product"]["input_variable_ids"] == [axis["measurement"]["id"]]
    assert "plans" not in f.service.get(f.owner, f.research["id"])
