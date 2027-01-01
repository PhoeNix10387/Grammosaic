"""Fold isolation is exercised with the ordinary workspace, file resolution and scoring host."""

import csv
import json
from uuid import uuid4

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research import code, code_environment, code_results
from grammosaic.research.files import save_upload
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, edit_payload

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


def test_worker_surfaces_and_exact_repeat(experiment, clients):
    from io import BytesIO
    from zipfile import ZipFile

    from grammosaic.research import code_handover

    ctx, execute = experiment
    run = execute()
    assert run.status == "succeeded", (run.error, run.stderr)
    with ZipFile(BytesIO(code_handover.bundle(*ctx, run.id))) as z:
        manifest = json.loads(z.read("manifest.json"))
        assert "argv" not in manifest["command"]
        assert "原研究" in manifest["missing"][0]["reason"]
    assert code_environment.execution_record(*ctx, run.id).rebuild.assessment_seed == (
        run.assessment.seed
    )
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
    # A later revision must not change the host's phase-specific row mappings.
    client = clients[0]
    url = f"/api/researches/{ctx[2]}"
    renamed = edit_payload(client.get(url).json(), title="Edited after evaluation")
    assert client.patch(url, json=renamed).status_code == 200
    again = execute(code=None, assessment=None, files=[], repeat_run_id=run.id)
    assert again.status == "succeeded", (again.error, again.stderr)
    assert run.assessment == again.assessment
    original = code_environment.describe(*ctx, run.id)
    assert original["invocation"]["assessment"]["strategy"] == "training_selection"
    assert {a.name: a.sha256 for a in run.artifacts} == {a.name: a.sha256 for a in again.artifacts}
    with pytest.raises(InvalidInputError, match="no inline"):
        execute(inputs={"labels": ["all values"]})


def test_progress_tracks_actual_folds_per_design_without_exposing_rows(
    experiment, monkeypatch, tmp_path,
):
    import shutil
    import subprocess

    from grammosaic.research import assessment, code_progress

    ctx, execute = experiment
    publish = assessment._progress
    seen = {}
    current = None

    def watch(root, marker, data):
        nonlocal current
        publish(root, marker, data)
        if marker == ".current-case.json":
            current, total = data
            assert total == 2
            assert code_progress.reported(root).stage == "prepare"
        elif data["stage"] == "validate":
            update = code_progress.reported(root)
            seen.setdefault(current, []).append((update.completed, update.total))

    monkeypatch.setattr(assessment, "_progress", watch)
    designs = [dict(name=name, blocks=[name]) for name in ("area", "language")]
    # Language-blocked folds and area-blocked folds need not contain the same
    # number of distinct training languages.
    criterion = 'len({r["groups"]["language"] for r in rows})'
    source = SCRIPT.replace(criterion + "==2", criterion + ">=1")
    run = execute(assessment=study(designs=designs), code=source)
    assert run.status == "succeeded", run.error
    # The live coordinator has its own interpreter. Observe every transition
    # in a separate copy rather than relying on polling between fast folds.
    original = code._root(ctx[0], ctx[2], run.id)
    assert code_progress.reported(original).completed == 2
    replay = tmp_path / "progress-check"
    shutil.copytree(original / "files", replay / "files")
    shutil.copyfile(original / "script", replay / "script")
    (replay / "work" / "outputs").mkdir(parents=True)
    assessment.evaluate(
        replay, run, lambda args: subprocess.run(args, env={}).returncode, order_seed="progress",
    )
    assert seen == {1: [(0, 2), (1, 2), (2, 2)], 2: [(0, 2), (1, 2), (2, 2)]}
    assert run.timing.program_ms["validate"] > 0
    assert run.timing.processes == 8


