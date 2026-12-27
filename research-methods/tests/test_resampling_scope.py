"""Repetition, contrasts and identification are distinct questions."""

from collections import Counter

import pytest

from research_methods.method_references import method_references
from research_methods.sampling import draw_units, estimate_draws, resampling_interval
from research_methods.sensitivity import compare_sensitivity


def test_original_record_identity_is_independent_of_the_sampling_unit():
    original = [
        {"lang": "shos1248", "society": "Nd34", "value": 1},
        {"lang": "shos1248", "society": "Nd45", "value": 0},
    ]
    plan = draw_units(original, unit="lang", quota=2, replacement=True, repeats=5, seed=123)
    displayed = [dict(row, display="Shoshoni") for row in original]

    def share(ix):
        return sum(displayed[i]["value"] for i in ix) / len(ix)

    result = estimate_draws(plan, displayed, estimate=share)
    assert all(d.rows == (0, 1, 0, 1) and d.estimate == 0.5 for d in result.draws)
    assert all(d.state == "selected" for d in plan.draws)
    assert estimate_draws(result, displayed, estimate=sum).draws[0].estimate == 2
    with pytest.raises(ValueError, match="original input"):
        result.check_frame(original)
    for bad in [
        original[::-1],
        [original[0], dict(original[1], society="Nd35")],
        [original[0], dict(original[1], value=False)],
        [original[0], dict(original[1], value=0.0)],
        [original[0], dict(original[1], value=None)],
    ]:
        with pytest.raises(ValueError, match="original input"):
            estimate_draws(plan, bad, estimate=share)
    original[1]["society"] = "Nd35"
    with pytest.raises(ValueError, match="original input"):
        result.check_frame(original)


def rows():
    return [
        dict(
            unit_key=str(i),
            group="A" if i < 12 else "B",
            language_id="A" if i < 12 else str(i),
            weight=1,
            value=int(i < 12),
            outcome_observation="first" if i < 12 else str(i),
        )
        for i in range(30)
    ]


def compare(data, alternative, contrast=("B", "A"), **kwargs):
    return compare_sensitivity(
        data,
        {"other": alternative},
        target_key="test",
        contrast=contrast,
        bootstrap_replicates=499,
        seed=0,
        keep_draws=True,
        **kwargs,
    )["alternatives"]["other"]


def test_singleton_contrast_only_describes_the_successful_repetitions():
    actual = rows()
    result = compare(actual, actual)
    assert result["estimate"] == 1
    boot = result["bootstrap"]
    arm = boot["support"]["baseline"]["arms"][1]
    assert arm["languages"] == arm["observations"] == arm["largest_language_share"] == 1
    assert arm["contributing_rows"] == 12
    assert boot["clusters"] == 19 and boot["status"] == "insufficient_language_clusters"
    for endpoint in ("baseline", "alternative", "delta"):
        reported = boot[endpoint]
        assert reported["successful_replicates"] == 323
        assert reported["interval"] is None
        assert reported["observed_range"] == ([0, 0] if endpoint == "delta" else [1, 1])
        assert reported["interpretation"] == (
            "identity" if endpoint == "delta" else "insufficient_independent_units"
        )
    trace = boot["trace"]
    series = trace["series"]["alternative"]
    assert boot["references"] == method_references("bootstrap")
    assert all(s.design["references"] == boot["references"] for s in trace["series"].values())
    assert series.summary["not_estimable"] == 176
    for draw in series.draws:
        ix = [trace["frame"][i] for i in draw.rows]
        assert len(ix) == 19 + 11 * sum(x["unit_key"] == "0" for x in ix)
        if any(x["language_id"] == "A" for x in ix):
            assert draw.estimate == 1 and draw.reason is None
        else:
            assert draw.estimate is None and draw.reason == "alternative.comparison"
    assert "inference" not in estimate_draws(series, trace["frame"], estimate=len).design


