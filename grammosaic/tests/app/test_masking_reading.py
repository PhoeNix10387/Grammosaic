"""Only the held-out records in a frozen split can identify its training complement."""

import pytest
from pydantic import ValidationError

from grammosaic.errors import NotFoundError
from grammosaic.research.masking_reading import (
    ValidationRead,
    validation_page,
    validation_value,
)


def fold(group, part, n, ids):
    return {
        "group": group,
        "partition": part,
        "train_unit_count": n,
        "test_unit_ids": list(ids),
        "predictions": [
            {
                "unit_id": key,
                "observed": 0,
                "baseline": {"value": 0},
                "informative": None if key == "b" else {"value": 1},
                "unsupported_reason": "no_comparable_predictors" if key == "b" else None,
            }
            for key in ids
        ],
        "test_units_sharing_training_endpoint": {"society": ["a"]},
    }


def example():
    return {
        "protocols": {
            "within_group": {"training_membership": "other_partition_same_group"},
            "held_out_area": {"training_membership": "other_groups"},
        },
        "details": {
            "target_observations": {k: {"label": "unit " + k} for k in "abcde"},
            "missing_target_unit_ids": ["e"],
            "within_group": {
                "folds": [fold("F", 1, 1, "a"), fold("F", 2, 1, "b"), fold("G", 1, 0, "c")],
                "excluded_unknown_group_unit_ids": ["d"],
            },
            "held_out_area": {
                "folds": [fold("X", 1, 1, "ab"), fold("Y", 1, 2, "c")],
                "excluded_unknown_group_unit_ids": ["d"],
            },
        },
    }


def query(scope, protocol="within_group", **kwargs):
    return ValidationRead(result_ref="result:r", protocol=protocol, scope=scope, **kwargs)


def test_training_is_not_a_second_evaluation_and_keeps_zeros():
    value = example()
    training = validation_page(value, query("training", fold=0))
    assert training.total == training.training_count == 1
    assert training.members[0].original["label"] == "unit b"
    assert training.members[0].observed == 0
    assert training.members[0].baseline is None
    assert training.members[0].fold is None
    assert training.members[0].unsupported_reason is None
    held_out = validation_page(value, query("training", "held_out_area", fold=0))
    assert [case.unit_id for case in held_out.members] == ["c"]
    test = validation_page(value, query("test", "held_out_area", fold=0))
    assert [x.unit_id for x in test.members] == ["a", "b"]
    assert test.members[0].shared_endpoints == ["society"]
    assert test.members[0].baseline == {"value": 0}
    assert test.members[1].informative is None
    assert not validation_page(value, query("training", fold=2)).members


def test_counts_filter_only_the_requested_members():
    value = example()
    assert validation_page(value, query("paired", limit=1)).total == 2
    assert validation_page(value, query("paired", offset=1)).members[0].unit_id == "c"
    assert validation_page(value, query("paired", search="Unit C")).total == 1
    assert validation_page(value, query("unsupported")).members[0].unit_id == "b"
    assert validation_page(value, query("no_comparable_predictors")).total == 1
    assert validation_page(value, query("no_training_targets")).total == 0
    assert validation_page(value, query("excluded")).members[0].unit_id == "d"
    assert validation_page(value, query("missing")).members[0].unit_id == "e"
    with pytest.raises(ValidationError):
        query("training")
    with pytest.raises(NotFoundError):
        validation_page(value, query("test", fold=3))
    with pytest.raises(NotFoundError):
        validation_page(value, query("paired", "held_out_family"))


def test_only_original_validation_receipt_matches():
    saved = {
        "research_id": "r",
        "result_ref": "result:r",
        "tool": "exploration.masked_prediction",
        "status": "ok",
        "data": {"value": example()},
    }
    assert validation_value(saved, "r", "result:r") == example()
    for k in ("research_id", "result_ref", "tool", "status"):
        with pytest.raises(NotFoundError):
            validation_value({**saved, k: "other"}, "r", "result:r")
