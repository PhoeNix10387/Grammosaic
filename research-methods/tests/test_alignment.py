"""User-selected candidate sets retain their original measurement-independent support."""

import pytest

from research_methods.alignment import audit_join, language_identity_edges


def test_audit_join_reports_user_rows_without_collapsing_duplicates_or_filling_weights():
    rows = [
        {"l": "l1", "s": "s1", "usable": True, "w": 0.25},
        {"l": "l1", "s": "s1", "usable": True, "w": 0.25},
        {"l": "l1", "s": "s2", "usable": False, "w": 0.5},
        {"l": "l2", "s": None, "usable": None, "w": None},
        {"l": None, "s": "s3", "usable": None, "w": None},
    ]
    audit = audit_join(
        iter(rows),
        language_key="l",
        society_key="s",
        support_key="usable",
        weight_key="w",
        language_population=["l1", "l2", "l3"],
        society_population=["s1", "s2", "s4"],
    )
    assert audit["row_count"] == 5
    assert audit["language_count"] == 2 and audit["society_count"] == 3
    assert audit["common_rows"] == 3 and audit["distinct_pair_count"] == 2
    assert audit["common_language_count"] == 1 and audit["common_society_count"] == 2
    assert audit["duplicate_pairs"] == [
        {"language_object_key": "l1", "society_object_key": "s1", "row_count": 2}
    ]
    assert audit["multiple_society_languages"] == [
        {"language_object_key": "l1", "society_object_keys": ["s1", "s2"]}
    ]
    assert audit["language_population"]["unmatched_object_keys"] == ["l2", "l3"]
    assert audit["society_population"]["unmatched_object_keys"] == ["s4"]
    assert audit["society_population"]["outside_population_object_keys"] == ["s3"]
    assert audit["support"] == {
        "supported": {"row_count": 2, "common_rows": 2},
        "unsupported": {"row_count": 1, "common_rows": 1},
        "unknown": {"row_count": 2, "common_rows": 0},
    }
    assert audit["weights"] == {
        "provided_count": 3,
        "missing_count": 2,
        "sum": 1.0,
        "minimum": 0.25,
        "maximum": 0.5,
    }
    assert "weights" not in audit_join(rows, language_key="l", society_key="s")


def test_equal_names_and_duplicate_observations_never_resolve_identity():
    left = dict(object_key="source:1", glottocode="a")
    right = dict(object_key="source:2", glottocode="a")
    assert language_identity_edges([left, left], [right])[0]["identity_state"] == "matched"
    assert language_identity_edges([left, right], [])[0]["identity_state"] == "ambiguous"
    assert (
        len(language_identity_edges([dict(left, glottocode=None)], [dict(right, glottocode=None)]))
        == 2
    )
    with pytest.raises(ValueError, match="both"):
        language_identity_edges([left], [left])
    with pytest.raises(ValueError, match="conflicting"):
        language_identity_edges([left, dict(left, glottocode="b")], [])


@pytest.mark.parametrize("bad", [False, float("nan"), float("inf"), "1"])
def test_weight_is_an_actual_number_or_unavailable(bad):
    with pytest.raises(ValueError, match="finite"):
        audit_join(
            [{"language_object_key": "l", "society_object_key": "s", "w": bad}], weight_key="w"
        )


def test_blank_codes_cannot_link_and_blank_keys_cannot_identify():
    left = dict(object_key="a", glottocode=" \t")
    right = dict(object_key="b", glottocode=" \t")
    edges = language_identity_edges([left], [right])
    assert len(edges) == 2
    assert all(e["identity_state"] == "missing_glottocode" for e in edges)
    with pytest.raises(ValueError, match="nonempty"):
        language_identity_edges([dict(object_key="  ", glottocode=None)], [])
