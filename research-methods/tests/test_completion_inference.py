"""Distinguish replication in an analysis cell from support elsewhere."""

import pytest

from research_methods.calibration import calibration
from research_methods.completion import Population
from research_methods.completion_analysis import Estimate, analyze, attainable
from research_methods.completion_groups import group_scenarios


def _societies(*, first=1, missing=2):
    return Population.from_rows(
        [
            dict(unit_id=str(i), family=max(0, i - first + 1), side=int(i < first), target=y)
            for i, y in enumerate([1] * first + [0, 1] * 10 + [None] * missing)
        ],
        kind="binary",
        levels=[0, 1],
    )


def _difference(s, **kw):
    return analyze(s, estimand="A minus B", event=1, difference=("side", 1, 0), **kw)


@pytest.mark.parametrize(
    ("cluster", "counts"),
    [("family", (1,)), (("unit_id", "family"), (3, 1)), (("family", "unit_id"), (1, 3))],
)
def test_one_cluster_on_one_side_keeps_points_and_bounds(cluster, counts):
    p = _societies(first=3)
    model, joint = group_scenarios(
        p, group="family", event=1, rationale="Study of a simulated roster", seed=73
    )
    for s in (p.complete_case(), p.weighted(by=[]), model, joint):
        a = _difference(s, cluster=cluster)
        assert a.summary["estimate"] is not None
        assert a.summary["status"] == "point_only" and a.summary["interval"] is None
        assert all(r.problem == "insufficient_cell_support" for r in a.sets)
        for r in a.sets:
            left, right = r.counts
            assert left["units"] == 3 and left["cluster_counts"] == counts
            assert right["units"] >= 20 and min(right["cluster_counts"]) >= 20
        span = attainable(a, assumptions="Either level for each gap")
        assert float(span.minimum.value) == pytest.approx(1 - 12 / 22)
        assert float(span.maximum.value) == pytest.approx(1 - 10 / 22)
    # Without grouping these three original outcomes are separately sampled.
    assert _difference(p.complete_case()).summary["interval"]


def test_expanding_one_observation_cannot_supply_independent_replication():
    p = _societies()
    members = [
        dict(unit_id=k, side=p.row(k)["side"], member_id=f"{k}:{j}")
        for k in p.values
        for j in range(12 if k == "0" else 1)
    ]
    a = _difference(p.complete_case(), members=members)
    first = a.sets[0].counts[0]
    assert first["contributions"] == 12 and first["units"] == 1
    assert a.summary["estimate"] == 0.5 and a.summary["interval"] is None
    assert a.sets[0].problem == "insufficient_cell_support"


def test_check_each_fixed_stratum_and_each_completed_denominator():
    p = _societies(first=3, missing=0)
    adjusted = analyze(
        p.complete_case(),
        estimand="Fixed standard",
        event=1,
        strata="side",
        standard={0: 1, 1: 1},
        cluster="family",
    )
    assert adjusted.summary["estimate"] == 0.75
    assert adjusted.sets[0].problem == "insufficient_cell_support"

    p = Population.from_rows(
        [
            dict(unit_id=str(i), side=int(i < 2), target=y)
            for i, y in enumerate([1, None, 1, 0, 1, 0])
        ],
        kind="categorical",
        levels=[0, 1, 2],
    )
    a = _difference(p.completions([{"1": 0}, {"1": 2}], details={}), inapplicable=[2])
    assert a.sets[0].variance and a.sets[1].problem == "insufficient_cell_support"
    assert a.summary["estimate"] == 0.25 and a.summary["interval"] is None


def test_anonymous_external_draws_and_custom_models_cannot_supply_procedure_evidence():
    p = _societies()

    def model(_):
        return Estimate(0.4, 0.08, 10)

    def trial(s, **kw):
        return analyze(s, estimand="Share", event=1, **kw).summary

    def check(*items):
        return calibration([(0.5, a) for a in items], estimand="Share")

    external = p.completions([dict.fromkeys(p.missing, y) for y in (0, 1)], details={})
    for anonymous in (trial(external), trial(p.complete_case(), fit=model)):
        c = check(anonymous)
        assert anonymous["interval"] and c["bias"]["n"] == 1
        assert anonymous["procedure"] is None and "procedure" not in c

    known = trial(external, procedure_id="generator:v1")
    changed = trial(external, procedure_id="generator:v2")
    other = _societies(first=3)
    other_draws = other.completions(
        [dict.fromkeys(other.missing, y) for y in (1, 0)], details={"seed": 73}
    )
    same = trial(other_draws, procedure_id="generator:v1")
    assert check(known, same)["procedure"] == known["procedure"]
    assert "procedure" not in check(known, changed)
    more = p.completions([dict.fromkeys(p.missing, y) for y in (0, 1, 0)], details={})
    assert "procedure" not in check(known, trial(more, procedure_id="generator:v1"))
    assert "procedure" not in check(known, trial(external))
    a = trial(p.complete_case(), fit=model, procedure_id="model:v1")
    b = trial(p.complete_case(), fit=model, procedure_id="model:v2")
    assert check(a)["procedure"]["settings"]["procedure_id"] == "model:v1"
    assert "procedure" not in check(a, b)
    with pytest.raises(ValueError, match="procedure"):
        trial(external, procedure_id=" ")
