from itertools import product

import pytest

from research_methods.identification import Unknown, configurations
from research_methods.verification import Check, Finding, SourceModel, Verification


def domain(fn, **opts):
    return Verification(
        configurations(
            [Unknown(k, "missing", [0, 1], [i]) for i, k in enumerate("ab")],
            fn,
            target="difference",
            assumptions="both alternatives possible",
            **opts,
        )
    )


a, b, again = Check("first", ("a",), 2), Check("second", ("b",)), Check("recheck", ("a",))


def test_joint_value_overlap_explanations_and_failure():
    v = domain(lambda d: 1 if d["a"] != d["b"] else -1)
    assert v.assess(a)["guaranteed_gain"] == v.assess(b)["guaranteed_gain"] == 0
    both = v.assess(a, b, explanation=lambda d: "different" if d["a"] != d["b"] else "same")
    assert both["guaranteed_gain"] == 2 and both["expected_gain"] is None and both["cost"] == 3
    assert len(both["outcomes"]) == 4 and all(len(o["explanations"]) == 1 for o in both["outcomes"])
    for status in ("uncertain", "conflict", "unavailable", "proposed"):
        w = v.revise(Finding("doc", status, "not adopted", {"a": 1}))
        assert w.assess(b)["before"]["cases"] == 4
    other = domain(lambda d: 10 * d["a"] + d["b"])
    assert other.assess(a, again)["guaranteed_gain"] == other.assess(a)["guaranteed_gain"] == 10
    assert other.assess(a, again)["repeated_keys"] == ["a"]


def test_select_then_reveal_and_revise_with_original_intact():
    for x, y in product(range(2), repeat=2):
        truth = dict(a=x, b=y)
        study = domain(lambda d: 2 * d["a"] + d["b"] - 1.5)
        v = study
        for expected in ("first", "second"):
            lookup = max((a, b), key=lambda c: v.assess(c)["guaranteed_gain"])
            assert lookup.name == expected
            key = lookup.keys[0]
            v = v.revise(Finding("source-" + key, "adopted", "known record", {key: truth[key]}))
        assert v.assess(b)["before"]["direction"] == ("below" if x == 0 else "above")
        assert study.assess(b)["before"]["cases"] == 4
        with pytest.raises(ValueError, match="Conflicting"):
            v.revise(Finding("other", "adopted", "new reading", {"a": 1 - x}))


def test_probabilities_require_a_model_and_do_not_change_guarantees():
    v = domain(lambda d: d["a"] * d["b"])
    x = v.assess(a, model="declared joint mass", weight=lambda d: 1 if d["a"] else 3)
    assert x["guaranteed_gain"] == 0 and x["expected_gain"] == pytest.approx(0.75)
    with pytest.raises(ValueError):
        v.assess(a, weight=lambda _: 1)
    with pytest.raises(ValueError):
        v.assess(a, model="test", weight=lambda _: 0)
    with pytest.raises(ValueError):
        domain(lambda d: 1, draws=2, seed=0).assess(a)
    assert domain(lambda d: 1 if d["a"] else "no support").assess(a)["guaranteed_gain"] is None
    v = domain(lambda d: d["a"], reject=lambda d: "same source" if d["a"] != d["b"] else None)
    assert len(v.assess(a, b)["outcomes"]) == 2
    with pytest.raises(ValueError, match="Incompatible"):
        v.revise(Finding("doc", "adopted", "conflict", dict(a=0, b=1)))


def test_actual_progress_and_hypothetical_joint_gain_are_separate():
    v = domain(lambda d: 1 if d["a"] != d["b"] else -1)
    unavailable = v.revise(Finding("catalog", "unavailable", "no original", check="first"))
    joint = unavailable.assess(a, b, explanation=lambda d: str(d["a"] == d["b"]))
    assert joint["trajectory"][0] == joint["trajectory"][1]
    assert joint["single_guarantees"] == {"first": 0, "second": 0}
    assert joint["gain_over_best_single"] == 2
    assert joint["explanations_separated"] == joint["newly_decisive"] == 4
    repeated = v.assess(a, again)
    assert repeated["gain_over_best_single"] == 0 and repeated["cost"] == 3
    updated = unavailable.revise(Finding("page 3", "adopted", "a documented", {"a": 0}))
    after = updated.assess(a, b)
    assert after["fixed_keys"] == ["a"] and after["newly_decisive"] == 2
    assert [s["cases"] for s in after["trajectory"]] == [4, 4, 2]
    assert after["single_guarantees"] == {"first": 0, "second": 2}
    final = updated.revise(Finding("page 4", "adopted", "b documented", {"b": 1}))
    assert final.assess(b)["newly_decisive"] == 0
    assert final.assess(b)["before"]["direction"] == "above"
    assert v.assess(a)["before"]["cases"] == 4


