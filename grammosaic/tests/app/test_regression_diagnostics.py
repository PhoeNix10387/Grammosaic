"""Follow solver signals from an R calculation to the exact results cited in a report."""

from grammosaic.app.reports import read_report
from grammosaic.research.code_figures import render_view_svg
from grammosaic.research.code_views import read_view
from tests.fixtures.assistant.report_author import writing_task
from tests.fixtures.workspace import clients, create  # noqa: F401

PROGRAM = """
source(Sys.getenv("RESEARCH_REGRESSION_R"))
source(Sys.getenv("WORKBENCH_REGRESSION_R"))
X <- matrix(1,3,1,dimnames=list(letters[1:3],"alpha"))
draw <- structure(list(eta=matrix(1:12,4,3), observed_design=X,
    outcome=list(family="gaussian",variable_id="Y",unit="mm"),
    origin="posterior",seed=12L),class="regression_joint_draws")
signals <- list(
    ok=list(ok=TRUE,mode=list(mode.status=0)),
    unknown=list(),
    conflict=list(ok=TRUE,mode=list(mode.status=0),misc=list(mode.status=9)),
    warning=list(ok=TRUE,mode=list(mode.status=0),warnings="Check the approximation"),
    failed=list(ok=FALSE,mode=list(mode.status=9),warnings="Interrupted"))
for (key in names(signals)) {
  draw$numerics <- regression_numerics(signals[[key]])
  result <- regression_responses(draw,profiles=list(A=NULL,B=NULL),seed=77L)
  if (key=="failed") {
    stopifnot(is.null(result$estimates),result$draws==0,
              regression_responses(unclass(draw))$solver_status=="failed",
              inherits(try(regression_log_likelihood(draw),silent=TRUE),"try-error"))
  } else stopifnot(result$draws==4,result$seed==12L)
  write_regression_views(result,"测量值",prefix=key)
}
"""


def test_regression_signals_reach_views_and_frozen_report(clients):  # noqa: F811
    client, _, config = clients
    tools, ctx, _ = writing_task(client, config, create(client))

    def call(name, /, **kw):
        result = tools.call(ctx, name, kw)
        assert result.status == "ok", result.error
        return result

    run = call("code.execute", title="Numerical diagnostics", language="r", code=PROGRAM).data[
        "value"
    ]
    assert run["status"] == "succeeded", run
    root = f"/api/researches/{ctx.research_id}/code-runs/{run['id']}"
    artifacts = {a["name"]: a for a in client.get(root).json()["artifacts"]}
    examples = {
        "ok": ("note", "未报告数值警告"),
        "unknown": ("warning", "未取得完整的求解状态"),
        "conflict": ("warning", "状态相互矛盾"),
        "warning": ("warning", "求解或抽样时出现警告"),
        "failed": ("error", "模型求解失败"),
    }
    blocks = []
    for key, (severity, message) in examples.items():
        manifest = f"{key}.science.json"
        diagnostic = f"{key}-diagnostics.json"
        status = client.get(artifacts[diagnostic]["url"]).json()
        assert status["solver_status"] == ("unknown" if key == "conflict" else key)
        if key == "conflict":
            assert status["numerics"]["mode_reports"] == {"mode": 0, "misc": 9}
        if key == "warning":
            assert status["numerics"]["warnings"] == ["Check the approximation"]
        reading = client.get(f"{root}/results/{manifest}").json()
        assert not reading["unreadable"]
        items = reading["items"]
        if key == "failed":
            assert [item["key"] for item in items] == ["fit"]
            assert items[0]["point_status"] == "not_estimable"
            assert {name for name in artifacts if name.startswith(key)} == {manifest, diagnostic}
        else:
            assert len(items) == 2
            view = read_view(
                tools.service, ctx.owner, ctx.research_id, run["id"], f"{key}-response.view.json"
            )
            assert message in view.description
            assert ("待复核" in view.title) == (severity == "warning")
            assert view.title in render_view_svg(view)
        receipt = call(
            "code.artifact", run_id=run["id"], name=manifest, result_keys=[i["key"] for i in items]
        )
        refs = []
        for i, item in enumerate(receipt.data["value"]["results"]["items"]):
            signal = item["diagnostics"][0]
            read = signal["evidence"]["read"]
            assert read["tool"] == "code.artifact" and read["arguments"]["name"] == diagnostic
            assert signal["evidence"]["mount"]["artifact_name"] == diagnostic
            if key == "failed":
                original = call(read["tool"], **read["arguments"])
                assert "Interrupted" in str(original.data["value"])
            assert signal["severity"] == severity and message in signal["message"]
            refs.append(f"{receipt.result_ref}#/data/value/results/items/{i}")
        blocks.extend(
            [
                {"kind": "heading", "title": key},
                {
                    "kind": "paragraph",
                    "claims": [
                        dict(
                            text="计算状态",
                            basis="program_fact",
                            qualification="模拟信号",
                            evidence_refs=refs,
                        )
                    ],
                },
            ]
        )

    brief = {"title": "Evidence brief", "blocks": blocks}
    generated = call("workspace.report.generate", report=brief)
    report = read_report(
        tools.service, ctx.owner, ctx.research_id, generated.data["value"]["report_id"]
    )
    assert len(report.materials.science.results) == 9
    assert "点估计　无法估计" not in report.html
    assert "区间　区间无法取得" not in report.html
    (calculation,) = report.materials.science.calculations
    for key, (_, message) in examples.items():
        assert f"{key}-diagnostics.json" in calculation.artifacts
        assert report.html.count(message) == 1
