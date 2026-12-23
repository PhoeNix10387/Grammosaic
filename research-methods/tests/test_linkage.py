import pytest

from research_methods.linkage import AssignmentLaw, Linkage

BASE = {"s": "A", "t": "B", "u": "C"}
CHOICES = {
    "first": {"original": {}, "swap": {"s": "B", "t": "A"}},
    "last": {"include": {}, "omit": {"u": None}},
}
KW = dict(target="number of complete links", assumptions="possible transfer")
LAW = dict(basis="external calibration sample", reliability="validated on disjoint records")


def test_joint_changes_constraints_and_undefined_mass():
    plan = Linkage(BASE, CHOICES, forbidden=[({"first": "swap", "last": "omit"}, "same source")])
    result = plan.compare(lambda d: sum(k is not None for k in d.values()), **KW)
    assert result.bounds == (2, 3) and result.excluded == 1
    assert result.cases[-1].reason == "same source"
    probabilities = {
        ("original", "include"): 0.5,
        ("original", "omit"): 0.3,
        ("swap", "include"): 0.2,
    }
    joint = AssignmentLaw(probabilities, **LAW)
    assert joint.average(result)["expectation"] == pytest.approx(2.7)
    missing = plan.compare(lambda d: 3 if d["u"] else "lost comparison", **KW)
    assert missing.bounds is None and missing.status == "conditional"
    assert joint.average(missing)["undefined_probability"] == 0.3
    assert joint.average(missing)["expectation"] is None
    assert plan.assignment(dict(first="swap", last="include")) == dict(s="B", t="A", u="C")
    with pytest.raises(ValueError, match="same source"):
        plan.assignment(dict(first="swap", last="omit"))
    with pytest.raises(ValueError, match="joint law"):
        AssignmentLaw({("original", "include"): 1}, **LAW).average(result)
    with pytest.raises(ValueError, match="evidence"):
        AssignmentLaw(probabilities, "", "self rating")
    with pytest.raises(ValueError, match="normalized"):
        AssignmentLaw(dict.fromkeys(probabilities, 0.7), **LAW)


def test_no_possible_assignment_or_partial_search_is_not_a_bound():
    plan = Linkage(BASE, CHOICES)
    impossible = plan.compare(lambda _: 3, reject=lambda _: "incompatible", **KW)
    assert impossible.status == "infeasible" and impossible.bounds is None
    search = plan.compare(lambda _: 3, draws=2, seed=22, **KW)
    assert search.status == "explored" and search.bounds is None
    assert "lower" not in search.summary() and search.summary()["seen_lower"] == 3
    with pytest.raises(ValueError, match="full enumeration"):
        AssignmentLaw({("original", "omit"): 1}, **LAW).average(search)
    with pytest.raises(ValueError, match="same source"):
        Linkage(BASE, dict(CHOICES, again={"omit": {"s": None}}))
    with pytest.raises(ValueError, match="same complete"):
        Linkage(BASE, {"bad": {"b": {}, "c": {"s": "A"}}})
