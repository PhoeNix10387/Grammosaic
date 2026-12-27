"""Read separate observed, modeled and donor quantities in a saved script result."""

from grammosaic.research import code, code_results
from tests.fixtures.workspace import clients, create, op  # noqa: F401


def test_group_evidence_survives_result_reading(clients):  # noqa: F811
    client, *_ = clients
    scope = (
        client.app.state.research,
        client.get("/api/auth/me").json()["id"],
        create(client)["id"],
    )
    script = """
from research_methods.calibration import calibration
from research_methods.completion import Population
from research_methods.completion_analysis import analyze
from research_methods.completion_groups import group_scenarios, validate_groups
from grammosaic.research.completion_views import write_completions

p=Population.from_rows([dict(unit_id=str(i),region=i//2,target=(i//2)%2 if i<8 else None)
                         for i in range(12)],kind="binary",levels=[0,1])
opts=dict(group="region",event=1,rationale="模拟中独立抽取各组",seed=911,imputations=10,
          correlation=1,sensitivity_log_odds=1)
arms=[p.complete_case(),*group_scenarios(p,**opts)]
analyses={arm.method:analyze(arm,estimand="社会比例",event=1,cluster="region") for arm in arms}
check=calibration([(.5,analyses["multilevel"].summary),(.5,dict(status="failed"))],
    estimand="社会比例")
write_completions(analyses,title="分组模拟",unit="比例",threshold=.5,
                  group_validation=validate_groups(p,**opts),
                  calibration_by_method={"multilevel":check})
"""
    run = code.execute(
        *scope, code.CodeCommand(**op(title="整组缺失", language="python", code=script))
    )
    assert run.status == "succeeded", (run.error, run.stderr)
    saved = code_results.read_results(*scope, run.id, "completion.science.json")
    assert not saved.unreadable
    observed, model, joint, shift = saved.items
    assert observed.values["point"] == 0.5 and observed.values["unit_count"] == 8
    assert model.values["observed_share"] == 0.5 and model.values["unit_count"] == 12
    assert model.values["to_exceed"] == 3 and model.values["to_reach"] == 2
    assert model.values["holdout_groups"] == 4 and model.values["scored_groups"] == 4
    assert model.values["without_estimate"] == 1 and model.values["simulation_attempts"] == 2
    assert model.values["coverage"] == 1 and model.values["delivered_coverage"] == 0.5
    assert {"holdouts", "calibration"} <= {r.role for r in model.relations}
    refs = {r.role: r.row_indices for r in joint.relations}
    assert refs["observations"] == list(range(8))
    assert refs["recipients"] == list(range(8, 12))
    assert set(refs["donors"]) <= set(refs["observations"])
    assert "imputations" in refs and "整组" in joint.method
    assert shift.values["delta_log_odds"] == 1 and shift.values["adjustable"] == 4
