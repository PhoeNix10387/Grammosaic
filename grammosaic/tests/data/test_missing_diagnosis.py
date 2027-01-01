"""Compare saved candidate membership on one explicit population."""

from types import SimpleNamespace

import pytest

from grammosaic.data.exploration.missing_diagnosis import (
    diagnose_missing_pattern,
    pattern_comparison,
)
from grammosaic.data.exploration.reader import explore_data
from grammosaic.data.exploration.types import DescriptiveSampleSite
from grammosaic.data.sources.foundation import FoundationData
from grammosaic.errors import InvalidInputError
from grammosaic.research.objects import MissingScope


def site(language, society, reasons, *, objects=None):
    return DescriptiveSampleSite(
        language_key=language,
        society_key=society,
        reasons=reasons,
        object_keys=objects or [key for key in (language, society) if key],
        common_usable=not reasons,
        complete_societies=None,
        name=society or language,
        weight=None,
        longitude=None,
        latitude=None,
    )


def observation(column, key, *, status="usable", family=None, area=None, detail=None):
    unit, source = (
        ("original_language_record", "wals")
        if column == "language"
        else ("original_society_record", "dplace")
    )
    return SimpleNamespace(
        column_id=column,
        object_key=key,
        unit=unit,
        source=source,
        source_version="v1",
        family_root=family,
        family_name="Family" if family else None,
        society_area=area,
        status=status,
        transform_reason=detail,
        outside_measurement_scope=False,
        selection_eligible=True,
        observation_id=None if status == "no_observation" else key,
        ordinal=None,
    )


def test_outside_displayed_reference_keeps_members_without_treating_them_as_losses_in_it():
    pattern = {"language": "unknown"}
    sites = [site("L1", None, {}), site("L2", None, pattern)]
    data = SimpleNamespace(
        descriptive=SimpleNamespace(
            sample_sites=sites, sample_column_ids=["language"], candidate_unit="original_language",
            basis="language_equal",
        ),
        observations=[
            observation("language", "L1", area="North"),
            observation("language", "L2", status="unknown", area="South"),
        ],
        total=2, offset=0, has_more=False,
    )
    scope = MissingScope(base="column", column_id="language")
    selected, base, comparison = pattern_comparison(data, scope, [sites[1]])
    assert comparison["selected_in_group"] == 1 and comparison["selected_in_base"] == 0
    diagnosis = diagnose_missing_pattern(data, pattern, sites=selected, displayed_base=base)
    assert diagnosis["site_indices"] == [1]
    areas = {r["key"]: r for r in diagnosis["distributions"] if r["dimension"] == "area"}
    assert areas["South"]["selected_not_included"] == 1
    assert areas["South"]["displayed_comparison"] == {
        "denominator": 0, "joint_in_base": 0, "selected_in_base": 0,
    }
    assert areas["North"]["displayed_comparison"] == {
        "denominator": 1, "joint_in_base": 1, "selected_in_base": 0,
    }


def test_exact_sites_and_eligible_endpoint_counts():
    pattern = {"society": "transform_undefined"}
    sites = [
        site("L1", "S1", {}),
        site("L1", "S2", pattern),
        site("L2", "S3", pattern),
        site(None, "S4", {"__link__": "unlinked", "language": "no_observation"}),
        site("L3", None, {"__link__": "fixed_society_outside_scope", "society": "no_observation"}),
        site("L4", "S5", {"society": "not_applicable"}),
    ]
    observations = [
        observation("language", "L1", family="family"),
        observation("language", "L2", family="family"),
        observation("language", "L3", family="family"),
        observation("language", "L4"),
        observation("society", "S1", area="Europe"),
        observation("society", "S2", status="transform_undefined", detail="missing inputs"),
        observation("society", "S3", status="transform_undefined", detail="undefined domain"),
        observation("society", "S4"),
        observation("society", "S5", status="not_applicable"),
    ]
    exploration = SimpleNamespace(
        descriptive=SimpleNamespace(
            sample_sites=sites,
            sample_column_ids=["language", "society"],
            candidate_unit="fixed_link_or_unlinked_original",
            basis="language_equal_paired",
        ),
        observations=observations,
        total=len(observations),
        offset=0,
        has_more=False,
    )
    diagnosis = diagnose_missing_pattern(exploration, pattern, sites=[sites[1]])
    assert diagnosis["counts"]["candidate"] == dict(
        candidates=6,
        eligible=4,
        included=1,
        not_included=3,
        outside_eligible_base=2,
        mixed=0,
        selected=1,
        selected_eligible=1,
        selected_not_included=1,
    )
    assert diagnosis["counts"]["language"] == dict(
        candidates=4,
        eligible=2,
        included=1,
        not_included=1,
        outside_eligible_base=2,
        mixed=1,
        selected=1,
        selected_eligible=1,
        selected_not_included=0,
    )
    assert diagnosis["counts"]["society"]["not_included"] == 3
    groups = {(r["dimension"], r["unit"], r["key"]): r for r in diagnosis["distributions"]}
    assert groups["family", "language", "family"]["selected"] == 1
    assert groups["family", "language", None]["outside_eligible_base"] == 1
    assert groups["area", "society", None]["not_included"] == 3
    assert groups["source", "society", "dplace"]["source_version"] == "v1"
    assert [r["detail"] for r in diagnosis["causes"]] == ["missing inputs"]
    assert diagnosis["cause_overlap"] == [dict(distinct_causes=1, column_causes=1, candidates=1)]
    with pytest.raises(InvalidInputError, match="exact missing pattern"):
        diagnose_missing_pattern(exploration, pattern, sites=[sites[0]])


