"""Fold isolation is exercised with the ordinary workspace, file resolution and scoring host."""

import json
from uuid import uuid4

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research import code, code_environment, code_results
from grammosaic.research.files import save_upload
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create

SCRIPT = r"""
from pathlib import Path
import json
from grammosaic.research.prediction_worker import run_worker
assert not (Path("outputs")/"prior").exists()
assert json.load(open("files.json")) in [[],[dict(name="model",path="/work/files/model")]]
assert not Path("files/observations").exists()
assert not Path("../files/observations").exists()
assert not Path("/work/scripts/raw.csv").exists()
assert not Path("prior").exists()
Path("prior").write_text("cannot pass across folds")
Path("outputs/prior").write_text("cannot pass across phases")
def fit(rows,task):
    assert all("y" in r and "private" not in str(r) for r in rows)
    assert len(rows)==4 and len({r["groups"]["language"] for r in rows})==2
    assert all(set(r["x"])=={"x","noise"} for r in rows)
    correct={k:sum((str(int(r["x"][k]))==r["y"]) for r in rows) for k in task["candidates"]}
    pick=max(correct,key=correct.get)
    return {"selected":pick},[pick],dict(training_rows=len(rows),candidates=correct)
def predict(model,rows,task):
    assert all("y" not in r and "groups" not in r for r in rows)
    assert set(task["candidates"])=={model["selected"]}
    assert all(set(r["x"])=={model["selected"]} for r in rows)
    return {r["id"]:[1-r["x"][model["selected"]],r["x"][model["selected"]]] for r in rows}
run_worker(fit,predict)
"""


def study(**changes):
    x = dict(
        kind="numeric",
        rationale="independent coding",
        available="at_prediction",
        relation="distinct",
    )
    return (
        dict(
            target="y",
            unit="unit",
            kind="categorical",
            levels=["0", "1"],
            strategy="training_selection",
            designs=[dict(name="area", blocks=["area"])],
            audit=["language"],
            auxiliaries=[
                dict(x, name="x"),
                dict(x, name="noise"),
                dict(x, name="alias", sources=["y"]),
                dict(x, name="later", available="later"),
            ],
        )
        | changes
    )


@pytest.fixture
def experiment(clients, tmp_path):
    c = clients[0]
    ctx = c.app.state.research, c.get("/api/auth/me").json()["id"], create(c)["id"]
    stage = tmp_path / "observations.csv"
    stage.write_text(
        "unit,area,language,y,x,alias,later,noise\n"
        + "".join(
            f"private{i},{i % 2},private-{i // 4},{i // 2 % 2},{i // 2 % 2},{i // 2 % 2},A,0\n"
            for i in range(8)
        )
    )
    with stage.open("rb") as stream:
        saved = save_upload(*ctx, stream, stage.name, "data", uuid4().hex)

    def execute(**opts):
        settings = dict(
            title="Held-out predictions",
            operation_id=uuid4().hex,
            language="python",
            timeout_seconds=60,
            code=SCRIPT,
            assessment=study(),
            files=[dict(name="observations", kind="upload", file_id=saved["id"])],
        )
        return code.execute(*ctx, code.CodeCommand(**(settings | opts)))

    return ctx, execute


def test_worker_surfaces_and_exact_repeat(experiment):
    ctx, execute = experiment
    run = execute()
    assert run.status == "succeeded", (run.error, run.stderr)
    assert all(a.name != "prior" and not a.view_error for a in run.artifacts)
    item = code_results.read_results(*ctx, run.id, "assessment.science.json").items[0]
    assert item.values["point"] == 0.5 and item.values["supported"] == 8
    assert item.values["shared_0"] == 8
    assert "探索" in item.scope
    assert len(item.references) == 4
    assert next(r.row_indices for r in item.relations if r.role == "overlap")
    path, _ = code.read_artifact(*ctx, run.id, "assessment-1.json")
    decisions = json.loads(path.read_bytes())
    assert all(
        d["selected"] == ["x"] and d["decisions"]["training_rows"] == 4 for d in decisions["folds"]
    )
    assert all(d["train"] and d["state_sha256"] for d in decisions["folds"])
    again = execute(code=None, assessment=None, files=[], repeat_run_id=run.id)
    assert again.status == "succeeded", (again.error, again.stderr)
    assert run.assessment == again.assessment
    original = code_environment.describe(*ctx, run.id)
    assert original["invocation"]["assessment"]["strategy"] == "training_selection"
    assert {a.name: a.sha256 for a in run.artifacts} == {a.name: a.sha256 for a in again.artifacts}
    with pytest.raises(InvalidInputError, match="no inline"):
        execute(inputs={"labels": ["all values"]})


def test_error_in_one_fold_retains_every_held_out_unit(experiment):
    ctx, execute = experiment
    run = execute(
        code=SCRIPT.replace(
            "def fit(rows,task):", "def fit(rows,task):\n    assert task['seed']!=0"
        )
    )
    assert run.status == "succeeded", (run.error, run.stderr)
    item = code_results.read_results(*ctx, run.id, "assessment.science.json").items[0]
    assert item.values["failed_folds"] == 1 and item.restricted
    assert item.values["test"] == 8 and item.values["supported"] == 4
    assert item.values["baseline_supported"] == 8
    assert item.values["loss_paired"] == 0
    assert any("失败" in d.message for d in item.diagnostics)


def test_selection_cannot_restore_a_blocked_candidate(experiment):
    ctx, execute = experiment
    failed = execute(code=SCRIPT.replace("},[pick],", "},['later'],"))
    assert failed.status == "failed"
    assert "released" in failed.error
    assert not any(a.name == "assessment.view.json" for a in failed.artifacts)
    path, _ = code.read_artifact(*ctx, failed.id, "assessment-1.json")
    assert len(json.loads(path.read_bytes())["folds"]) == 2


def test_r_worker_receives_only_two_anonymous_phases(experiment):
    ctx, execute = experiment
    script = r"""
source(Sys.getenv("WORKBENCH_PREDICTION_R"))
fit <- function(rows,task) {
  stopifnot(!file.exists("files/observations"), !file.exists("files/model"), length(rows)==4)
  list(model=list(name="x"),selected="x",decisions=list(algorithm="one column"))
}
predict <- function(model,rows,task) {
  stopifnot(!file.exists("files/observations"),length(rows)==4)
  out <- list()
  for (r in rows) {
    stopifnot(is.null(r$y), is.null(r$groups), identical(names(r$x),model$name))
    v <- r$x[[model$name]]
    out[[r$id]] <- c(1-v,v)
  }
  out
}
run_worker(fit,predict)
"""
    run = execute(code=script, language="r")
    assert run.status == "succeeded", (run.error, run.stderr)
    result = code_results.read_results(*ctx, run.id, "assessment.science.json").items[0]
    assert result.values["point"] == 0.5 and result.values["supported"] == 8


def test_all_phases_share_a_single_clock(experiment):
    _, execute = experiment
    delayed = SCRIPT.replace("from pathlib", "import time\ntime.sleep(0.38)\nfrom pathlib")
    # Two train/predict pairs take at least 1.52s, even when the workers start instantly.
    result = execute(code=delayed, timeout_seconds=1)
    assert result.status == "timed_out"
    assert not any(a.name == "assessment.science.json" for a in result.artifacts)
