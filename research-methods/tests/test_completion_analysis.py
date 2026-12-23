"""Original society unit, shared language and analysis-scale invariants."""

from math import exp, sqrt
from statistics import mean, variance

import numpy as np
import pytest
from scipy.stats import t

from research_methods.completion import Draw, Population
from research_methods.completion_analysis import Estimate, analyze


def test_numpy_and_nullable_frame_values_keep_codes_units_and_positions_distinct():
    pd = pytest.importorskip("pandas")
    frame = pd.DataFrame({
        "unit_id": ["a", "b", "c", "d"],
        "target": pd.array([1, 0, 1, None], dtype="Int64"),
        "area": ["X", "Y", "X", "Y"],
    }, index=[40, 90, 40, 80])
    pop = Population.from_rows(frame, kind="binary", levels=np.array([0, 1]))
    assert pop.positions == {"a": 0, "b": 1, "c": 2, "d": 3}
    assert pop.values == {"a": 1, "b": 0, "c": 1, "d": None}
    weights = np.array([1, 4, 3, 2], dtype=np.float32)
    members = [
        dict(unit_id=k, member_id=k, mass=w) for k, w in zip(pop.values, weights, strict=True)
    ]
    for sheet in (members, pd.DataFrame(members, index=[1, 1, 0, 3])):
        item = analyze(
            pop.complete_case(), estimand="observed share", members=sheet,
            event=np.int32(1), weight="mass",
        )
        assert item.summary["estimate"] == 0.5
        assert item.included_keys == ("a", "b", "c")


def test_unbox_scalar_categories_without_boolean_numeric_or_array_coercion():
    pop = Population.from_rows(
        [dict(unit_id=str(i), target=x) for i, x in enumerate(
            [np.bool_(True), np.int64(1), np.float64(1), np.str_("1")]
        )], kind="categorical", levels=[True, 1, 1.0, "1"],
    )
    assert list(map(type, pop.values.values())) == [bool, int, float, str]
    for event in pop.levels:
        item = analyze(pop.complete_case(), estimand="single code", event=event)
        assert item.summary["estimate"] == 0.25
    for bad in (np.array([1]), np.float64(np.inf), np.bool_(False), np.timedelta64(1, "D")):
        with pytest.raises(ValueError, match="finite"):
            Population.from_rows([dict(unit_id="a", target=bad)], kind="numeric")


