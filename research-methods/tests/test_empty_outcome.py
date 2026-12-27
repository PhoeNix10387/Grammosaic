"""A declared zero marker belongs to an outcome domain, never to a unit key."""

import pytest

from research_methods.robustness import group_contrasts
from research_methods.sensitivity import compare_sensitivity


def records():
    return [
        dict(unit_key=str(i), group=group, block="one", value=code, weight=1)
        for i, (group, code) in enumerate([("A", ""), ("B", "Y"), ("A", None)])
    ]


@pytest.mark.parametrize("event, difference", [("", -1), ("Y", 1)])
def test_declared_empty_category_preserves_counts_and_direction(event, difference):
    rows = records()
    options = dict(statistic="proportion", category=event, empty_string_is_category=True)
    result = compare_sensitivity(
        rows, {"changed": [dict(rows[0], value="Y"), *rows[1:]]}, target_key="mark", **options
    )
    [counts] = result["baseline"]["groups"]
    assert result["estimand"]["category"] == event
    assert counts["observed_event_count"] == 1
    assert counts["observed_units"] == 2
    assert counts["estimate"] == 0.5
    assert result["alternatives"]["changed"]["support"]["value_changed"] == ["0"]
    stratified = group_contrasts(rows, strata=["block"], contrast=("A", "B"), **options)
    assert stratified["rows"] == [0, 1]
    assert stratified["estimate"] == difference


def test_empty_outcome_requires_a_declaration_and_keeps_identities_strict():
    rows = records()
    options = dict(target_key="mark", statistic="proportion", category="Y")
    with pytest.raises(ValueError):
        compare_sensitivity(rows, {}, **options)
    with pytest.raises(ValueError):
        compare_sensitivity(rows[1:], {}, **dict(options, category=""))
    with pytest.raises(ValueError):
        group_contrasts(
            rows, strata=["block"], contrast=("A", "B"), statistic="proportion", category="Y"
        )
    for field in ("unit_key", "group", "language_id", "assignment_key", "value"):
        row = dict(rows[0], **{field: " " if field == "value" else ""})
        with pytest.raises(ValueError):
            compare_sensitivity([row], {}, **options, empty_string_is_category=True)
    with pytest.raises(ValueError):
        compare_sensitivity(rows, {}, **options, empty_string_is_category="false")