def test_fixed_reference_only_resamples_the_other_arm():
    data = rows()
    for i, r in enumerate(data[12:]):
        r["value"] = int(i % 2 == 0)
    other = data[:-1]
    ordinary = compare(data, other, contrast=("A", "B"))["bootstrap"]
    assert ordinary["baseline"]["interval"] is None
    assert ordinary["baseline"]["observed_range"][0] < ordinary["baseline"]["observed_range"][1]
    boot = compare(data, other, contrast=("A", "B"), fixed_reference=True)["bootstrap"]
    assert boot["reference_mode"] == "fixed" and boot["clusters"] == 18
    assert boot["support"]["baseline"]["arms"][0]["fixed"]
    assert boot["alternative"]["interval"][0] < boot["alternative"]["interval"][1]
    trace = boot["trace"]
    assert len(trace["fixed"]) == 12
    for draw in trace["series"]["baseline"].draws:
        frame = [trace["frame"][i] for i in draw.rows]
        assert len(frame) == 18 and all(x["baseline_group"] == "B" for x in frame)
        assert draw.estimate == pytest.approx(sum(x["baseline_value"] for x in frame) / 18 - 1)
    with pytest.raises(ValueError, match="reference"):
        compare(data, data, contrast=None, fixed_reference=True)
    trace["fixed"][0]["baseline_value"] = 100
    with pytest.raises(ValueError, match="fixed reference"):
        trace["series"]["baseline"].check_frame(trace["frame"])


def test_fixed_and_unrelated_changes_do_not_reassign_random_clusters():
    original = [
        dict(unit_key=str(i), group=g, language_id=str(i), value=i, weight=1)
        for i, g in enumerate("ABBC")
    ]
    after = [dict(r) for r in original]
    after[0]["language_id"] = "reassigned"
    after[3]["language_id"] = "unrelated"
    result = compare(original, after, contrast=("A", "B"), fixed_reference=True)
    assert result["support"]["language_cluster_changed"] == ["0", "3"]
    boot = result["bootstrap"]
    assert boot["baseline"]["interval"] == [1, 2]
    fixed = boot["trace"]["fixed"][0]
    assert (fixed["baseline_language_id"], fixed["alternative_language_id"]) == ("0", "reassigned")


def test_one_observation_cannot_act_as_two_random_language_clusters():
    original = rows()
    original[0]["language_id"] = "other"
    other = [dict(r) for r in original]
    other[0]["outcome_observation"] = "new"
    result = compare(original, other)
    assert result["support"]["outcome_observation_changed"] == ["0"]
    assert result["bootstrap"]["observations_across_clusters"] == 1
    assert result["bootstrap"]["status"] == "observation_across_language_clusters"
    assert result["bootstrap"]["baseline"]["interval"] is None
    assert result["estimate"] == 1


def test_finite_mixed_sign_estimates_and_interpolation():
    values = [-1e308, 1e308]
    data = [dict(unit_key=str(i), weight=1, value=v) for i, v in enumerate(values)]
    assert compare_sensitivity(data, {}, target_key="x")["baseline"]["estimate"] == 0
    info = resampling_interval(values, independent_counts=[2])
    assert info["interval"] == pytest.approx([-9.5e307, 9.5e307])


def test_shared_languages_travel_together_and_unrelated_rows_have_no_mass():
    original = rows()
    other = [dict(r) for r in original]
    for data in (original, other):
        data.append(dict(unit_key="x", language_id="12", group="A", value=0, weight=12))
        data.append(dict(unit_key="y", language_id="extra", group="D", value=1, weight=4))
        data.append(dict(unit_key="z", language_id="other", group="A", value=1, weight=0))
    other[0]["weight"] = 2
    boot = compare(original, other)["bootstrap"]
    side = boot["support"]["baseline"]
    assert side["shared_languages"] == 1 and side["arms"][1]["languages"] == 2
    assert side["arms"][1]["largest_language_share"] == 0.5
    assert side["arms"][1]["observations"] is None
    trace = boot["trace"]
    assert len(trace["frame"]) == 31
    assert boot["delta"]["interpretation"] == "percentile"
    for draw in trace["series"]["delta"].draws:
        drawn = Counter(trace["frame"][i]["unit_key"] for i in draw.rows)
        assert drawn["12"] == drawn["x"]
        if draw.estimate is not None:

            def calculate(data, drawn=drawn):
                used = [r for r in data if r["group"] == "A" and drawn[r["unit_key"]]]
                num = sum(r["weight"] * r["value"] * drawn[r["unit_key"]] for r in used)
                den = sum(r["weight"] * drawn[r["unit_key"]] for r in used)
                return num / den

            assert draw.estimate == pytest.approx(calculate(other) - calculate(original))


def test_resampling_interval_distinguishes_identity_from_a_narrow_distribution():
    info = resampling_interval([None, 1, 1, 1], independent_counts=[15, 11])
    assert info["interpretation"] == "collapsed_percentiles" and info["interval"] is None
    assert resampling_interval([1, 2], independent_counts=[1, 8])["interval"] is None
    assert resampling_interval([None, 2], independent_counts=[2])["interval"] is None
    with pytest.raises(ValueError, match="zero"):
        resampling_interval([1], independent_counts=[2], identical=True)
