"""Finite pairing × social gaps, using manually derived contrasts."""

from fractions import Fraction

import pytest

from research_methods.identification import Unknown, configurations
from research_methods.linkage import Linkage
from research_methods.robustness import group_contrasts

BASE = {"first": "A", "second": None, "b": "B", "c": "C", "d": "D"}
CHOICES = {"site": {"first": {}, "second": {"first": None, "second": "A"}}}
FIXED = {("north",): 1, ("south",): 1}


def four_languages(weighting, *, seed=None):
    stored = []
    size = {"first": "town", "b": "small", "c": "small", "d": "town"}
    kw = dict(target="town minus small", assumptions="unknown size in one of two groups")

    def run(links):
        def estimate(fills):
            rows = [
                dict(
                    unit_key=s,
                    language_id=lang,
                    area="north" if lang in "AB" else "south",
                    value=int(lang in "AC"),
                    group=(size | fills)[s],
                    weight=1,
                )
                for s, lang in links.items()
                if lang
            ]
            result = group_contrasts(
                rows,
                strata=["area"],
                contrast=("small", "town"),
                weighting=weighting,
                observation="language_id",
            )
            stored.append(result)
            if pooling:
                return result["all"]["estimate"]
            return "no town in north" if result["missing_strata"] else result["estimate"]

        gaps = [
            Unknown(s, "missing", ("town", "small"))
            for s, lang in links.items()
            if lang and s not in size
        ]
        return configurations(gaps, estimate, **kw)

    pooling = weighting == "pooled"
    if pooling:
        # Same contrast in both regions, regardless of whether a stratum has two groups.
        weighting = "equal"
    return Linkage(BASE, CHOICES).propagate(
        run, seed=seed, draws=None if seed is None else 4, **kw
    ), stored


def test_lost_stratum_never_inherits_the_observed_region_mean():
    fixed, records = four_languages(FIXED)
    assert len(records) == 3
    assert [len(x.result.cases) for x in fixed.trials] == [1, 2]
    assert [r["estimate"] for r in records] == [0, 0, None]
    assert {g["stratum"]: g["estimate"] for g in records[0]["groups"]} == {
        ("north",): 1,
        ("south",): -1,
    }
    assert records[2]["missing_strata"] == [("north",)]
    assert records[2]["supported_estimate"] == -1
    assert fixed.trials[1].result.cases[1].reason == "no town in north"
    assert fixed.status == "conditional" and fixed.bounds is None
    assert "lower" not in fixed.summary() and fixed.summary()["seen_lower"] == 0
    supported, _ = four_languages("equal")
    assert supported.bounds == (-1, 0)
    pooled, rows = four_languages("pooled")
    assert pooled.bounds == pytest.approx((-2 / 3, 0))
    assert [side["weight_denominator"] for side in rows[-1]["all"]["groups"]] == [3, 1]
    minimum, _ = pooled.extrema()
    assert pooled.trials[minimum[0]].selection == {"site": "second"}
    assert minimum[1].assignment == {"second": "small"}


KW = dict(target="fixed target", assumptions="given places and partial orders")


def test_incomplete_search_infeasibility_and_different_targets():
    subset, _ = four_languages("equal", seed=0)
    assert subset.bounds is None and subset.status == "explored"
    assert subset.summary()["assignments"] == 4
    plan = Linkage(BASE, CHOICES, forbidden=[({"site": "first"}, "wrong year")])
    rejected = plan.propagate(lambda _: 0, reject=lambda _: "conflict", **KW)
    assert rejected.status == "infeasible"
    assert [x.reason for x in rejected.trials] == ["wrong year", "conflict"]
    missing = plan.propagate(lambda _: "no observations", **KW)
    assert missing.status == "undefined" and missing.bounds is None

    def trial(**opts):
        return configurations(
            [Unknown("u", "missing", (0, 1))], lambda d: Fraction(d["u"], 3), **(KW | opts)
        )

    lower, upper = plan.propagate(lambda _: trial(), **KW).bounds
    assert (lower, upper) == (0, Fraction(1, 3))
    partial = plan.propagate(lambda _: trial(draws=2, seed=0), **KW)
    assert partial.bounds is None and partial.status == "explored"
    with pytest.raises(ValueError, match="same target"):
        plan.propagate(lambda _: trial(target="different population"), **KW)


def test_nested_law_preserves_both_sources_of_variation_and_undefined_mass():
    from research_methods.linkage import AssignmentLaw

    def law(options):
        return AssignmentLaw(options, "design of this artificial example", "known generating law")

    links = law({("first",): 0.5, ("second",): 0.5})
    inner = {
        ("first",): law({(): 1}),
        ("second",): law({("town",): 0.5, ("small",): 0.5}),
    }
    mixed = links.mixture(four_languages("pooled")[0], conditional=inner)
    assert mixed["expectation"] == pytest.approx(-1 / 6)
    assert mixed["within_variance"] == pytest.approx(1 / 18)
    assert mixed["between_variance"] == pytest.approx(1 / 36)
    assert mixed["input_variance"] == pytest.approx(1 / 12)
    fixed, _ = four_languages(FIXED)
    incomplete = links.mixture(fixed, conditional=inner)
    assert incomplete["undefined_probability"] == 0.25
    assert incomplete["expectation"] is incomplete["input_variance"] is None
    with pytest.raises(ValueError, match="full enumeration"):
        links.mixture(four_languages("pooled", seed=8)[0], conditional=inner)
    with pytest.raises(ValueError, match="feasible states"):
        links.mixture(fixed, conditional=inner | {("second",): law({("town",): 1.0})})
    with pytest.raises(ValueError, match="active enumeration"):
        links.mixture(fixed, conditional={})
    # A deterministic full specification can assign zero mass to an undefined state.
    inner[("second",)] = law({("town",): 1, ("small",): 0})
    supported = links.mixture(fixed, conditional=inner)
    assert supported["expectation"] == supported["input_variance"] == 0