def test_adoption_can_overturn_a_tentative_prediction_but_not_a_guarantee():
    study = domain(lambda d: 2 * d["a"] + d["b"] - 1.5)
    model = dict(model="assumed odds of three to one", weight=lambda d: 3 if d["a"] else 1)
    prediction = study.assess(a, **model)
    assert prediction["before"]["direction"] == "unresolved"
    assert (
        next(o["probability"] for o in prediction["outcomes"] if o["direction"] == "above") == 0.75
    )
    for status in ("proposed", "uncertain", "conflict", "unavailable"):
        study = study.revise(Finding("candidate record", status, "not adopted", {"a": 0}))
    assert study.assess(b)["before"] == prediction["before"]
    updated = study.revise(Finding("original source", "adopted", "confirmed code", {"a": 0}))
    result = updated.assess(b, **model)
    assert result["before"]["direction"] == "below"
    assert all(o["direction"] == "below" for o in result["outcomes"])
    assert sum(o["probability"] for o in result["outcomes"]) == pytest.approx(1)
    assert updated.assess(a)["guaranteed_gain"] == 0


def test_lookup_risk_accounts_for_missing_wrong_and_contradictory_answers():
    original = domain(lambda d: d["a"])
    state = original.uncertain(model="equally likely configurations", weight=lambda _: 1)
    weak = SourceModel(a, availability=0.8, accuracy=0.75)
    risk = state.assess(weak)
    assert risk["risk"] == 0.25
    assert risk["expected_reduction"] == pytest.approx(0.8 * 0.25**2)
    assert risk["per_cost"] == pytest.approx(0.025)
    assert "Jackson" in risk["references"][0]["citation"]
    miss = state.suppose(weak, None)
    assert miss.masses == state.masses
    assert miss.attempts == ((weak, None),)
    with pytest.raises(ValueError, match="twice"):
        miss.assess(weak)
    after = state.suppose(weak, {"a": 1})
    assert after.estimate == pytest.approx(0.75)
    independently_checked = SourceModel(again, 1, 0.75)
    assert after.suppose(independently_checked, {"a": 0}).estimate == pytest.approx(0.5)
    assert after.assess(independently_checked)["previous"][0]["answer"] == {"a": 1}
    assert original.history == () and original.assess(a)["before"]["cases"] == 4
    assert state.assess(SourceModel(a, 0, 1))["expected_reduction"] == 0
    assert state.assess(SourceModel(a, 1, 0.5))["expected_reduction"] == 0
    assert state.assess(SourceModel(Check("free", ("a",), 0), 1, 1))["per_cost"] is None


def test_source_risk_matches_forward_update_even_for_impossible_reported_pairs():
    study = domain(
        lambda d: 7 * d["a"] - d["b"], reject=lambda d: "same source" if d["a"] != d["b"] else None
    )
    state = study.uncertain(model="prior odds", weight=lambda d: 3.0 if d["a"] else 7.0)
    pair = SourceModel(Check("joint", ("a", "b"), 3), 0.68, 0.82)
    info = state.assess(pair)
    assert len(info["outcomes"]) == 5
    assert sum(o["probability"] for o in info["outcomes"]) == pytest.approx(1)
    remaining = 0
    for r in info["outcomes"]:
        later = state.suppose(pair, r["answer"])
        assert r["estimate"] == pytest.approx(later.estimate)
        remaining += r["probability"] * later.risk
    assert info["expected_reduction"] == pytest.approx(state.risk - remaining)
    assert state.suppose(pair, dict(a=0, b=1)).estimate == pytest.approx(state.estimate)
    assert len(study.assess(pair.check)["outcomes"]) == 2
    fixed = study.revise(Finding("first", "adopted", "confirmed", {"a": 1}))
    known = fixed.uncertain(model="fixed", weight=lambda _: 2)
    assert known.assess(pair)["expected_reduction"] == 0
    assert known.suppose(pair, dict(a=0, b=0)).estimate == 6
    with pytest.raises(ValueError, match="No feasible"):
        known.suppose(SourceModel(a, 1, 1), dict(a=0))


def test_source_models_require_a_defined_target_a_declared_prior_and_possible_replies():
    with pytest.raises(ValueError, match="defined"):
        domain(lambda d: 1 if d["a"] else "unknown").uncertain(model="equal", weight=lambda _: 1)
    study = domain(lambda d: d["a"])
    for weight in (float("nan"), float("inf"), -1, 0):
        with pytest.raises(ValueError):
            study.uncertain(model="equal", weight=lambda _, w=weight: w)
    with pytest.raises(ValueError, match="assumptions"):
        study.uncertain(model="", weight=lambda _: 1)
    state = study.uncertain(model="large", weight=lambda _: 1e308)
    assert state.estimate == 0.5
    for rate in (-0.1, 1.1, float("nan")):
        with pytest.raises(ValueError):
            SourceModel(a, rate, 1)
        with pytest.raises(ValueError):
            SourceModel(a, 1, rate)
    for reply in (None, dict(a=True), dict(a=-1), {}, dict(b=1)):
        with pytest.raises(ValueError):
            state.suppose(SourceModel(a, 1, 0.86), reply)
    with pytest.raises(ValueError):
        state.suppose(SourceModel(a, 0, 1), dict(a=1))
    with pytest.raises(ValueError):
        state.assess(SourceModel(Check("typo", ("x",)), 1, 0.5))
