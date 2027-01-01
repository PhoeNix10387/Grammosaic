import json

import pytest

from research_methods.contributions import allocate_contributions
from research_methods.feature_support import feature_partitions
from research_methods.robustness import group_contrasts
from research_methods.sensitivity import estimate_contrast


def rule(name):
    def reason(row):
        if name not in row:
            return "absent"
        if row[name] is None:
            return "undetermined"
        if row[name] == "":
            return "blank"
        if row[name] == "NA":
            return "inapplicable"
        return None

    return reason


def test_all_reasons_are_retained_in_original_coordinates():
    rows = [
        {},
        dict(x=0, y=False, z=1),
        dict(x=1, z="NA"),
        dict(x=None, y=""),
        dict(x=0, y=True, z=0),
    ]
    features = {k: rule(k) for k in "xyz"}
    result = feature_partitions(rows, features=features, positions=[3, 4, 2, 1])
    assert result == dict(
        selected_rows=[1, 2, 3, 4],
        common=[1, 4],
        features={
            "x": dict(eligible=[1, 2, 4], outside_common=[2]),
            "y": dict(eligible=[1, 4], outside_common=[]),
            "z": dict(eligible=[1, 4], outside_common=[]),
        },
        exclusions=[
            dict(row=2, reasons=dict(y="absent", z="inapplicable")),
            dict(row=3, reasons=dict(x="undetermined", y="blank", z="absent")),
        ],
    )
    assert result == feature_partitions(
        rows, features=dict(reversed(features.items())), positions=range(1, 5)
    )
    assert result == json.loads(json.dumps(result))


def test_eligibility_does_not_imply_support_or_reallocate_paired_rows():
    rows = [
        dict(unit_key=("a", "1"), group="ref", value=0, y=1),
        dict(unit_key=("b", "2"), group="cmp", value=0, y=1),
        dict(unit_key=("a", "3"), group="ref", value=1, y=None),
        dict(unit_key=("a", "4"), group="ref", value=0, y=None),
    ]
    for row in rows:
        row.update(language=row["unit_key"][0], region="one")
    allocation = allocate_contributions(rows, unit="language", positions=[1, 2, 3])
    part = feature_partitions(allocation, features={"x": rule("value"), "y": rule("y")})
    assert part["common"] == [1]
    options = dict(statistic="proportion", category=1, contrast=("ref", "cmp"))
    own = estimate_contrast(
        allocation, positions=part["features"]["x"]["eligible"], observation="language", **options
    )
    assert own["estimate"] == -0.5
    assert own["groups"][0]["observed_event_count"] == 1
    assert own["groups"][0]["observed_units"] == 2
    assert own["groups"][0]["weight_denominator"] == 1
    for positions in (part["common"], part["features"]["x"]["outside_common"]):
        result = group_contrasts(allocation, positions=positions, strata=["region"], **options)
        assert result["estimate"] is None
        assert result["groups"][0]["exclusion_reason"] == "missing_contrast_side"
    with pytest.raises(ValueError):
        feature_partitions(allocation, features={"x": rule("value")}, positions=[0])


def test_empty_common_and_empty_as_valid_code():
    part = feature_partitions(
        [{"x": ""}], features={"x": lambda row: None if row["x"] == "" else "other", "y": rule("y")}
    )
    assert part["common"] == []
    assert part["features"]["x"]["outside_common"] == [0]
    assert part["features"]["y"]["eligible"] == []


@pytest.mark.parametrize("reason", [0, False, "", "  ", ["reason"]])
def test_ambiguous_exclusion(reason):
    with pytest.raises(ValueError, match="row 0"):
        feature_partitions([{}], features={"x": lambda row: reason})


@pytest.mark.parametrize("features", [{}, {"x": None}, {" ": rule("x")}])
def test_invalid_rules(features):
    with pytest.raises(ValueError):
        feature_partitions([], features=features)
