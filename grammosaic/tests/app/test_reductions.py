"""One saved decomposition feeds both research readers and real synthetic model input."""

from types import SimpleNamespace

import numpy as np
import pytest

from tests.fixtures.data.derived_preparation import (
    derived_preparation as derived_preparation,  # noqa: F401
)
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.modeling.additive import reader_and_spec
from tests.fixtures.research_journey import journey as journey  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op, plan_content


@pytest.fixture(autouse=True)
def synthetic_source_stage(journey, monkeypatch):
    """Adapt retained synthetic sources; keep adopted values and numerical stages real."""
    from grammosaic.data.exploration.measurement_reading import load_measurement

    research = journey.service.research
    monkeypatch.setattr(
        research.evidence,
        "foundation",
        SimpleNamespace(definition=lambda identity: load_measurement(journey.assets, identity)),
        raising=False,
    )
    monkeypatch.setattr(
        journey.assets, "definition", research.evidence.foundation.definition, raising=False
    )
    monkeypatch.setattr(
        journey.assets,
        "connections",
        SimpleNamespace(profiles=lambda source: [{"collection_id": "sample"}]),
        raising=False,
    )
    monkeypatch.setattr(
        journey.assets,
        "source_details",
        lambda identity: {"society_collections": ["sample"]},
        raising=False,
    )
    monkeypatch.setattr(research, "exploration_assets", lambda: journey.assets)

    def prepare_retained_sources(assets, identifiers, *, context_directory, **kwargs):
        from grammosaic.data.samples.analysis_wide import prepare_analysis_wide

        # Carry the application's frozen adoption and saved products unchanged into
        # the retained-source reader; FoundationData preparation has separate tests.
        assert assets is journey.assets
        header, table = prepare_analysis_wide(
            assets.manifest["data_root"],
            identifiers,
            catalog=journey.catalog,
            read_assets=assets,
            **kwargs,
        )
        return header, table, journey.catalog

    monkeypatch.setattr(
        "grammosaic.data.samples.foundation_preparation.prepare_foundation_wide",
        prepare_retained_sources,
    )


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def fitted(f):
    originals = [
        {"id": i, "sha256": f.variables.cards[i]["sha256"]} for i in ("grambank:Y1", "dplace:X1")
    ]
    state = ok(f.a.post(f.root + "/bag", json={"variables": originals}))
    x = next(v for v in state["materials"] if v["measurement"] == originals[1])
    path = f.root + "/materials/transform"
    first = ok(
        f.a.post(
            path,
            json=op(
                input_variable_ids=[x["id"]],
                method={"kind": "numeric", "function": "ln"},
            ),
        )
    )
    request = op(
        input_variable_ids=[x["id"], first["material"]["id"]],
        method={"kind": "reduction", "algorithm": "pca"},
        name="Synthetic dimensions",
    )
    result = ok(f.a.post(path, json=request))
    assert ok(f.a.post(path, json=request)) == result
    state = ok(f.a.get(f.root))
    assert state["trial"] is None and state["products"] == [first["product"]]
    assert state["plans"] == [] and state["reductions"] == [result["reduction"]]
    summary = result["reduction"]
    fit = ok(f.a.get(f.root + "/reductions/" + summary["id"]))
    assert summary["component_count"] == len(fit["components"]) == 2
    assert summary["outputs"] == []
    assert fit["counts"]["fitted"] == 4
    return originals, state, fit


