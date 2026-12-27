from copy import deepcopy
from dataclasses import replace
from random import Random

import pytest

from research_methods.blind_prediction import (
    PredictionStudy,
    fold_audit,
    release,
    score_cases,
    summarize,
)
from research_methods.holdouts import split_records


def plan(**kwargs):
    source = dict(
        kind="numeric", available="at_prediction", rationale="Contemporaneous", relation="distinct"
    )
    return PredictionStudy.model_validate(
        dict(
            target="outcome",
            unit="key",
            kind="categorical",
            levels=["no", "yes"],
            auxiliaries=[
                dict(source, name="signal"),
                dict(source, name="noise"),
                dict(source, name="future", available="later"),
                dict(source, name="alias", sources=["outcome"]),
            ],
            designs=[dict(name="other region", blocks=["region"])],
            audit=["language", "region"],
            strategy="training_selection",
        )
        | kwargs
    )


def setup(tx):
    records = tx.prepare(
        [
            dict(
                key=f"private-{i}",
                outcome=tx.levels[i % 2] if tx.levels else i,
                signal=i % 2,
                noise=i,
                future=f"future-{i}",
                alias=i % 2,
                region=i // 4,
                language=f"language-{i // 2}",
            )
            for i in range(12)
        ]
    )
    split = split_records(
        records, unit="key", target="outcome", design=tx.designs[0], audit=tx.audit
    )
    return records, split.partitions[0]


def test_numpy_codes_do_not_create_false_unseen_levels_or_abstentions():
    import numpy as np

    tx = plan()
    original, p = setup(tx)
    mixed = tx.prepare([
        dict(r, region=np.int32(r["region"]), outcome=np.str_(r["outcome"]))
        for r in original
    ])
    assert mixed == original
    cases = score_cases(
        tx, mixed, p, p.test,
        {str(j): [np.float32(0.25), np.float64(0.75)] for j in range(len(p.test))},
    )
    assert all(row["predicted"] == [0.25, 0.75] and not row["reason"] for row in cases)


def test_training_and_forecast_views_do_not_change_for_different_heldout_answers():
    study = plan()
    records, p = setup(study)
    selected = ["signal"]

    def views(rows):
        return [release(study, rows, p, seed=42, selected=s) for s in (None, selected)]

    twin = deepcopy(records)
    for i in p.test:
        twin[i]["outcome"] = "no"
        twin[i]["future"] = "canary"
        twin[i]["alias"] = twin[i]["outcome"]
    assert views(twin) == views(records)
    assert fold_audit(study, records, p) == fold_audit(study, twin, p)
    (_, training), (_, forecast) = views(records)
    assert "private-" not in repr(training) and "language-" not in repr(training)
    assert set(training["task"]["candidates"]) == {"signal", "noise"}
    assert set(forecast["task"]["candidates"]) == {"signal"}
    assert all(set(r) == {"id", "x"} for r in forecast["rows"])
    assert all(set(r["x"]) == {"signal"} for r in forecast["rows"])
    with pytest.raises(ValueError, match="released"):
        release(study, records, p, seed=42, selected=["alias"])
    with pytest.raises(ValueError, match="fixed"):
        release(plan(strategy="fixed"), records, p, seed=42, selected=selected)
    assert len(study.references) == 4


def test_private_order_is_independent_of_file_sorting_and_worker_randomness():
    study = plan(auxiliaries=[], audit=[], strategy="fixed")
    records = [dict(key=str(i), outcome=study.levels[i // 10], region=i % 2) for i in range(20)]

    def views(rows, seed, key):
        split = split_records(rows, unit="key", target="outcome", design=study.designs[0])
        for part in split.partitions:
            for selected in (None, []):
                order, request = release(
                    study, rows, part, seed=seed, selected=selected, order_key=key
                )
                assert set(request) == {"seed", "rows", "phase", "task"}
                assert request.pop("seed") == seed
                yield [rows[i]["key"] for i in order], request

    key = b"host-only"
    original = list(views(records, 9, key))
    assert original == list(views(records[::-1], 9, key))
    assert original == list(views(records[1::2] + records[::2], 54, key))
    assert original != list(views(records, 9, b"another host key"))
    for keys, request in original:
        if request["phase"] == "predict":
            assert request["rows"] == [dict(id=str(i), x={}) for i in range(10)]
            ranks = list(range(10))
            Random(9).shuffle(ranks)
            assert [int(k) // 10 for k in keys] != [i // 5 for i in ranks]


def test_disjointness_is_checked_even_on_externally_supplied_partitions_and_orders():
    study = plan()
    records, p = setup(study)
    for bad in (
        replace(p, train=(*p.train, p.test[0])),
        replace(p, test=(*p.test, p.test[0])),
        replace(p, train=(-1,)),
        replace(p, train=(True,)),
        replace(p, test=(len(records),)),
        replace(p, purged=p.test),
    ):
        with pytest.raises(ValueError):
            release(study, records, bad, seed=0)
        with pytest.raises(ValueError):
            score_cases(study, records, bad, bad.test, {})
    with pytest.raises(ValueError):
        score_cases(study, records, p, list(map(float, p.test)), {})
    records[p.test[0]]["key"] = records[p.train[0]]["key"]
    with pytest.raises(ValueError, match="disjoint"):
        release(study, records, p, seed=0)


def test_partial_predictions_are_paired_against_the_right_baseline():
    study = plan()
    records, p = setup(study)
    ids, test = release(study, records, p, seed=6, selected=["signal"])
    y = test["rows"][0]["x"]["signal"]
    cases = score_cases(
        study, records, p, ids, {"0": [1 - y, y], "1": [1, 1], "2": {"reason": "unknown stratum"}}
    )
    assert cases[0]["position"] == ids[0]
    assert cases[2]["reason"] == "unknown stratum"
    assert cases[3]["reason"] == "no_prediction"
    s = summarize(study, cases)
    assert s["test"] == s["baseline_supported"] == 4
    assert s["supported"] == 1
    assert s["improvement"] == s["baseline_paired"] == 0.5
    failed = summarize(study, score_cases(study, records, p, ids, {}, failure="fit failed"))
    assert failed["loss_paired"] is None and failed["reasons"] == {"fit failed": 4}
    with pytest.raises(ValueError):
        score_cases(study, records, p, ids[:-1], {})
    with pytest.raises(ValueError):
        score_cases(study, records, p, ids, {"private": None})


def test_ordinal_levels_and_numeric_losses_have_distinct_scales():
    study = plan(kind="ordinal", levels=[2, 1, 3])
    assert any("Epstein" in source["citation"] for source in study.references)
    rows, p = setup(study)
    a = score_cases(study, rows, p, p.test, dict.fromkeys("0123", [0, 0, 1]))
    assert set(c["loss"] for c in a) == {1, 2}
    assert summarize(study, a)["improvement"] == -1.25
    other = plan(kind="numeric", levels=[])
    rows, p = setup(other)
    cases = score_cases(
        other, rows, p, p.test, {str(k): rows[i]["outcome"] - 5 for k, i in enumerate(p.test)}
    )
    assert summarize(other, cases)["loss_paired"] == 5


def test_blocked_candidates_are_not_grouping_side_channels():
    with pytest.raises(ValueError, match="grouping"):
        plan(audit=["alias"])
    with pytest.raises(ValueError, match="grouping"):
        plan(designs=[dict(name="after the fact", blocks=["future"])])
