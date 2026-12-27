"""An open R fit delivers a selectable outcome-scale figure from the original CSV."""

import csv
import hashlib
import io

import pytest
from research_methods.models import bayesian_regression as regression

from grammosaic.research.code_views import read_view
from tests.fixtures.workspace import clients, create, op  # noqa: F401


@pytest.mark.parametrize("family", ["bernoulli", "gaussian", "ordinal"])
def test_regression_delivery_from_open_code(clients, tmp_path, family):  # noqa: F811
    client, _, _ = clients
    research = create(client)
    root = f"/api/researches/{research['id']}"
    prior = regression.GaussianPrior(center=0, sd=1)
    outcomes = {
        "bernoulli": (
            regression.BernoulliLogit(variable_id="y", codes={"absent": 0, "present": 1}),
            ["absent", "present"],
        ),
        "gaussian": (regression.GaussianIdentity(variable_id="y", unit="mm"), [12.0, 18.0]),
        "ordinal": (
            regression.OrdinalLogit(variable_id="y", levels=["low", "medium", "high"]),
            ["low", "medium", "high"],
        ),
    }
    outcome, values = outcomes[family]
    languages = [f"L{i:02}" for i in range(30)]
    x = regression.ContinuousTerm(
        variable_id="x", kind="continuous", unit="years", scale=regression.WeightedSD(), prior=prior
    )
    path = regression.freeze_regression_input(
        tmp_path / "input.json",
        outcome=outcome,
        outcomes={k: values[i % len(values)] for i, k in enumerate(languages)},
        rows=[dict(language_object_key=k, values={"x": i}) for i, k in enumerate(languages)],
        terms=[x],
        intercept_prior=prior,
    )
    response = client.post(
        root + "/code-runs",
        json=op(
            language="r",
            title="合成结果交付",
            timeout_seconds=120,
            inputs={"frozen": path.read_text()},
            code="""
source(Sys.getenv("RESEARCH_METHODS_R"))
source(Sys.getenv("RESEARCH_REGRESSION_R"))
source(Sys.getenv("WORKBENCH_REGRESSION_R"))
writeLines(jsonlite::read_json("input.json")$frozen, "frozen.json")
fit <- fit_regression_input(read_regression_input("frozen.json"))
x <- fit$observed_design
x[,"beta:x"] <- x[,"beta:x"] + 1
result <- regression_responses(fit, list(原样本=NULL, 增加一个标准差=x), reference="原样本", n=24)
write_regression_views(result,"合成测量")
""",
        ),
    )
    assert response.status_code == 200, response.text
    run = response.json()
    assert run["status"] == "succeeded", run.get("stderr")
    artifacts = {a["name"]: a for a in run["artifacts"]}
    status = client.get(artifacts["regression-diagnostics.json"]["url"]).json()
    assert status["input_sha256"] == hashlib.sha256((path.read_text() + "\n").encode()).hexdigest()
    assert status["seed"] == 1 and status["draws"] == 24
    assert status["numerics"]["solver_ok"] is True
    assert status["solver_status"] in {"ok", "warning", "unknown"}
    reading = client.get(root + "/code-runs/" + run["id"] + "/results/regression.science.json")
    assert reading.status_code == 200, reading.text
    assert not reading.json()["unreadable"]
    estimates = reading.json()["items"]
    assert len(estimates) == (9 if family == "ordinal" else 3)
    assert all(
        item["diagnostics"][0]["source"]["artifact_name"] == "regression-diagnostics.json"
        for item in estimates
    )
    assert all("地理相关性" not in entry["scope"] and "语系" not in entry["scope"]
               for entry in estimates)
    assert {len(e["references"]) for e in estimates} == ({2} if family == "ordinal" else {1})
    for kind in ("response", "difference"):
        name = f"regression-{kind}"
        item = artifacts[name + ".view.json"]
        assert item["view"] and item["view"]["primary"] == (kind == "difference"), item
        rows = list(csv.DictReader(io.StringIO(client.get(artifacts[name + ".csv"]["url"]).text)))
        expected = {
            "bernoulli": ["present"],
            "gaussian": ["y"],
            "ordinal": ["low", "medium", "high"],
        }
        assert list(dict.fromkeys(r["outcome_component"] for r in rows)) == expected[family]
        assert rows[0]["languages"] == "30"
        assert rows[0]["solver_status"] == status["solver_status"]
        assert rows[0]["diagnostics"] == "regression-diagnostics.json"
        assert ("mm" if family == "gaussian" else "%" if kind == "response" else "百分点") in rows[
            0
        ]["quantity"]
        service = client.app.state.research
        owner = client.get("/api/auth/me").json()["id"]
        view = read_view(service, owner, research["id"], run["id"], item["name"])
        assert len(view.selections) == len(rows)
        assert view.selections[0].sources[0].artifact_name == name + ".csv"
