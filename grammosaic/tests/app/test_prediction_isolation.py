"""Exercise held-out identities in the workbench's free and host-scored paths."""

import csv
import hashlib
import json
import math
from random import Random
from types import SimpleNamespace

import numpy as np
import pytest
from research_methods.blind_prediction import PredictionStudy
from research_methods.evaluation import PredictionTask, Scores, compare_scores, refit_folds
from research_methods.holdouts import Holdout, split_records

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.reply_links import evidence_links
from grammosaic.research import assessment, code
from grammosaic.research.code_views import read_view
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


def test_area_refits_keep_actual_training_sets_and_separate_different_tasks(clients):
    client = clients[0]
    app = client.app.state
    ctx = app.research, client.get("/api/auth/me").json()["id"], create(client)["id"]
    script = r"""
import math
from research_methods.holdouts import Holdout, split_records
from research_methods.evaluation import PredictionTask, refit_folds, compare_scores
from grammosaic.research.prediction_views import write_score_comparison

y = dict(AX=1, AY=1, BX=1, BZ=0, CW=0, CV=0)
rows = [dict(key=k, area=k[0], family=k[1], y=v) for k, v in y.items()]
task = PredictionTask("事件", "二值", "language", "leave_area_out", "六种语言")

def score(blocks, smooth=1):
    split = split_records(rows, unit="key", target="y", audit=["family"],
                          design=Holdout(name="整区", blocks=blocks))
    seen = {}
    def fit(x, observed):
        assert x.keys() == observed.keys()
        return set(x), (sum(observed.values()) + smooth) / (len(x) + 2 * smooth)
    def predict(model, x):
        training, p = model
        seen[tuple(sorted(x))] = training
        return dict.fromkeys(x, p)
    scores, _ = refit_folds(
        dict.fromkeys(reversed(y), 0), y, split, task=task, fit=fit, predict=predict,
        log_score=lambda p, v: math.log(p if v else 1-p))
    assert seen == {
        ("AX", "AY"): {"BZ", "CW", "CV"} | ({"BX"} if len(blocks)==1 else set()),
        ("BX", "BZ"): {"AY", "CW", "CV"} | ({"AX"} if len(blocks)==1 else set()),
        ("CV", "CW"): {"AX", "AY", "BX", "BZ"},
    }
    return scores

permitted = score(["area"])
purged = score(["area", "family"])
other = score(["area", "family"], smooth=2)
write_score_comparison(compare_scores(purged, {"候选": other}),
                       baseline="基准", title="相同条件", prefix="paired")
write_score_comparison(compare_scores(permitted, {"排除同系": purged, "另一平滑": other}),
                       baseline="保留同系", title="不同条件", prefix="separate")
"""
    run = code.execute(
        *ctx, code.CodeCommand(**op(title="整区留出", language="python", code=script))
    )
    assert run.status == "succeeded", (run.error, run.stderr)
    view = read_view(*ctx, run.id, "paired.view.json")
    assert view.chart.kind == "bar" and view.chart.measure.interval is None
    assert "标准误" not in view.description and "共享语系" in view.description
    table, _ = code.read_artifact(*ctx, run.id, "paired.csv")
    with table.open() as stream:
        (estimate,) = csv.DictReader(stream)
    assert "paired_se" not in estimate and estimate["count"] == "6"
    audit, _ = code.read_artifact(*ctx, run.id, "paired-folds.json")
    assert len(json.loads(audit.read_bytes())) == 1
    assert not any(a.name in ("separate.csv", "separate.view.json") for a in run.artifacts)

    tools = ResearchTools(app.research, app.assistant.config)
    context = tools.begin(*ctx[1:])

    def read(**args):
        receipt = tools.call(context, "code.artifact", args)
        assert receipt.status == "ok", receipt
        return receipt.data["value"]

    def item(prefix, key):
        result = read(run_id=run.id, name=prefix + ".science.json", result_keys=[key])["results"]
        assert not result["unreadable"]
        return result["items"][0]

    try:
        pair = item("paired", "候选")
        assert "se" not in pair["values"] and "标准误" not in pair["method"]
        assert "等权" in pair["weighting"]
        assert any("Roberts" in ref["citation"] for ref in pair["references"])
        side = item("separate", "排除同系")
        assert "训练成员不同" in side["scope"] and "point" not in side["values"]
        candidate = read(**side["original"]["read"]["arguments"])["part"]
        assert "training_members" in candidate["differences"] and "refit_support" not in candidate
        base = next(
            r for r in side["relations"] if r["read"]["arguments"]["pointer"] == "/baseline"
        )
        original = read(**base["read"]["arguments"])["part"]
        assert original["count"] == candidate["count"] == 6 and original["name"] == "保留同系"
        assert original["total"] == pytest.approx(math.log((1 / 3) ** 4 * 0.5**2))
        assert candidate["total"] == pytest.approx(math.log(0.2**2 * 0.4 * 0.6 * (1 / 3) ** 2))
        assert "共享语系" in candidate["procedure"] and "共享语系" not in original["procedure"]
        before, after = [
            read(**r["read"]["arguments"])["part"]
            for r in side["relations"]
            if r["role"] == "folds"
        ]
        assert all(not f["purged"] for f in before)
        assert {f["fold"]: f["purged"] for f in after} == {"A": ["BX"], "B": ["AX"], "C": []}
        assert {f["fold"]: f["training"] for f in after}["A"] == ["BZ", "CW", "CV"]
        assert all(not f["shared"]["family"] for f in after)

        name = "separate.science.json"
        value = read(run_id=run.id, name=name, result_keys=["排除同系", "另一平滑"])
        assert value["results"]["file_item_count"] == 2
        receipt = dict(
            tool="code.artifact",
            status="ok",
            research_id=ctx[2],
            result_ref="result:" + "a" * 64,
            data={"value": value},
        )
        handles = EvidenceHandles()
        handles.register(receipt)
        text = "[两项检验](E1) [另一平滑](E1#/data/value/results/items/1)"
        links = evidence_links(ctx[2], text, handles, lambda _: receipt)
        assert links["E1"] == {"kind": "code", "id": run.id, "artifact_name": name}
        assert links["E1#/data/value/results/items/1"]["location"] == {
            **links["E1"],
            "pointer": "/items/1",
        }
        # Reading two selected results cannot open the entire larger set as evidence.
        value["results"]["file_item_count"] = 3
        assert "E1" not in evidence_links(ctx[2], text, handles, lambda _: receipt)
    finally:
        tools.close()


