"""Model support and variance diagnostics survive workbench export and reading."""

import csv
import json
from types import SimpleNamespace

import pytest
from research_methods.completion import Population
from research_methods.completion_analysis import analyze

from grammosaic.app.report_science import at_use
from grammosaic.research import code, code_results, imputation
from grammosaic.research.completion_views import write_completions
from grammosaic.research.report_content import ReportedItem, ReportScience
from tests.fixtures.workspace import clients, create, op  # noqa: F401


def test_condition_model_support_reaches_saved_science_and_report(clients):  # noqa: F811
    client, *_ = clients
    scope = (
        client.app.state.research,
        client.get("/api/auth/me").json()["id"],
        create(client)["id"],
    )
    script = """
from research_methods.completion import Population
from research_methods.completion_analysis import analyze
from grammosaic.research.completion_views import write_completions
p=Population.from_rows(
    [dict(unit_id=str(i),target=y,x=x) for i,(x,y) in enumerate([
        (-1,10),(-1,8),(1,10),(1,8),(0,None),(1,None)])], kind="numeric")
def analysis(allow, partial=False):
    s,=p.conditional({"x":"numeric"}, squares=["x"], seed=5, allow_prior_extrapolation=allow)
    return analyze(s, estimand="预先选定社会的均值", allow_partial=partial)
write_completions({"完整":analysis(False),"受限":analysis(False,True),"外推":analysis(True)},
    title="缺少曲率信息",unit="数值")
"""
    run = code.execute(
        *scope, code.CodeCommand(**op(title="条件模型支持", language="python", code=script))
    )
    assert run.status == "succeeded", (run.stderr, run.error)
    saved = code_results.read_results(*scope, run.id, "completion.science.json")
    assert not saved.unreadable
    blocked, restricted, inferred = saved.items
    assert blocked.point_status == "not_estimable" and "point" not in blocked.values
    assert blocked.values["design_rank"] == 2 and blocked.values["design_columns"] == 3
    assert blocked.values["outside_row_space"] == 1 and blocked.values["extrapolated"] == 0
    assert next(r for r in blocked.relations if r.role == "unsupported").row_indices == [4]
    assert any("x²" in item.message for item in blocked.diagnostics)
    assert restricted.point_status == "reported" and restricted.values["unit_count"] == 5
    assert inferred.values["unit_count"] == 6
    assert inferred.values["extrapolated"] == inferred.values["prior_extrapolated"] == 1
    report = ReportScience(
        results=[
            ReportedItem(
                manifest="completion.science.json", run_id=run.id, item=item, uses=["claim"]
            )
            for item in [blocked, inferred]
        ],
        calculations=[],
    )
    html = at_use(report, "claim", lambda target, text: text)
    assert "x²" in html and "相应社会没有补值" in html and "已按指定先验外推" in html


def test_group_support_is_separate_from_fixed_support_in_each_contribution(tmp_path):
    p = Population.from_rows(
        [
            dict(unit_id=str(i), x=x, g=g, target=y, z=0.1)
            for i, (x, g, y) in enumerate(
                [(0, "A", 1), (0, "A", 2), (1, "B", 99), (1, "B", 100), (1, "A", None)]
            )
        ],
        kind="numeric",
    )
    (s,) = p.conditional({"x": "numeric", "z": "numeric"}, groups={"g": 1.5}, seed=9)
    a = analyze(s, estimand="社会均值")
    write_completions({"完整": a}, title="分组", unit="数值", directory=tmp_path)
    (summary,) = json.loads((tmp_path / "completion.summary.json").read_text())
    assert summary["group_gaps"] == summary["constant_columns"] == 1
    assert summary["predictor_gaps"] == 0 and summary["outside_row_space"] == 1
    with (tmp_path / "completion-1.members.csv").open() as stream:
        gap = list(csv.DictReader(stream))[-1]
    assert gap["reason"] == gap["group_issue"] and "同组" in gap["group_issue"]
    assert gap["predictor_issue"] == "" and gap["extrapolated"] == "False"
    assert float(gap["row_space_residual"]) == pytest.approx((4 / 3) ** 0.5)
    assert set(gap["unidentified_terms"].split("、")) == {"x", "g['A']", "g['B']"}
    design = json.loads((tmp_path / "completion-1.design.json").read_text())["settings"]
    assert design["omitted_columns"][0]["label"] == "z"
    assert design["prediction_support"]["4"]["group_issue"] == "outside_group_hull"


def test_donor_receipt_explains_why_identical_completed_sets_have_no_interval(monkeypatch):
    rows = [
        dict(
            unit_id=str(i),
            target=0.1 if i < 29 else None,
            predictors={"x": "a"},
            family=str(i % 2),
            area=str(i % 3),
        )
        for i in range(30)
    ]
    pop = SimpleNamespace(
        sample_ref="s",
        read_assets_id="r",
        target="y",
        predictors=["x"],
        columns={
            "x": {"kind": "nominal"},
            "y": {"kind": "continuous", "unit": "original_society_record"},
        },
        rows=rows,
        summary={"validation_links": {"linked_languages": 0, "source_works": 0}},
        details={"units": [{"unit_id": r["unit_id"]} for r in rows]},
    )
    monkeypatch.setattr(imputation, "read_imputation_population", lambda *args, **kw: pop)
    result = imputation.imputation(
        None,
        None,
        None,
        dict(
            sample_ref="s",
            target_column="y",
            mode="analyze",
            predictor_columns=["x"],
            variance_cluster="family",
        ),
    )
    assert result["complete_case"]["uncertainty_status"] == "zero_within_variance"
    pooled = result["scenarios"][0]["pooled"]
    assert pooled["estimate"] == 0.1 and pooled["interval"] is None
    assert pooled["within_variance_failures"] == {"zero_within_variance": 30}
    assert all(d["within_variance"] is None for d in result["details"]["scenarios"]["mar"])
