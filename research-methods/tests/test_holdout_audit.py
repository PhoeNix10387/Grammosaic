"""Reconstruct exposure from the actual fold rosters, including selection."""

import json

import numpy as np
import pytest

from research_methods.holdouts import Holdout, audit_holdout, split_records

ROWS = [
    dict(id="a", family=1, area="x", works=["I"]),
    dict(id="b", family=1, area="x", works=["II"]),
    dict(id="c", family=1, area="y", works=["III"]),
    dict(id="d", family=2, area="x", works=["IV"]),
    dict(id="e", family=3, area="y", works='["V", "I"]'),
]


def test_a_peer_in_the_same_joint_cell_supports_interpolation_but_breaks_transfer():
    same = Holdout(name="same cell", within=["family", "area"])
    new = Holdout(name="new family", blocks=["family"])
    actual = dict(unit="id", train=["b"], tuning=[], test=["a"])
    fill = audit_holdout(ROWS, design=same, **actual)
    assert fill["status"] == "consistent"
    assert fill["within"]["supported"] == ["a"]
    transfer = audit_holdout(ROWS, design=new, **actual)
    assert transfer["status"] == "violated"
    assert transfer["violations"] == [dict(stage="train", reason="shared_groups", field="family")]
    assert transfer["train"]["groups"]["family"]["shared"] == [
        dict(value=1, members=["b"], test=["a"])
    ]

    # Both marginal levels were fitted. Only tuning saw the joint cell.
    joint = audit_holdout(ROWS, unit="id", design=same, train=["c", "d"], tuning=["b"], test=["a"])
    assert joint["within"]["unsupported"] == ["a"]
    assert joint["violations"] == [dict(stage="train", reason="no_training_peer")]
    itself = audit_holdout(ROWS, unit="id", design=same, train=["a"], tuning=[], test=["a"])
    assert itself["train"]["shared_units"] == itself["within"]["unsupported"] == ["a"]


def test_tuning_exposure_and_shared_work_are_distinct_from_using_the_same_observation():
    new = Holdout(name="new family", blocks=["family"], purge_links=["works"])
    actual = dict(unit="id", train=["d"], test=["a"], tuning=["e", "b"])
    report = audit_holdout(ROWS, design=new, **actual)
    assert report["train"]["links"]["works"]["shared"] == []
    assert report["tuning"]["shared_units"] == []
    assert report["tuning"]["links"]["works"]["shared"] == [
        dict(value="I", members=["e"], test=["a"])
    ]
    assert report["violations"] == [
        dict(stage="tuning", reason="shared_groups", field="family"),
        dict(stage="tuning", reason="shared_links", field="works"),
    ]
    plain = Holdout(name="distinct observations")
    profile = audit_holdout(ROWS, design=plain, audit=["family"], audit_links=["works"], **actual)
    assert profile["status"] == "consistent"
    assert profile["tuning"] == report["tuning"]
    reused = audit_holdout(ROWS, unit="id", design=plain, train=["d"], test=["a"], tuning=["a"])
    assert reused["violations"] == [dict(stage="tuning", reason="shared_units")]


def test_actual_members_decide_support_even_if_planned_ids_and_input_order_differ():
    design = Holdout(name="new area", blocks=["area"])
    rows = [dict(row, y=i) for i, row in enumerate(ROWS)]
    splits = split_records(rows, unit="id", target="y", design=design)
    fold = next(p for p in splits.partitions if p.label == "x")
    plan = dict(
        planned_train=[splits.unit_keys[i] for i in fold.train],
        planned_test=[splits.unit_keys[i] for i in fold.test],
    )
    changed = audit_holdout(
        ROWS[::-1], unit="id", design=design, train=["c"], tuning=["e"], test=["a"], **plan
    )
    assert changed["status"] == "consistent"
    assert changed["differences"] == {
        "train": dict(added=[], omitted=["e"]),
        "test": dict(added=[], omitted=["b", "d"]),
    }
    same_size = audit_holdout(
        ROWS, unit="id", design=design, train=["c", "b"], tuning=[], test=["a"], **plan
    )
    assert same_size["status"] == "violated"
    assert same_size["differences"]["train"] == dict(added=["b"], omitted=["e"])


@pytest.mark.parametrize(
    "changes",
    [
        dict(train=None),
        dict(test=None),
        dict(tuning=None),
        dict(train=[]),
        dict(test=[]),
        dict(train=["outside"]),
        dict(tuning=["outside"]),
        dict(test=["outside"]),
    ],
)
def test_missing_evidence_is_not_an_empty_intersection(changes):
    actual = dict(train=["b"], test=["a"], tuning=[]) | changes
    result = audit_holdout(ROWS, unit="id", design=Holdout(name="distinct"), **actual)
    assert result["status"] == "unresolved" and result["unresolved"]
    assert result["tuning"]["members"] == actual["tuning"]


def test_partial_link_lists_preserve_positive_evidence_and_uncertainty():
    records = [dict(ROWS[0], works=[None, "I"]), dict(ROWS[1], works=[]), *ROWS[2:]]
    scope = Holdout(name="works", purge_links=["works"])
    unknown = audit_holdout(records, unit="id", design=scope, train=["b"], test=["a"], tuning=[])
    assert unknown["status"] == "unresolved"
    assert unknown["train"]["links"]["works"] == dict(
        unknown_test=["a"], unknown_members=["b"], shared=[]
    )
    known = audit_holdout(records, unit="id", design=scope, train=["e"], test=["a"])
    assert known["status"] == "violated"
    assert known["train"]["links"]["works"]["shared"][0]["value"] == "I"
    assert dict(stage="tuning", reason="missing_roster") in known["unresolved"]
    assert dict(stage="train", reason="unknown_links", field="works") in known["unresolved"]


def test_unresolved_groups_never_supply_peers_or_establish_transfer():
    records = [dict(ROWS[0], family=None), dict(ROWS[1], family="  ")]
    actual = dict(unit="id", train=["b"], test=["a"], tuning=[])
    for design in (Holdout(name="fill", within=["family"]), Holdout(name="new", blocks=["family"])):
        report = audit_holdout(records, design=design, **actual)
        assert report["status"] == "unresolved"
        assert report["train"]["groups"]["family"]["shared"] == []


def test_types_and_namespaces_survive_json_and_invalid_ids_are_rejected():
    records = [
        dict(id=np.int32(1), a=[True], b=[np.int64(9)]),
        dict(id=True, a=[1, 9], b=[True]),
    ]
    design = Holdout(name="independent fields", purge_links=["a", "b"])
    actual = dict(unit="id", design=design, test=[np.bool_(True)], tuning=[])
    report = audit_holdout(records, train=[1], **actual)
    assert report["status"] == "consistent"
    assert json.loads(json.dumps(report))["test"][0] is True
    for train in ([1, np.int32(1)], "a", [np.nan]):
        with pytest.raises(ValueError):
            audit_holdout(records, train=train, **actual)
    with pytest.raises(ValueError, match="one row"):
        audit_holdout(records + records, train=[1], **actual)
