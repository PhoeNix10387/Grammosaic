import json
from copy import deepcopy

import pytest

from research_methods import auxiliary_prediction as ap
from research_methods.holdouts import Holdout


def rows():
    return [
        dict(
            unit_id=f"s{i}",
            target="yes" if i % 2 else "no",
            family=f"G{i // 12}",
            predictors=dict(
                base=None if i == 1 else "b", x=None if i % 12 == 0 else i % 2, alias=i % 2
            ),
            bibliography=dict(y=[f"y{i}"], base=[f"b{i}"], x=[f"x{i}"]),
        )
        for i in range(60)
    ]


def compare(data, **changes):
    item = dict(
        kind="categorical", available="at_prediction", rationale="survey", relation="distinct"
    )
    options = dict(
        target="y",
        event="yes",
        nominations=dict(base=item, x=item, alias=dict(item, sources=["y"])),
        required_predictors=["base"],
        outer=Holdout(name="family", blocks=["family"]),
        inner=Holdout(name="family", blocks=["family"], folds=3),
        seeds=[7],
        isolation="target",
    )
    return ap.compare_auxiliary_predictions(data, **(options | changes))


def test_mask_and_rank_on_training_only(monkeypatch):
    data = rows()
    original = ap.donor_distribution

    def check(model, row):
        assert set(row) == {"unit_id", "predictors"}
        assert set(row["predictors"]) == {"base", "x"}
        return original(model, row)

    monkeypatch.setattr(ap, "donor_distribution", check)
    result = compare(data)
    json.dumps(result, allow_nan=False)
    assert result["excluded"] == {"alias": ["target_lineage"]}
    for f in result["folds"]:
        audit = f["selection"]
        assert audit["selected_predictors"] == ["base"]
        assert audit["added"] == "x"
        (score,) = audit["candidate_scores"]
        assert score["strict_exclusion"] == "incomplete_support"
        assert score["strategy_gain"] == pytest.approx(
            score["paired_baseline"]
            * score["supported_count"]
            / (2 * audit["baseline_supported_count"])
        )
    held = result["folds"][0]["test"]
    for r in data:
        if r["unit_id"] in held:
            r["target"] = "no" if r["target"] == "yes" else "yes"
    altered = compare(data)
    assert result["folds"][0]["selection"] == altered["folds"][0]["selection"]
    for a, b in zip(result["cases"], altered["cases"], strict=True):
        if a["fold"] == 0:
            assert a == dict(b, y=1 - b["y"])


def test_paired_coverage_recovery_and_calibration():
    r = compare(rows(), seeds=[7, 8])
    s = r["summary"]
    assert (s["scored"], s["distinct_scored"], s["held_out"]) == (118, 59, 120)
    assert (s["expanded"], s["fallback"], s["unsupported"]) == (108, 10, 2)
    assert s["expanded_brier"] == 0
    assert s["paired_change"] == pytest.approx(s["expanded_change"] * 108 / 118)
    assert s["strict_change"] == 0
    assert s["strategy_bias"] == pytest.approx(s["strategy_rate"] - s["observed_rate"])
    assert sum(b["units"] for b in s["strategy_calibration"]) == 118
    for case in r["cases"]:
        if case["source"] == "unsupported":
            assert case["point"] is case["base"] is None
        if case["source"] == "fallback":
            assert case["point"] == case["base"]
            assert case["reason"] == "missing_predictor"


def test_work_keys_span_measurements_and_unknowns_are_explicit():
    data = rows()
    data[0]["bibliography"].pop("x")  # no value
    data[1]["bibliography"].pop("x")  # value without a citation
    data[2]["bibliography"].pop("y")
    data[3]["bibliography"]["x"] = [" y14 "]
    data[4]["bibliography"]["y"] = ["y15"]
    target = compare(data)
    assert {r["unit_id"] for r in target["withheld"]} == {"s2"}
    test = next(f for f in target["folds"] if "s3" in f["test"])
    assert test["shared_works"]["s3"] == {"x": ["y14"]}
    assert "s15" in test["purged"]
    all_works = compare(data, isolation="all")
    assert {r["unit_id"] for r in all_works["withheld"]} == {"s1", "s2"}
    assert all(not f["shared_works"] for f in all_works["folds"])
    assert "s14" in next(f for f in all_works["folds"] if "s3" in f["test"])["purged"]


def test_empty_support_and_mixed_type_event():
    data = rows()
    for i, r in enumerate(data):
        r["target"] = True if i % 2 else 1
        r["bibliography"]["y"] = ["single"]
    out = compare(data, event=True)
    assert sum(c["y"] for c in out["cases"]) == 30
    assert out["summary"]["strategy_brier"] is None
    assert out["summary"]["unsupported"] == 60
    with pytest.raises(ValueError, match="eligible"):
        compare(data, required_predictors=["alias"])
    with pytest.raises(ValueError, match="distinct original"):
        compare([*data, deepcopy(data[0])])
    with pytest.raises(ValueError, match="outer purge"):
        compare(data, outer=Holdout(name="other", purge_links=["extra"]))


def test_partial_keys_in_both_directions_and_custom_typed_codes():
    data = rows()
    for i, r in enumerate(data):
        r["target"] = [True, 1, 1.0, "1"][i % 4]
        r["incomplete_bibliography"] = ["x"]
        r["bibliography"]["x"] = ["common"]
    for event in (1, True, 1.0, "1"):
        out = compare(data, event=event)
        assert all(
            c["y"] == int(type(data[int(c["unit_id"][1:])]["target"]) is type(event))
            for c in out["cases"]
        )
        assert sum(len(f["shared_works"]) for f in out["folds"]) == 55
    assert len(compare(data, isolation="all")["withheld"]) == 55
    assert compare(data, event="unseen")["summary"]["observed_rate"] == 0
