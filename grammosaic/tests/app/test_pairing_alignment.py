"""Source anchors are not target assignments or an automatic cluster crosswalk."""

from types import SimpleNamespace

from grammosaic.research.pairing_alignment import align_sensitivity
from grammosaic.research.sample_validation_data import LANGUAGE


def scenario(source, pairs, language_target=True, include_language=True):
    columns = {"Y": {"measurement_id": "dplace:outcome", "unit": "original_society_record"}}
    if include_language:
        columns["X"] = {"measurement_id": "catalog:var", "unit": LANGUAGE}
    rows = [
        dict(
            language_id=anchor,
            society_id=society,
            unit_key=society,
            values={"X": "observed", "Y": "present"},
            weight=1,
            object_keys={"X": original, "Y": society},
        )
        for society, anchor, original in pairs
    ]
    return (
        SimpleNamespace(
            match=True,
            matching={"language_source": source},
            columns=columns,
            unit="language_society_pair",
            rows=rows,
        ),
        ("X" if language_target else "Y"),
        None,
    )


def test_use_actual_target_when_the_language_catalog_changes():
    left = scenario("a", [("s", "a:1", "x:1"), ("t", "a:2", "x:2")])
    right = scenario("b", [("s", "b:1", "x:1"), ("t", "b:4", "x:4")])
    before, after, basis, details = align_sensitivity(left, right)
    assert basis["cluster_basis"] == "catalog:var"
    assert before[0] == after[0]
    assert before[1]["assignment_key"] != after[1]["assignment_key"]
    assert details["pairing_anchor_changed"] == ["s", "t"]


def test_many_to_one_is_not_a_relabelling_of_clusters():
    left = scenario("a", [("s", "a:1", "x:1"), ("t", "a:2", "x:1")])
    right = scenario("b", [("s", "b:1", "x:1"), ("t", "b:1", "x:1")])
    before, after, basis, details = align_sensitivity(left, right)
    assert basis["cluster_basis"] is None
    assert details["language_cluster_unresolved"] == ["s", "t"]
    assert all(r["language_id"] is None and r["assignment_key"] == "x:1" for r in before + after)


def test_disjoint_language_sources_not_a_known_reassignment():
    left = scenario("a", [("s", "a:xyz", "x")], False, False)
    right = scenario("b", [("s", "b:xyz", "x")], False, False)
    before, after, basis, details = align_sensitivity(left, right)
    assert basis["assignment_basis"] is None and details["assignment_unresolved"] == ["s"]
    assert before[0]["assignment_key"] is None and after[0]["assignment_key"] is None
