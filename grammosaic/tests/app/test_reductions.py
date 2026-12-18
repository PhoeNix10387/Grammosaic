"""One saved decomposition feeds both research readers and mounted script input."""

import numpy as np
import pytest

from tests.fixtures.code_measurement_journey import freeze_input
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.research_journey import journey as journey  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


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
    assert "plans" not in state and state["reductions"] == [result["reduction"]]
    summary = result["reduction"]
    fit = ok(f.a.get(f.root + "/reductions/" + summary["id"]))
    assert summary["component_count"] == len(fit["components"]) == 2
    assert summary["outputs"] == []
    assert fit["counts"]["fitted"] == 4
    return originals, state, fit


def test_saved_components_reach_frozen_input_without_refitting(journey, monkeypatch):
    f = journey
    originals, state, fit = fitted(f)
    calculation_path = f.root + "/reductions/" + fit["id"]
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
    assert "plans" not in current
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

    from grammosaic.data.exploration import reductions

    monkeypatch.setattr(
        reductions, "fit_reduction", lambda *a, **k: pytest.fail("Do not refit a saved reduction")
    )

    response = next(m for m in state["materials"] if m["measurement"] == originals[0])
    component = selected["materials"][1]
    rows = freeze_input(f, response, component)
    assert {r["society_key"].split(":")[-1] for r in rows} == {"s1", "s3", "s4", "s5"}
    for row in rows:
        key = row["society_key"].split(":")[-1]
        assert row["values"][component["id"]] == pytest.approx(expected[key])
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
    assert "plans" not in current
