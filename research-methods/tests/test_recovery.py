"""Performance is evaluated on the original target after partial masking."""

import pytest

from research_methods.blind_prediction import PredictionStudy, release
from research_methods.holdouts import split_records
from research_methods.recovery import RecoveryFrame, RecoveryTarget, recovery_summary


def scheme(**values):
    return PredictionStudy(
        **(
            dict(
                unit="id",
                target="y",
                kind="categorical",
                levels=[0, 1, 2],
                auxiliaries=[],
                strategy="fixed",
                designs=[dict(name="transfer", blocks=["zone"])],
            )
            | values
        )
    )


def test_previously_known_unmasked_labels_are_retained_and_group_identity_stays_host_only():
    measure = RecoveryTarget(
        name="comparison",
        event=[1],
        inapplicable=[2],
        group="private",
        comparison=[1],
        reference=[0],
        weight_by=["private"],
    )
    s = scheme(recovery=[measure])
    records = [
        dict(id=str(i), y=y, private=int(i < 3), zone=i % 2)
        for i, y in enumerate([0, 1, 2, 1, 0, None])
    ]
    split = split_records(records, unit="id", target="y", design=s.designs[0], seed=993)
    tr, request = release(s, records, split.partitions[0], seed=8)
    assert tr and "private" not in str(request) and "recovery" not in request["task"]
    f = RecoveryFrame(s, records, measure)
    assert f.truth["estimate"] == 0
    result = f.evaluate([dict(position=1, unit_id="1", predicted=[0.25, 0.5, 0.25])])
    assert result["masked"] == 1 and result["excluded"] == {"unrecorded": 1}
    m = result["methods"]
    assert m["baseline"]["status"] == "unsupported"
    assert m["observed"]["error"] == m["weighted"]["error"] == -0.5
    assert m["predicted"]["cells"][0]["denominator"] == 1.75
    assert m["predicted"]["error"] == pytest.approx(0.5 / 1.75 - 0.5)
    # The case index must refer to the frozen unit.
    with pytest.raises(ValueError, match="actual key"):
        f.evaluate([dict(position=0, unit_id="2")])
    with pytest.raises(ValueError, match="once"):
        f.evaluate([dict(position=0, unit_id="0")] * 2)


def test_failure_remainders_and_paired_errors_are_reported_on_their_own_denominators():
    s = scheme(kind="numeric", levels=[])
    target = RecoveryTarget(name="mean", weight_by=["zone"])
    records = [dict(id=k, y=y, zone=k) for k, y in enumerate([4, 2, 3])]
    f = RecoveryFrame(s, records, target)
    results = [
        f.evaluate([dict(position=0, unit_id=0, predicted=x, baseline=2)]) for x in [4, 3, None]
    ]
    results.append(f.evaluate([]))
    summary = recovery_summary(results)
    assert summary["attempts"] == 4
    assert summary["methods"]["weighted"]["without_estimate"] == 4
    assert summary["methods"]["predicted"]["statuses"] == dict(
        estimated=2, unsupported=1, no_held_out_target=1
    )
    pair = summary["paired"]["observed"]
    assert pair["absolute_error_change"]["n"] == 2
    assert pair["absolute_error_change"]["mean"] == pytest.approx(-1 / 3)
    assert pair["absolute_error_change"]["mcse"] is None
    independent = recovery_summary(results, independent=True)
    assert independent["paired"]["observed"]["absolute_error_change"]["mcse"] == pytest.approx(
        1 / 6
    )
    assert summary["methods"]["predicted"]["mae"]["mean"] == pytest.approx(1 / 6)


def test_typed_codebook_and_weighting_support():
    with pytest.raises(ValueError, match="leave at least"):
        scheme(recovery=[dict(name="event", event=[True])])
    with pytest.raises(ValueError, match="overlap"):
        scheme(recovery=[dict(name="event", event=[1], inapplicable=[1])])
    with pytest.raises(ValueError, match="original key"):
        scheme(recovery=[dict(name="event", event=[1], weight_by=["id"])])
    s = scheme()
    target = RecoveryTarget(name="prop", event=[0, 1], weight_by=["zone"])
    data = [dict(id=str(i), y=y, zone=int(i == 2)) for i, y in enumerate([1, 2, 0])]
    m = RecoveryFrame(s, data, target).evaluate(
        [dict(position=0, unit_id="0", predicted=[0.1, 0.9, 0])]
    )["methods"]
    assert m["observed"]["estimate"] == 0.5
    assert m["weighted"]["estimate"] == pytest.approx(1 / 3)
    assert m["predicted"]["estimate"] == pytest.approx(2 / 3)


def test_weighting_columns_must_be_present_on_each_input_record():
    s = scheme(recovery=[dict(name="share", event=[1], weight_by=["zone"])])
    with pytest.raises(ValueError, match="Missing recovery fields"):
        s.prepare([{"id": 0, "y": 1, "zone": "East"}, {"id": 1, "y": 0}])
    with pytest.raises(ValueError, match="grouping field"):
        RecoveryTarget(name="empty", group=" ")