def population():
    return Population.from_rows(
        [
            dict(
                unit_id=str(i),
                target=y,
                side=int(i >= 6),
                area=i % 2,
                language=str(i // 2),
                status="missing" if y is None else "observed",
            )
            for i, y in enumerate([1, 0, 0, 1, 0, None, 1, 0, 1, 1, 0, None])
        ]
        + [dict(unit_id="other", status="inapplicable")],
        kind="binary",
        levels=[0, 1],
    )


def plausible():
    return population().completions(
        [{"5": 0, "11": 1}, {"5": 1, "11": 0}, {"5": 0, "11": 0}], details={}
    )


def check(summary, points, variances, df):
    m = len(points)
    b = variance(points)
    u = mean(variances)
    v = (1 + 1 / m) * b + u
    fraction = 1 - u / v
    nu = 1 / ((fraction**2) / (m - 1) + ((df + 3) / (df + 1)) / df / (1 - fraction))
    d = t.isf(0.025, nu) * sqrt(v)
    assert summary["estimate"] == pytest.approx(mean(points))
    assert summary["within_variance"] == pytest.approx(u)
    assert summary["between_variance"] == pytest.approx(b)
    assert summary["degrees_of_freedom"] == pytest.approx(nu)
    assert summary["interval"] == pytest.approx([mean(points) - d, mean(points) + d], abs=1e-10)


def test_share_difference_log_odds_and_transformation_after_pooling():
    s = plausible()
    options = dict(event=1, estimand="same societies")
    share = analyze(s, **options)
    gap = analyze(s, difference=("side", 1, 0), **options)
    fit = analyze(
        s, terms=["side"], contrast={"side": 1}, link="logit", exponentiate=True, **options
    )
    p1 = np.array([4.0, 3.0, 3.0]) / 6
    p0 = np.array([2.0, 3.0, 2.0]) / 6
    p = (p1 + p0) / 2
    check(share.summary, p, p * (1 - p) / 11, 11)
    check(gap.summary, p1 - p0, 12 / 11 * (p1 * (1 - p1) + p0 * (1 - p0)) / 6, 11)
    theta = np.log(p1 * (1 - p0) / ((1 - p1) * p0))
    check(fit.summary, theta, 12 / 11 * (1 / (p1 * (1 - p1)) + 1 / (p0 * (1 - p0))) / 6, 11)
    assert fit.summary["transformed_estimate"] == pytest.approx(exp(mean(theta)))
    assert fit.summary["transformed_interval"] == pytest.approx(np.exp(fit.summary["interval"]))
    assert all([cell["denominator"] for cell in g.counts] == [6, 6] for g in gap.sets)
    assert "other" not in share.included_keys
    assert share.scenario.population.exclusions == {"other": "inapplicable"}


def test_once_per_society_then_expand_and_account_for_shared_languages():
    s = plausible()
    rows = [
        dict(
            unit_id=k,
            language=s.population.row(k)["language"],
            member_id=f"{k}-{j}",
            w=0.25 if k == "5" else 1.0,
        )
        for k in s.population.values
        for j in range(4 if k == "5" else 1)
    ]
    options = dict(estimand="equal societies", event=1)
    a = analyze(s, cluster="language", **options)
    b = analyze(s, members=rows, weight="w", cluster="language", **options)
    c = analyze(s, members=rows, weight="w", **options)
    assert b.summary["interval"] == pytest.approx(a.summary["interval"])
    assert b.summary["complete_degrees_of_freedom"] == 5
    assert c.summary["complete_degrees_of_freedom"] == 11
    assert b.summary["within_variance"] != pytest.approx(c.summary["within_variance"])
    assert b.sets[0].counts[0]["weighted_denominator"] == 12
    assert b.sets[0].counts[0]["contributions"] == 15
    with pytest.raises(ValueError, match="representation"):
        analyze(s, members=rows[:-1], **options)
    with pytest.raises(ValueError, match="distinct"):
        analyze(s, members=rows + rows[:1], **options)
    rows[6]["language"] = "other"
    assert analyze(s, members=rows, cluster="language", **options).summary["status"] == "point_only"


def test_ipw_response_model_uncertainty_and_zero_support():
    data = [
        dict(unit_id=str(i), target=y, x=int(i >= 4))
        for i, y in enumerate([1, 0, None, None, 1, 1, 0, 1])
    ]
    f = Population.from_rows(data, kind="binary", levels=[0, 1])
    kw = dict(event=1, estimand="frame share")
    known = analyze(f.weighted(chances={str(i): (0.5 if i < 4 else 1.0) for i in range(8)}), **kw)
    estimated = analyze(f.weighted(by=["x"]), **kw)
    assert estimated.summary["estimate"] == known.summary["estimate"] == 0.625
    assert estimated.full_frame and len(estimated.included) == 6
    # Influence for each stratum includes the derivative of its empirical response rate.
    score = [0.875, -1.125, -0.125, -0.125, 0.375, 0.375, -0.625, 0.375]
    assert estimated.summary["within_variance"] == pytest.approx(sum(v * v for v in score) / 56)
    assert estimated.summary["within_variance"] != known.summary["within_variance"]
    for r in data[:4]:
        r["target"] = None
    blocked = Population.from_rows(data, kind="binary", levels=[0, 1]).weighted(by=["x"])
    assert blocked.unsupported == {str(i): "zero_chance" for i in range(4)}
    assert analyze(blocked, **kw).summary["status"] == "unsupported"
    reduced = analyze(blocked, allow_partial=True, **kw)
    assert not reduced.full_frame and reduced.summary["estimate"] == 0.75


def test_donors_without_event_variation_and_unrepresented_pattern():
    f = Population.from_rows(
        [
            {"unit_id": str(i), "x": x, "target": y}
            for i, (x, y) in enumerate(
                [(0, 0), (0, 0), (0, None), (1, 1), (1, 1), (1, None), (2, None)]
            )
        ],
        kind="binary",
        levels=[0, 1],
    )
    base, moved = f.donors({"x": "binary"}, imputations=10, sensitivity_log_odds=4, event=1)
    assert moved.details["adjustable"] == 0
    assert moved.repetitions == base.repetitions
    assert set(base.unsupported) == {"6"}
    assert base.original_values()["6"] is None
    assert analyze(base, event=1, estimand="target").summary["estimate"] is None
    narrow = analyze(moved, event=1, estimand="supported", allow_partial=True)
    assert not narrow.full_frame and narrow.summary["estimate"] == 0.5
    assert len(narrow.included_keys) == 6
    assert [r["target"] for r in f.rows] == [0, 0, None, 1, 1, None, None]


def test_failed_repetitions_and_unsupported_intervals_are_visible():
    f = population()
    kw = dict(estimand="common analysis", event=1)
    data = {"5": 1, "11": 0}
    scenario = f.completions([data, Draw(error="model failed"), data], details={})
    result = analyze(scenario, **kw)
    assert result.sets[1] == "model failed" and result.summary["estimate"] is None
    assert result.summary["failed"] == 1
    with pytest.raises(ValueError, match="exactly"):
        f.completions([data | {"other": 1}, data], details={})
    unsupported = analyze(plausible(), fit=lambda rows: Estimate(0.4, None), **kw)
    assert unsupported.summary["status"] == "point_only"
    contrast = analyze(
        f.complete_case(), **kw, difference=("side", 1, 0), strata="area", standard={0: 2, 1: 1}
    )
    assert contrast.summary["estimate"] == pytest.approx(
        2 / 3 * (2 / 3 - 1 / 3) + 1 / 3 * (1 / 2 - 1 / 2)
    )
    invalid = analyze(plausible(), terms=["side", "side_again"], contrast={"side": 1}, **kw)
    assert invalid.summary["failed"] == 3 and invalid.summary["interval"] is None


def test_required_predictor_survives_selection_even_when_it_never_varies_in_training():
    rows = [
        dict(
            unit_id=str(i),
            region=int(i >= 24),
            noise=i % 3,
            target=i % 2 if i < 24 else None,
            family=str(i % 4),
            area=str(i % 3),
        )
        for i in range(36)
    ]
    frame = Population.from_rows(rows, kind="binary", levels=[0, 1])
    options = dict(selection="training_ranked", seed=4, imputations=10)
    predictors = {"region": "binary", "noise": "categorical"}
    (ordinary,) = frame.donors(predictors, **options)
    assert sum(ordinary.details["omitted_support"]["region"].values()) == 12
    (restricted,) = frame.donors(predictors, required_predictors=["region"], **options)
    assert "region" in restricted.details["selection"]["selected_predictors"]
    assert len(restricted.unsupported) == 12 and not restricted.repetitions
    from research_methods.imputation_validation import validate_imputation

    scores = validate_imputation(
        [dict(row, predictors={k: row[k] for k in predictors}) for row in rows],
        target_kind="binary",
        predictor_kinds=predictors,
        event=1,
        selection="training_ranked",
        required_predictors=["region"],
    )
    assert all(
        "region" in fold["selected_predictors"]
        for protocol in scores["protocols"].values()
        for fold in protocol["folds"]
    )


def test_calibration_retains_denominators_and_reports_precision():
    from research_methods.calibration import calibration

    pairs = [
        (0.5, dict(status="estimated", estimate=0.55, interval=[0.3, 0.6], interval_mass=0.95)),
        (0.5, dict(status="estimated", estimate=0.45, interval=[0.4, 0.49], interval_mass=0.95)),
        (0.5, dict(status="unsupported")),
    ]
    trial = calibration(pairs, estimand="support")
    assert trial["attempts"] == 3 and trial["without_interval"] == 1
    assert trial["bias"]["mcse"] == pytest.approx(0.05)
    assert trial["coverage"] == dict(n=2, mean=0.5, mcse=0.5)
    with pytest.raises(ValueError, match="mass"):
        calibration(pairs, estimand="different intervals", mass=0.9)


def test_bounds_are_for_same_full_frame_and_contrast_regardless_of_completion():
    from fractions import Fraction

    from research_methods.completion_analysis import attainable

    f = population()
    for scenario in [f.complete_case(), f.weighted(by=["side"]), plausible()]:
        obs = analyze(scenario, estimand="event difference", event=1, difference=("side", 1, 0))
        result = attainable(obs, assumptions="any binary pair")
        assert result.minimum.value == 0 and result.maximum.value == Fraction(1, 3)
        assert result.maximum.assignment == {"5": 0, "11": 1}
        assert {fact.rows for fact in result.unknowns} == {(5,), (11,)}


def test_invalid_uncertainty_preserves_the_estimate_and_donor_matching_does_not_set_variance():
    result = analyze(plausible(), estimand="share", event=1, fit=lambda rows: Estimate(0.3, 0))
    assert result.summary["estimate"] == pytest.approx(0.3)
    assert result.summary["status"] == "point_only" and result.summary["interval"] is None
    from research_methods.imputation import multiple_imputation

    rows = [
        dict(unit_id=str(i), target=i % 2 if i < 9 else None, predictors={}, family="a", area="b")
        for i in range(10)
    ]
    receipt = multiple_imputation(
        rows, target_kind="binary", predictor_kinds={}, donor_group="area", event=1
    )
    assert receipt["variance_cluster"] == "none"
    assert receipt["complete_case"]["independent_cluster_count"] == 9


def test_paired_calibration_respects_availability_target_and_pairing():
    from research_methods.calibration import paired_calibration

    def result(q, interval=None):
        return dict(
            status="estimated" if interval else "point_only",
            estimate=q,
            interval=interval,
            interval_mass=0.95,
        )

    partial = population().completions(
        [{"5": 1}, {"5": 0}], unsupported={"11": "unseen_level"}, details={}
    )
    restricted = analyze(partial, estimand="full share", event=1, allow_partial=True)
    assert restricted.summary["estimate"] is not None and not restricted.full_frame
    table = paired_calibration(
        [
            (0.5, result(0.8, (0.4, 0.9)), result(0.6, (0.55, 0.65))),
            (0.5, result(0.2), result(0.4, (0.25, 0.6))),
            (0.5, result(0.4), restricted.summary),
            (0.5, dict(status="unsupported"), result(0.7)),
        ],
        estimand="full share",
    )
    assert table["absolute_error_change"]["n"] == 2
    assert table["absolute_error_change"]["mean"] == pytest.approx(-0.2)
    assert table["coverage_change"] == {"n": 1, "mean": -1, "mcse": None}
    scored = table["candidate"]
    assert scored["restricted_support"] == 1
    assert scored["without_estimate"] == 1 and scored["without_interval"] == 2
    assert scored["coverage"]["mean"] == 0.5 and scored["delivered_and_covered"]["mean"] == 0.25
    assert scored["interval_availability"]["mean"] == 0.5
    assert scored["bias_when_interval_reported"]["mean"] == pytest.approx(0)


@pytest.mark.parametrize("link", ["identity", "logit"])
@pytest.mark.parametrize("offset,scale", [(2e6, 1), (1900, 2**-20), (0, 1e-10), (0, -1e10)])
def test_cluster_scores_preserve_original_units_after_translating_predictors(link, offset, scale):
    from math import log

    y = np.array([[0, 0, 1, 1, 1, 0], [1, 0, 0, 1, 1, 1]])
    w = np.array([[2, 3, 4, 2, 1, 1], [1, 2, 1, 2, 4, 1]], float)
    frame = Population.from_rows(
        [
            dict(unit_id=f"{g}-{i}", target=int(y[g, i]), x=offset + scale * g,
                 area=str(i), w=float(w[g, i]))
            for g, i in np.ndindex(y.shape)
        ],
        kind="binary", levels=[0, 1],
    )
    # Derive the two cell estimates and six area influences directly.
    rel = w / w.sum(axis=1, keepdims=True)
    p = (rel * y).sum(axis=1)
    scores = rel * (y - p[:, None])
    cell = p
    if link == "logit":
        cell = [log(x / (1 - x)) for x in p]
        scores /= (p * (1 - p))[:, None]
    for contrast, expected, influence in (
        ({"x": scale}, cell[1] - cell[0], scores[1] - scores[0]),
        ({"intercept": 1, "x": offset}, cell[0], scores[0]),
    ):
        result = analyze(
            frame.complete_case(), estimand="cell contrast", event=1,
            terms=["x"], weight="w", cluster="area", contrast=contrast, link=link,
        )
        assert result.summary["estimate"] == pytest.approx(expected, abs=1e-10)
        assert result.summary["total_variance"] == pytest.approx(6 / 5 * influence @ influence)


def test_logistic_score_recovers_finite_contrasts_and_still_rejects_separation():
    def slope(cells):
        frame = Population.from_rows(
            [
                dict(unit_id=f"{g}-{i}", target=int(i < count), group=g)
                for g, (n, count) in enumerate(cells)
                for i in range(n)
            ],
            kind="binary",
            levels=[0, 1],
        )
        return analyze(
            frame.complete_case(),
            estimand="odds ratio",
            event=1,
            terms=["group"],
            contrast={"group": 1},
            link="logit",
            exponentiate=True,
        )

    for a, b in [(196, 640), (196, 638), (197, 637), (1, 817)]:
        s = slope([(371, a), (818, b)])
        assert s.summary["transformed_estimate"] == pytest.approx(
            b * (371 - a) / (a * (818 - b)), rel=1e-8
        )
        assert s.sets[0].variance == pytest.approx(
            1189 / 1188 * (1 / a + 1 / (371 - a) + 1 / b + 1 / (818 - b)), rel=1e-8
        )
    for cells in [[(12, 0), (12, 12)], [(12, 0), (12, 6)]]:
        s = slope(cells)
        assert s.summary["failed"] == 1 and "separation" in s.sets[0]


def test_clustered_saturated_strata_do_not_turn_roundoff_into_an_interval():
    frame = Population.from_rows(
        [
            dict(unit_id=str(i), group=g, target=int(i in (0, 1, 4)))
            for i, g in enumerate(["a"] * 3 + ["b"] * 7)
        ],
        kind="binary",
        levels=[0, 1],
    )
    opts = dict(estimand="fixed mix", event=1, strata="group", standard={"a": 3, "b": 7})
    observed = frame.complete_case()
    result = analyze(observed, **opts, cluster="group")
    assert result.summary["status"] == "point_only"
    assert result.summary["estimate"] == pytest.approx(0.3)
    assert result.summary["interval"] is None
    assert analyze(observed, **opts).summary["interval"] is not None


@pytest.mark.parametrize("unknown", [None, "  ", np.nan, np.inf, np.datetime64("NaT", "ns"), []])
def test_incomplete_composite_groups_preserve_points_but_cannot_support_intervals(unknown):
    rows = [
        dict(unit_id=str(i), target=i % 3 == 0, block=("A", unknown if i == 2 else i % 2),
             region=i % 4)
        for i in range(9)
    ]
    frame = Population.from_rows(rows, kind="binary", levels=[False, True])
    for scenario in (frame.complete_case(), frame.weighted(by=["region"])):
        for grouping in ("block", ("region", "block")):
            fit = analyze(scenario, cluster=grouping, estimand="population share", event=True)
            assert fit.summary["status"] == "point_only"
            assert fit.summary["estimate"] == pytest.approx(1 / 3)
            assert fit.summary["interval"] is None and fit.cluster_counts == ()
            assert fit.sets[0].problem.startswith("missing")


def test_each_set_recomputes_eligibility_before_a_group_contrast_or_weighting():
    from research_methods.completion_analysis import attainable

    p=Population.from_rows(
        [dict(unit_id=k,side="A" if k in "abcd" else "B",target=v)
         for k,v in zip("abcdefg", [0,1,2,None,3,2,None], strict=True)],
        kind="categorical",levels=(0,1,2,3,4))
    # Code 0 = recorded inapplicable. Codes 1 and 3 belong to a single event.
    kwargs=dict(estimand="same target",event=[3,1],inapplicable=[0],difference=("side","A","B"))
    scenario=p.completions([dict(d=1,g=0),dict(d=0,g=2)],details={})
    a=analyze(scenario,**kwargs)
    assert a.denominator_keys(0)==tuple("bcdef") and a.denominator_keys(1)==tuple("bcefg")
    m,n=a.sets
    assert [v["denominator"] for v in m.counts]==[3,2]
    assert [v["denominator"] for v in n.counts]==[2,3]
    assert [m.point,n.point]==pytest.approx([2/3-1/2,1/2-1/3])
    assert a.summary["estimate"]==pytest.approx(1/6)
    b=analyze(p.weighted(by=["side"]),**kwargs)
    assert b.denominator_keys()==tuple("bcef")
    assert [v["weighted_denominator"] for v in b.sets[0].counts]==pytest.approx([8/3,3])
    assert b.sets[0].point == 0
    with pytest.raises(ValueError,match="event_bounds"):
        attainable(a,assumptions="variable denominator")
    with pytest.raises(ValueError,match="distinct"):
        analyze(scenario,**dict(kwargs,inapplicable=[3]))
    impossible=p.completions([dict(d=3,g=2),dict(d=0,g=0)],details={})
    result=analyze(impossible,estimand="one alternative",event=[3,1],inapplicable=[0,2])
    assert [len(result.denominator_keys(i)) for i in range(2)]==[3,2]
    assert result.summary["status"]=="point_only"
    # If all applicable records disappear, the failing draw may not be silently dropped.
    empty=Population.from_rows([dict(unit_id="x",target=None)],kind="categorical",levels=(0,1,2))
    bad=analyze(empty.completions([dict(x=0),dict(x=1)],details={}),estimand="share",event=1,inapplicable=[0])
    assert bad.summary["failed"]==1 and bad.summary["estimate"] is None
    with pytest.raises(ValueError,match="No applicable"):
        bad.denominator_keys(0)


def test_paired_departure_ledger_is_on_originals_before_expansion():
    p=Population.from_rows(
        [dict(unit_id=str(i),target=None if i>=20 else int(i<11),constant="z") for i in range(28)],
        kind="binary",levels=[0,1])
    cfg=dict(seed=129,imputations=24,event=1,sensitivity_log_odds=-2)
    for base,moved in (p.conditional({},**cfg),p.donors({"constant":"categorical"},**cfg)):
        expected = {
            k: sum(
                x.values[k] != y.values[k]
                for x, y in zip(base.repetitions, moved.repetitions, strict=True)
            )
            for k in p.missing
        }
        assert moved.details["changed_draws"]["by_unit"]=={k:v for k,v in expected.items() if v}
        assert sum(expected.values())>0
        members=[dict(unit_id=k,member_id=k+"."+str(j),sub=j) for k in p.values for j in range(3)]
        result=analyze(moved,estimand="rate with repeated originals",event=1,members=members)
        assert all(len(result.denominator_keys(i))==28 for i in range(24))
        for i,c in enumerate(result.sets):
            assert c.counts[0]["units"]==28
            assert c.counts[0]["denominator"]==84
            assert c.counts[0]["numerator"]==3*sum(moved.original_values(i).values())
