"""Exercise held-out identities in the workbench's free and host-scored paths."""

import csv
import hashlib
import json
from random import Random
from types import SimpleNamespace

import numpy as np
from research_methods.blind_prediction import PredictionStudy
from research_methods.evaluation import PredictionTask, Scores, compare_scores

from grammosaic.research import assessment, code
from grammosaic.research.prediction_views import write_score_comparison
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def test_point_table_distinguishes_equal_looking_keys_and_observations(tmp_path):
    task = PredictionTask("event", "code", "society", "leave_one_out", "observed")
    points = [
        dict(key=key, y=key, fold=("block", key), log_score=-1, diagnostic="verified")
        for key in (np.int64(1), "1")
    ]
    original = Scores(task, points, "saved")
    changed = Scores(task, [dict(p, fold=i) for i, p in enumerate(points)], "saved")
    write_score_comparison(
        compare_scores(original, {"changed": changed}),
        baseline="original",
        title="对照",
        directory=tmp_path,
    )
    with (tmp_path / "evaluation-points.csv").open() as stream:
        typed = [json.loads(r["observation_json"]) for r in csv.DictReader(stream)]
    assert typed == [
        dict(observation_key=key, observed=key, fold=["block", key], candidate_fold=i)
        for i, key in enumerate([1, "1"])
    ]


def test_csv_missing_fold_never_calls_fit_and_valid_scores_keep_their_evidence(clients):
    client = clients[0]
    ctx = client.app.state.research, client.get("/api/auth/me").json()["id"], create(client)["id"]
    script = r"""
from io import StringIO
import math
import pandas as pd
from research_methods.evaluation import PredictionTask, Scores, refit_folds, compare_scores
from grammosaic.research.prediction_views import write_score_comparison

task = PredictionTask("y", "binary", "society", "leave_one_out", "observed")
y = {"a": 1, "b": 0, "c": 1}
called = []
def fit(x, observed):
    called.append(set(observed))
    return observed
def refit(folds):
    return refit_folds(
        dict.fromkeys(y, 0), y, folds, task=task, fit=fit,
        predict=lambda m, x: {k: m.get(k, .5) for k in x},
        log_score=lambda p, v: math.log(p if v else 1-p))

folds = pd.read_csv(StringIO("id,fold\na,\nb,1\nc,2\n")).set_index("id")["fold"]
for invalid in (folds.to_dict(), folds.astype("Int64"), folds.fillna("")):
    try:
        refit(invalid)
    except ValueError as error:
        assert "fold" in str(error)
    else:
        raise AssertionError("Accepted a missing holdout")
assert not called
scores, parts = refit(folds.fillna(0))
assert len(parts) == 3 and all(len(train) == 2 for train in called)
saved = Scores.from_loo(dict(pareto_k_threshold=.7, pointwise=[
    dict(observation_key=k, y=y[k], elpd_loo=-math.log(2), pareto_k=.1, r_eff=.8)
    for k in reversed(y)]), task=task)
result = compare_scores(saved, {"refit": scores})
assert result["comparisons"]["refit"]["total"] == 0
write_score_comparison(result, baseline="saved", title="Held-out scores")
"""
    run = code.execute(
        *ctx, code.CodeCommand(**op(title="外部折号验证", language="python", code=script))
    )
    assert run.status == "succeeded", (run.error, run.stderr)
    path, _ = code.read_artifact(*ctx, run.id, "evaluation-points.csv")
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    assert [r["observation_key"] for r in rows] == list("cba")
    assert [float(r["candidate_fold"]) for r in rows] == [2, 1, 0]
    for row in rows:
        assert row["evaluation_unit"] == "society"
        assert row["candidate_training_units"] == "2"
        assert row["candidate_test_units"] == "1"
        assert row["candidate_train_test_overlap"] == "0"
        assert row["baseline_train_test_overlap"] == ""
        assert row["baseline_r_eff"] == "0.8" and row["candidate_r_eff"] == ""


def test_assessment_hides_row_order_and_lineage_even_on_a_sorted_frame(monkeypatch, tmp_path):
    spec = dict(
        kind="numeric", available="at_prediction", relation="distinct", rationale="Field work"
    )
    study = PredictionStudy(
        unit="unit",
        target="y",
        kind="categorical",
        levels=[0, 1],
        seed=9,
        auxiliaries=[
            dict(spec, name="a", sources=["b"]),
            dict(spec, name="b", sources=["a"]),
            dict(spec, name="c", sources=["a"]),
            dict(spec, name="d", sources=["absent"]),
        ],
        designs=[dict(name="blocks", blocks=["block"])],
        strategy="fixed",
    )
    records = [
        dict(unit=f"unit-{i}", y=i // 10, block=i % 2, c=i // 10, d=i // 10) for i in range(20)
    ]
    calls = []

    def worker(root, run, request, invoke, *, model=None):
        calls.append(request)
        assert set(request) == {"phase", "task", "seed", "rows"}
        assert request["task"]["candidates"] == {}
        if request["phase"] == "fit":
            return dict(selected=[]), b"model"
        assert model == b"model"
        assert request["rows"] == [dict(x={}, id=str(i)) for i in range(10)]
        ranks = list(range(10))
        Random(request["seed"]).shuffle(ranks)
        return {str(i): [int(r < 5), int(r >= 5)] for i, r in enumerate(ranks)}, None

    monkeypatch.setattr(assessment, "_anonymized", worker)

    def run(frame, folder):
        calls.clear()
        data = json.dumps(frame).encode()
        source = SimpleNamespace(
            name="observed", kind="upload", format="json", sha256=hashlib.sha256(data).hexdigest()
        )
        request = SimpleNamespace(title="遮盖检验", assessment=study, resolved_files=(source,))
        out = folder / "work" / "outputs"
        out.mkdir(parents=True)
        assessment.evaluate(folder, request, None, order_seed="host-study", frame=data)
        design = json.loads((out / "assessment.design.json").read_bytes())
        assert design["excluded"]["c"] == ["unresolved_upstream"]
        assert design["excluded"]["d"] == ["unresolved_source"]
        return calls.copy(), json.loads((out / "assessment-1.json").read_bytes())["folds"]

    requests, folds = run(records, tmp_path / "sorted")
    reversed_calls, reversed_folds = run(records[::-1], tmp_path / "reversed")
    assert requests == reversed_calls
    for fold, reversed_fold in zip(folds, reversed_folds, strict=True):
        assert fold["summary"]["loss_paired"] > 0
        for phase in ["train", "test"]:
            assert fold[phase] == [19 - p for p in reversed_fold[phase]]
    changed = [dict(r, y=1 - r["y"]) if i in folds[0]["test"] else r for i, r in enumerate(records)]
    altered_calls, _ = run(changed, tmp_path / "changed")
    assert requests[:2] == altered_calls[:2]