def test_saved_components_reach_formal_input_without_refitting(journey, monkeypatch):
    f = journey
    originals, state, fit = fitted(f)
    calculation_path = f.root + "/reductions/" + fit["id"]
    svd = np.linalg.svd
    monkeypatch.setattr(
        np.linalg, "svd", lambda *a, **k: pytest.fail("Saved fit must not be refitted")
    )
    body = op(components=[2, 1])
    selected = ok(f.a.post(calculation_path + "/materials", json=body))
    assert ok(f.a.post(calculation_path + "/materials", json=body)) == selected
    current = ok(f.a.get(f.root))
    axes = current["reductions"][0]["outputs"]
    assert [p["component"] for p in axes] == [2, 1]
    assert [v["measurement"] for v in selected["materials"]] == [p["measurement"] for p in axes]
    assert current["plans"] == []
    again = ok(f.a.post(calculation_path + "/materials", json=op(components=[1])))
    assert again["materials"] == selected["materials"][1:]
    assert len(ok(f.a.get(f.root))["products"]) == 3
    assert ok(f.a.get(f.root))["reductions"][0]["outputs"] == axes
    axis = axes[1]["measurement"]
    saved = ok(f.a.get(f.root + "/transforms/" + axis["id"]))
    assert saved["fixed_parameters"]["calculation_id"] == fit["id"]
    assert saved["fixed_parameters"]["component"] == 1
    assert saved["definition"]["value_domain"]["unit"] == "dimensionless"
    expected = {
        row["object_id"]: row["value"] for row in saved["observations"] if row["status"] == "usable"
    }
    for row in saved["observations"]:
        assert list(row["raw_record"]["inputs"]) == fit["request"]["input_variable_ids"]
    other = ok(f.a.post("/api/researches", json=op(title="Other")))
    assert f.a.get(f"/api/researches/{other['id']}/reductions/{fit['id']}").status_code == 404
    assert f.b.get(calculation_path).status_code == 404
    assert (
        f.a.post(
            calculation_path + "/materials",
            json=op(components=[99]),
        ).status_code
        == 400
    )

    # Input construction legitimately checks model-matrix rank with SVD.
    # Only the separate saved reduction must remain fixed thereafter.
    monkeypatch.setattr(np.linalg, "svd", svd)
    from grammosaic.data.exploration import reductions

    monkeypatch.setattr(
        reductions, "fit_reduction", lambda *a, **k: pytest.fail("Do not refit a saved reduction")
    )

    _, template = reader_and_spec(["continuous"])
    plan = ok(
        f.a.post(
            f.root + "/plans",
            json=op(
                title="One selected component",
                variables=[
                    next(v for v in current["materials"] if v["measurement"] == originals[0])
                ],
                definition={
                    "y_id": "grambank:Y1",
                    "y_codes": {"Y1-0": 0, "Y1-1": 1},
                    "intercept_prior": template.intercept_prior.model_dump(mode="json"),
                    "parameters": template.parameters.model_dump(mode="json"),
                },
            ),
        )
    )
    axis_material = again["materials"][0]
    representation = {
        "kind": "continuous",
        "variable_id": axis["id"],
        "representation_reason": "Saved PCA component",
        "unit": "dimensionless",
        "scale": {"kind": "language_weighted_sd"},
        "prior": {"center": 0, "sd": 1},
    }
    adopted = ok(
        f.a.patch(
            f.root + "/plans/" + plan["id"],
            json=op(
                expected_version=plan["version"],
                **plan_content(
                    plan,
                    variables=[*plan["variables"], axis_material],
                    definition={**plan["definition"], "terms": [representation]},
                ),
            ),
        )
    )
    path = f.root + "/plans/" + plan["id"]
    prep = ok(f.a.post(path + "/prepare", json=op(expected_version=adopted["version"])))
    f.service.research.preparations._execute(prep["id"], 1, f.assets)
    assert ok(f.a.get(f.root + "/preparations/" + prep["id"]))["status"] == "ready"
    compiled = ok(
        f.a.post(path + "/compile", json=op(expected_version=ok(f.a.get(path))["version"]))
    )
    relationships = f.root + "/relationships"
    started = ok(
        f.a.post(
            relationships + "/plans/" + compiled["id"] + "/start",
            json=op(expected_revision=compiled["revision"]),
        )
    )
    f.service.work(started["job"]["id"], 1)
    job = ok(f.a.get(relationships + "/jobs/" + started["job"]["id"]))
    assert job["status"] == "ready", job
    rows = ok(
        f.a.post(
            relationships + "/inputs/" + job["id"] + "/contributions",
            json={"input_id": job["input_id"]},
        )
    )["rows"]
    assert {r["original_society_id"] for r in rows} == {"s1", "s3", "s4", "s5"}
    for row in rows:
        assert row["values"][axis["id"]] == pytest.approx(expected[row["original_society_id"]])
    assert ok(f.a.get(calculation_path)) == fit
    assert ok(f.a.get(f.root + "/transforms/" + axis["id"])) == saved


def test_late_component_selection_preserves_new_view(journey, monkeypatch):
    from grammosaic.data.exploration import reductions

    f = journey
    _, state, fit = fitted(f)
    materialize = reductions.component_product
    view = {**state["view"], "center": "candidates"}

    def during_projection(*args):
        ok(f.a.put(f.root + "/view", json=op(expected_version=state["view_version"], view=view)))
        return materialize(*args)

    monkeypatch.setattr(reductions, "component_product", during_projection)
    selected = ok(
        f.a.post(
            f.root + "/reductions/" + fit["id"] + "/materials",
            json=op(components=[1]),
        )
    )
    current = ok(f.a.get(f.root))
    assert current["view"] == view
    assert selected["products"][0]["estimation_scope"] == fit["request"]["scope"]
    assert current["plans"] == []