def test_unscored_refit_preserves_unavailable_members_and_does_not_report_zero(tmp_path):
    task = PredictionTask("事件", "二值", "language", "leave_area_out", "有记录的语言")
    y = {np.int64(1): 0, "1": 1, "unknown": None}
    rows = [dict(key=k, area=i, family="X", y=v) for i, (k, v) in enumerate(y.items())]
    splits = split_records(
        rows, unit="key", target="y", design=Holdout(name="整区", blocks=["area", "family"])
    )

    def unused(*args):
        pytest.fail("No targets remain for training")

    scores, _ = refit_folds(
        dict.fromkeys(y, 0), y, splits, task=task, fit=unused, predict=unused, log_score=unused
    )
    result = write_score_comparison(
        compare_scores(scores, {"候选": scores}), baseline="基准", title="留出", directory=tmp_path
    )
    (item,) = result.items
    assert item.point_status == "not_estimable"
    assert "没有可评分的观察" in item.scope
    data = json.loads((tmp_path / "evaluation-separate.json").read_bytes())
    assert data["baseline"]["total"] is None and data["candidates"][0]["total"] is None
    assert data["baseline"]["count"] == 0
    (audit,) = json.loads((tmp_path / "evaluation-folds.json").read_bytes())
    assert {x["key"]: x["reason"] for x in audit["ineligible"]} == {
        1: "no_training",
        "1": "no_training",
        "unknown": "target_unobserved",
    }
    assert all(f["status"] == "no_training" and not f["training"] for f in audit["folds"])
    assert {r.role for r in item.relations} == {"design", "folds", "untested"}


def test_within_area_support_and_unverified_weights_survive_separate_reading(tmp_path):
    task = PredictionTask("事件", "二值", "language", "within_area", "有记录的语言")
    y = dict(AX=1, AY=0, BX=1, BY=0, CX=1)
    splits = split_records(
        [dict(key=k, area=k[0], y=v) for k, v in y.items()],
        unit="key",
        target="y",
        design=Holdout(name="地区内", within=["area"]),
    )
    known, _ = refit_folds(
        dict.fromkeys(y, 0),
        y,
        splits,
        task=task,
        fit=lambda x, observed: 0.5,
        predict=lambda p, x: dict.fromkeys(x, p),
        log_score=lambda p, v: math.log(p if v else 1 - p),
    )
    saved = Scores(task, known.points, "saved")
    weighted = Scores(
        task, [dict(p, weight=0.5) for p in known.points], "saved", known.refit_support
    )
    result = write_score_comparison(
        compare_scores(known, {"缺少名单": saved, "其他权重": weighted}),
        baseline="基准",
        title="地区内检验",
        directory=tmp_path,
    )
    first, second = result.items
    assert "地区内分层" in first.scope and "整组留出" not in first.scope
    assert "无法核实训练成员" in first.scope and "评分权重" in second.scope
    assert second.weighting is None
    data = json.loads((tmp_path / "evaluation-separate.json").read_bytes())
    assert data["candidates"][1]["total"] is None
    (audit,) = json.loads((tmp_path / "evaluation-folds.json").read_bytes())
    assert all(f["shared"]["area"] == f["held_out"] for f in audit["folds"])
    assert audit["training_only"] == [{"key": "CX", "y": 1}]
    assert any(r.source.pointer == "/0/training_only" for r in first.relations)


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
