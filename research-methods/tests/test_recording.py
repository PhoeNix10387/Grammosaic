"""Independent finite-frame checks for outcome-dependent recording."""

from itertools import product

import numpy as np
import pytest

from research_methods.diagnostics import recording_profile


def profile(n, recorded, events, other_events=0, other_negatives=0, **kwargs):
    return recording_profile(
        range(n),
        range(recorded),
        present=[*range(events), *range(recorded, recorded + other_events)],
        absent=[*range(events, recorded), *range(n - other_negatives, n)],
        **kwargs,
    )


def test_identical_observed_data_support_both_selection_and_a_real_difference():
    a, b = [profile(100, 50, i) for i in (25, 40)]
    assert a["coverage"] == b["coverage"] == 0.5
    assert a["recorded"]["event_rates"] == (0.5, 0.5)
    assert b["recorded"]["event_rates"] == (0.8, 0.8)
    assert a["conditional"] is b["conditional"] is None
    assert a["frame"]["event_counts"] == (25, 75)
    assert b["frame"]["event_counts"] == (40, 90)
    for total, yes in [(50, 0.8), (80, 0.5)]:
        scenario = profile(100, 50, 40, assumed_total=total)
        for key in ("frame", "unresolved_rows", "recorded", "unrecorded"):
            assert scenario[key] == b[key]
        assert scenario["conditional"]["basis"] == "hypothetical"
        (table,) = scenario["conditional"]["endpoints"]
        assert table["unrecorded_present"] == total - 40
        assert table["recorded_if_present"] == yes
        assert table["recorded_if_absent"] == (0.2 if total == 50 else 0.5)


def test_purposeful_checks_only_resolve_their_own_units():
    result = profile(100, 50, 25, 8, 1)
    assert result["frame"]["event_counts"] == (33, 74)
    assert result["unrecorded"]["unresolved"] == 41
    assert result["unresolved_rows"] == list(range(58, 99))
    assert result["recorded"] == profile(100, 50, 25)["recorded"]
    assert result["conditional"] is None
    complete = profile(100, 50, 25, 40, 10)["conditional"]
    assert complete["basis"] == "complete"
    assert complete["event_total"] == 65
    assert complete["endpoints"][0]["recorded_if_absent"] == 25 / 35


def test_joint_limits_match_exhaustive_assignments_including_ambiguous_codes():
    keys = ["t", "a", "r", "g"]
    # A recorded item can be undecidable. An unrecorded one can later be verified.
    for states in product([True, False, None], repeat=len(keys)):
        unknown = [i for i, s in enumerate(states) if s is None]
        possible = {}
        for values in product([0, 1], repeat=len(unknown)):
            complete = list(states)
            for i, v in zip(unknown, values, strict=True):
                complete[i] = v
            possible.setdefault(sum(complete), set()).add(sum(complete[:2]))
        for n, counts in possible.items():
            result = recording_profile(
                iter(keys), reversed(keys[:2]),
                present=[k for k, s in zip(keys, states, strict=True) if s is True],
                absent=[k for k, s in zip(keys, states, strict=True) if s is False],
                assumed_total=np.int64(n),
            )
            assert result["unresolved_rows"] == unknown
            assert result["frame"]["event_counts"] == (min(possible), max(possible))
            ends = result["conditional"]["endpoints"]
            assert [r["recorded_present"] for r in ends] == sorted({min(counts), max(counts)})
            for row in ends:
                y = row["recorded_present"]
                assert row["unrecorded_present"] == n - y
                assert row["recorded_absent"] + row["unrecorded_absent"] == 4 - n
                assert row["recorded_if_present"] == (y / n if n else None)
                assert row["recorded_if_absent"] == ((2 - y) / (4 - n) if n < 4 else None)


def test_empty_stratum_is_undefined_and_repeated_evidence_has_one_vote():
    result = recording_profile(
        ["001", "1"], [], present=["001", "001"], absent=["1"]
    )
    assert result["recorded"]["event_rates"] is None
    assert result["unrecorded"]["event_rates"] == (0.5, 0.5)
    assert result["conditional"]["endpoints"][0]["recorded_if_absent"] == 0
    assert profile(4, 4, 1)["unrecorded"]["event_rates"] is None


@pytest.mark.parametrize("n", [True, 0, 5, 1.5, "3"])
def test_incompatible_scenarios_cannot_silently_replace_evidence(n):
    with pytest.raises(ValueError, match="event count"):
        profile(5, 3, 1, assumed_total=n)


@pytest.mark.parametrize(
    "keys,recorded,present,absent",
    [
        ([], [], [], []),
        ([1, 1], [1], [], []),
        ([1], [True], [], []),
        ([1], [], [2], []),
        ([1], [], [], ["1"]),
        ([1], [1], [1], [1]),
    ],
)
def test_no_silent_key_repair_or_conflict_resolution(keys, recorded, present, absent):
    with pytest.raises(ValueError):
        recording_profile(keys, recorded, present=present, absent=absent)
