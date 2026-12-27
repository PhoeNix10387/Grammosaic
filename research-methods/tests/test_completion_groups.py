from itertools import product

import numpy as np
import pytest
from scipy.special import betaln, softmax

from research_methods.completion import Population
from research_methods.completion_analysis import analyze
from research_methods.completion_groups import event_frontier, group_scenarios, validate_groups

OPTIONS = dict(event=1, group="region", rationale="Exchangeable simulation groups", seed=141)


def frame(groups):
    return Population.from_rows(
        [
            dict(
                unit_id=f"{i}:{j}",
                region=i,
                risk=i % 2,
                source=[str(i) if j else str(i // 2)],
                target=v,
            )
            for i, group in enumerate(groups)
            for j, v in enumerate(group)
        ],
        kind="binary",
        levels=[0, 1],
    )


def test_frontier_agrees_with_all_assignments():
    for vals in product([None, 0, 1], repeat=4):
        p = frame([vals])
        for threshold in (0, 0.25, 0.5, 0.8, 1):
            result = event_frontier(p, event=1, threshold=threshold)
            share = [(vals.count(1) + k) / 4 for k in range(vals.count(None) + 1)]
            assert (result["lower"], result["upper"]) == (min(share), max(share))
            assert result["minimum_events_to_reach"] == next(
                (k for k, v in enumerate(share) if v >= threshold), None
            )
            assert result["minimum_events_to_exceed"] == next(
                (k for k, v in enumerate(share) if v > threshold), None
            )


def test_whole_draws_preserve_groups_and_never_mutate_observations():
    p = frame([[1] * 4, [0] * 4, [None] * 4, [None] * 4])
    base, donor, shift = group_scenarios(p, **OPTIONS, correlation=1, sensitivity_log_odds=2)
    for arm in (base, donor, shift):
        for d in arm.repetitions:
            assert set(d.values) == set(p.missing)
            for i in (2, 3):
                assert len({d.values[f"{i}:{j}"] for j in range(4)}) == 1
        assert analyze(arm, event=1, cluster="region", estimand="share").summary["interval"]
    for d in donor.repetitions:
        assert len({d.donors[f"2:{j}"] for j in range(4)}) == 4
    assert shift.details["changed_draws"]["repetitions"] > 0
    assert all(p.values[k] is None for k in p.missing)


def test_predictive_distribution_against_integrated_beta_binomial():
    p = frame([[1, 1], [0, 1], [None, None]])
    model, _ = group_scenarios(p, **OPTIONS, correlation=0.25, imputations=10000)
    x = (np.arange(1001) + 0.5) / 1001
    a, b = 3 * x, 3 * (1 - x)
    weights = softmax(betaln(a + 2, b) + betaln(a + 1, b + 1) - 2 * betaln(a, b))
    both = sum(sum(d.values.values()) == 2 for d in model.repetitions) / 10000
    assert both == pytest.approx(weights @ (a * (a + 1) / 12), abs=0.015)


def test_support_is_method_specific_and_explicit():
    p = frame([[1, 0], [1, 1], [None] * 2, [None] * 3])
    base, donor = group_scenarios(p, **OPTIONS, correlation=1)
    assert set(base.unsupported) == set(p.missing)
    assert len(donor.unsupported) == 3
    assert (
        analyze(donor, event=1, cluster="region", estimand="share").summary["status"]
        == "unsupported"
    )
    assert all(s.unsupported for s in group_scenarios(p, **OPTIONS, strata=["risk"]))
    with pytest.raises(ValueError, match="wholly"):
        group_scenarios(frame([[1, None]]), **OPTIONS)
    with pytest.raises(ValueError, match="Explain"):
        group_scenarios(p, **{**OPTIONS, "rationale": ""})


def test_shared_source_purge_removes_whole_group_and_score_is_blind():
    def fold(v):
        p = frame([[v, v], [0, 1], [1, 0], [1, 1], [0, 0], [None, None]])
        result = validate_groups(p, **OPTIONS, purge_links=["source"])
        assert len(result["folds"]) == 5
        return next(f for f in result["folds"] if "0:0" in f["test"])

    a, b = fold(0), fold(1)
    assert set(a["purged"]) == {"1:0", "1:1"}
    assert len(a["train"]) == 6
    for name, arm in a["methods"].items():
        assert arm["predicted_share"] == b["methods"][name]["predicted_share"]
        assert arm["share_error"] - b["methods"][name]["share_error"] == pytest.approx(1)


@pytest.mark.parametrize("seed", [None, True, -1, 2.5])
def test_seed_required_even_without_scoreable_groups(seed):
    opts = dict(OPTIONS, seed=seed)
    p = frame([[None]])
    for fn in (group_scenarios, validate_groups):
        with pytest.raises(ValueError, match="seed"):
            fn(p, **opts)


@pytest.mark.parametrize(("n", "events"), [(6, 5), (3, 1)])
def test_tipping_count_uses_same_float_as_reported_share(n, events):
    p = frame([[1] * events + [0] * (n - events)])
    share = events / n
    cut = event_frontier(p, event=1, threshold=share)
    assert cut["minimum_events_to_reach"] == 0 and cut["minimum_events_to_exceed"] is None
    assert (
        event_frontier(p, event=1, threshold=np.nextafter(share, 1))["minimum_events_to_reach"]
        is None
    )
    assert (
        event_frontier(p, event=1, threshold=np.nextafter(share, 0))["minimum_events_to_exceed"]
        == 0
    )


def test_perfect_dependence_only_assumed_in_strata_receiving_predictions():
    p = frame([[1, 1], [0, 1], [0, 0], [0, 0], [None, None]])
    model, _ = group_scenarios(p, **OPTIONS, correlation=1, strata=["risk"])
    assert not model.unsupported
    assert model.original_values()["1:0"] == 0
    assert model.original_values()["1:1"] == 1