def test_real_paired_distribution(public_data_root):
    root = public_data_root
    if not (root / "associations/language-society/prepared/data.sqlite").exists():
        pytest.skip("saved foundation assets unavailable")
    exploration = explore_data(
        FoundationData(root),
        None,
        {
            "variables": ["wals:81A", "dplace:EA066"],
            "society_collection_id": "dplace-dataset-ea",
        },
        full_population=True,
    )
    summary = exploration.descriptive
    pattern = max(summary.missing_patterns, key=lambda item: item.units)
    result = diagnose_missing_pattern(exploration, pattern.reasons)
    counts = result["counts"]
    assert counts["candidate"]["selected"] == pattern.units > 0
    assert counts["candidate"]["candidates"] == summary.candidate_units
    assert counts["candidate"]["included"] == summary.common_units > 0
    assert counts["language"]["included"] == summary.language_count
    assert counts["society"]["included"] == summary.society_count
    assert counts["language"]["mixed"] > 0
    assert all(
        row["eligible"] == row["included"] + row["not_included"] for row in result["distributions"]
    )
    assert any(row["dimension"] == "area" and row["key"] for row in result["distributions"])
    assert {row["key"] for row in result["distributions"] if row["dimension"] == "source"} == {
        "wals",
        "dplace",
    }
    assert "AUTOTYP" in result["distribution_origins"]["area"]
    assert "Glottolog" in result["distribution_origins"]["family"]


def test_category_exclusion_and_same_reason_in_two_columns():
    missing = {"language": "no_observation", "variant": "no_observation"}
    selection = {"variant": "outside_category_selection"}
    first = observation("language", "L1", status="no_observation")
    second = observation("language", "L1", status="no_observation")
    second.column_id = "variant"
    second.selection_eligible = False
    third = observation("language", "L2")
    fourth = observation("language", "L2")
    fourth.column_id = "variant"
    fourth.selection_eligible = False
    exploration = SimpleNamespace(
        descriptive=SimpleNamespace(
            sample_sites=[site("L1", None, missing), site("L2", None, selection)],
            sample_column_ids=["language", "variant"],
            candidate_unit="original_language",
            basis="language_equal",
        ),
        observations=[first, second, third, fourth],
        total=4,
        offset=0,
        has_more=False,
    )
    result = diagnose_missing_pattern(exploration, missing)
    assert result["cause_overlap"] == [dict(distinct_causes=1, column_causes=2, candidates=1)]
    counts = diagnose_missing_pattern(exploration, selection)["counts"]["language"]
    assert counts["eligible"] == counts["not_included"] == counts["selected"] == 1
    assert counts["selected_eligible"] == counts["selected_not_included"] == 0


def test_one_display_status_can_hide_distinct_transform_failures():
    pattern = {"first": "transform_undefined", "second": "transform_undefined"}
    rows = [
        observation("language", "L1", status="transform_undefined", detail=reason)
        for reason in ("nonpositive_log_input", "missing_input")
    ]
    for col, row in zip(pattern, rows, strict=True):
        row.column_id = col
    data = SimpleNamespace(
        descriptive=SimpleNamespace(
            sample_sites=[site("L1", None, pattern)],
            sample_column_ids=list(pattern),
            candidate_unit="original_language",
            basis="language_equal",
        ),
        observations=rows,
        total=2,
        offset=0,
        has_more=False,
    )
    assert diagnose_missing_pattern(data, pattern)["cause_overlap"] == [
        dict(distinct_causes=2, column_causes=2, candidates=1)
    ]


def test_recorded_category_exclusion_remains_outside_eligible_base_with_another_cause():
    sites = [
        site("L1", None, {"language": "source_missing"}),
        site("L2", None, {"language": "no_observation"}),
        site("L3", None, {"language": "multiple_observations"}),
    ]
    rows = [
        observation("language", "L1", status="source_missing"),
        observation("language", "L2", status="no_observation"),
        observation("language", "L3", status="source_missing"),
        observation("language", "L3"),
    ]
    for row in rows[:3]:
        row.selection_eligible = False
    data = SimpleNamespace(
        descriptive=SimpleNamespace(
            sample_sites=sites,
            sample_column_ids=["language"],
            candidate_unit="original_language",
            basis="language_equal",
        ),
        observations=rows,
        total=4,
        offset=0,
        has_more=False,
    )
    result = diagnose_missing_pattern(data, sites[0].reasons)
    counts = result["counts"]["language"]
    # One original is outside the adopted categories. The second has no source
    # record, and the third has another original still within the adopted scope.
    assert (counts["eligible"], counts["outside_eligible_base"], counts["selected_eligible"]) == (
        2,
        1,
        0,
    )
    assert {item["reason"] for item in result["causes"]} == {
        "source_missing",
        "outside_category_selection",
    }