def test_host_blocks_shared_sources_without_exposing_them(experiment, tmp_path):
    ctx, execute = experiment
    with (tmp_path / "observations.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    for i, row in enumerate(rows):
        row["sources"] = json.dumps([f"private-{i}", f"private-source-{max(1, i)}"])
    path = tmp_path / "sources.csv"
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    with path.open("rb") as stream:
        saved = save_upload(*ctx, stream, path.name, "data", uuid4().hex)
    run = execute(
        files=[dict(name="observations", kind="upload", file_id=saved["id"])],
        code=SCRIPT.replace("len(rows)==4", "len(rows)==3").replace(
            'assert all("y" not in r', 'assert all("private" not in str(r) and "y" not in r'
        ),
        assessment=study(designs=[dict(name="area", blocks=["area"], purge_links=["sources"])]),
    )
    assert run.status == "succeeded", (run.error, run.stderr)
    path, _ = code.read_artifact(*ctx, run.id, "assessment-1.json")
    folds = json.loads(path.read_bytes())["folds"]
    assert len(folds) == 2
    for part in folds:
        assert part["selected"] == ["x"]
        assert part["decisions"]["training_rows"] == 3
        assert part["purged"] == [1 if 0 in part["test"] else 0]
    path, _ = code.read_artifact(*ctx, run.id, "assessment.members.csv")
    with path.open() as stream:
        assert [json.loads(r["sources"]) for r in csv.DictReader(stream)] == [
            json.loads(r["sources"]) for r in rows
        ]


@pytest.mark.parametrize("field", ["unit", "y", "language", "x", "alias", "area"])
def test_host_only_link_is_not_a_released_predictor_or_group(field):
    from research_methods.blind_prediction import PredictionStudy

    spec = study(designs=[dict(name="area", blocks=["area"], purge_links=[field])])
    with pytest.raises(ValueError, match="host-only|different variables"):
        PredictionStudy.model_validate(spec)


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


def test_fit_returning_mapping_diagnoses_the_call_instead_of_using_keys(experiment):
    ctx, execute = experiment
    failed = execute(code=SCRIPT.replace(
        'return {"selected":pick},[pick],dict(training_rows=len(rows),candidates=correct)',
        'return dict(model={}, selected=[pick], decisions={})',
    ))
    assert failed.status == "failed"
    assert "return model, selected, decisions" in failed.stderr
    assert "training.json must" not in failed.error
    path, _ = code.read_artifact(*ctx, failed.id, "assessment-1.json")
    assert all(fold["failure"] for fold in json.loads(path.read_bytes())["folds"])


def test_selection_cannot_restore_a_blocked_candidate(experiment):
    ctx, execute = experiment
    failed = execute(code=SCRIPT.replace("},[pick],", "},['later'],"))
    assert failed.status == "failed"
    assert "released" in failed.error
    assert [a.name for a in failed.artifacts] == ["assessment-1.json"]
    assert not failed.recovery_files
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


def test_sealed_fold_keeps_unscored_holdout_separate_from_worker_and_test(experiment, tmp_path):
    ctx, execute = experiment
    path = tmp_path / "observations.csv"
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    for i, row in enumerate(rows):
        row["region"] = "single observation" if i == 0 else "shared"
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    with path.open("rb") as stream:
        saved = save_upload(*ctx, stream, path.name, "data", uuid4().hex)
    run = execute(
        files=[dict(name="observations", kind="upload", file_id=saved["id"])],
        assessment=study(designs=[dict(name="regional", blocks=["area"], within=["region"])]),
        code=SCRIPT.replace("assert len(rows)==4", "assert len(rows) in (3, 4)"),
    )
    assert run.status == "succeeded", (run.error, run.stderr)
    file, _ = code.read_artifact(*ctx, run.id, "assessment-1.json")
    evidence = json.loads(file.read_bytes())
    assert evidence["not_tested"] == {"0": "no_training_peer"}
    fold = next(f for f in evidence["folds"] if 2 in f["test"])
    assert fold["no_training_peer"] == [0]
    assert set(fold["test"]) == {2, 4, 6} and set(fold["train"]) == {1, 3, 5, 7}
    assert all(not f["failure"] for f in evidence["folds"])
    item = code_results.read_results(*ctx, run.id, "assessment.science.json").items[0]
    assert item.values["supported"] == 7 and item.values["not_tested"] == 1


def test_contrast_recovery_runs_on_host_using_only_held_out_predictions(experiment):
    ctx, execute = experiment
    config = study(
        recovery=[
            dict(name="事件占比", event=["1"], weight_by=["language"]),
            dict(
                name="未提供给预测程序的分组",
                group="language",
                comparison=["private-0"],
                reference=["private-1"],
                event=["1"],
            ),
        ]
    )
    run = execute(assessment=config, code=SCRIPT)
    assert run.status == "succeeded", (run.error, run.stderr)
    data = code_results.read_results(*ctx, run.id, "assessment.science.json")
    assert not data.unreadable
    assert len(data.items) == 3 and data.items[1].values["truth"] == 50
    assert data.items[1].values["attempts"] == data.items[1].values["paired"] == 2
    doc, _ = code.read_artifact(*ctx, run.id, "assessment-1-recovery-2.json")
    details = json.loads(doc.read_bytes())
    assert details["original"]["estimate"] == 0
    for check in details["trials"]:
        assert check["masked"] == 4 and check["originals"] == 8
        assert check["methods"]["predicted"]["estimate"] == 0
        assert [r["denominator"] for r in check["methods"]["observed"]["cells"]] == [2, 2]
        assert [r["denominator"] for r in check["methods"]["predicted"]["cells"]] == [4, 4]


def test_common_isolation_covers_alternative_links_without_moving_actual_evidence():
    from types import SimpleNamespace

    from research_methods.holdouts import Holdout, split_records

    from grammosaic.research.assessment import _partition_frame

    source = SimpleNamespace(kind="prediction_frame", provenance={"isolate_with": ["trial"]})
    design = Holdout(name="all assignments", purge_links=["linked_languages"])
    records = [
        dict(
            unit_id=j,
            target=j % 2,
            linked_languages=actual,
            source_works=["source"],
            holdout_links={"linked_languages": common, "source_works": ["additional"]},
        )
        for j, (actual, common) in enumerate(
            [
                (["a"], ["a", "b"]),
                (["b"], ["b"]),
                (["c"], ["c"]),
                (["d"], []),
            ]
        )
    ]
    rows = _partition_frame(records, source, design)
    split = split_records(rows, unit="unit_id", target="target", design=design)
    assert split.ineligible == {3: "unresolved_group:linked_languages"}
    tests = {s.test[0]: s for s in split.partitions}
    assert tests[0].purged == (1,) and tests[1].purged == (0,) and not tests[2].purged
    assert rows[0]["source_works"] == ["source"]
    assert records[0]["linked_languages"] == ["a"]
    assert _partition_frame(records, SimpleNamespace(kind="upload"), design) is records


def test_isolated_folds_keep_nested_script_paths(experiment):
    from grammosaic.research.code_workspace import save_file

    ctx, execute = experiment
    scripts = {
        "fit/main.py": "import helpers.main",
        "helpers/main.py": SCRIPT,
    }
    files = {k: save_file(*ctx, k, text=v)["revision"] for k, v in scripts.items()}
    run = execute(code=None, workspace_snapshot=dict(entry="fit/main.py", files=files))
    assert run.status == "succeeded", (run.error, run.stderr)
    assert code_results.read_results(*ctx, run.id, "assessment.science.json").items[0].values[
        "supported"
    ] == 8
