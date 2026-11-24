"""Independent source reads and fixed identity composition use synthetic data only."""

from types import SimpleNamespace as NS

import pytest

from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.samples.domain import (
    audit_join,
    fixed_matching_links,
    language_identity_edges,
    matching_edges,
    read_fixed_matching,
    read_object_attributes,
)
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.data.preparation import sources as sources


def test_raw_population_never_describes_or_matches(exploration, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Raw source reads must not compute a joint sample")

    monkeypatch.setattr("grammosaic.data.exploration.reader.describe", forbidden)
    monkeypatch.setattr(exploration[0], "matching_profile", forbidden)
    population = read_observations(
        *exploration,
        {
            "variables": ["grambank:Y1", "dplace:X1"],
            "offset": 100,
            "limit": 1,
        },
    )
    assert len(population.observations) == 9
    assert not hasattr(population, "descriptive")
    assert any(o.unit_observation_count == 2 for o in population.observations)
    assert any(o.status == "no_observation" for o in population.observations)


def test_matching_preserves_unmatched_and_every_language():
    population = NS(
        id="p",
        languages=[NS(object_key="l1"), NS(object_key="l2")],
        societies=[NS(object_key="s1"), NS(object_key="s2")],
    )
    matching = NS(
        population_id="p",
        societies=[
            NS(society_object_key="s1", language_object_key="l1"),
            NS(society_object_key="s2", language_object_key=None),
        ],
    )
    assets = NS(matching_profile=lambda source, collection: (population, matching))
    assert read_fixed_matching(assets, "grambank", "collection") == (population, matching)
    assert fixed_matching_links(population, matching) == {"l1": ["s1"], "l2": []}
    matching.societies.pop()
    with pytest.raises(ValueError, match="omits"):
        fixed_matching_links(population, matching)


def test_matching_edges_project_frozen_decisions_and_unassigned_endpoints(exploration, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Projecting an installed profile must not rerun matching")

    monkeypatch.setattr("tests.fixtures.data.legacy_matching.match_languages", forbidden)
    population, matching = read_fixed_matching(exploration[0], "grambank", "sample")
    edges = matching_edges(population, matching)
    assert all(
        (edge["population_id"], edge["matching_id"], edge["society_collection_id"])
        == (population.id, matching.id, "sample")
        for edge in edges
    )
    assert {
        (edge["language_object_key"], edge["society_object_key"])
        for edge in edges
        if edge["selected"]
    } == {
        (assignment.language_object_key, assignment.society_object_key)
        for assignment in matching.societies
        if assignment.language_object_key is not None
    }
    assert any(
        edge["decision_state"] == "unknown"
        and edge["eligible"] is True
        and edge["reason"] == "coordinate_unresolved"
        for edge in edges
    )
    assert any(
        edge["row_kind"] == "unmatched_society" and edge["language_object_key"] is None
        for edge in edges
    )
    assert any(
        edge["row_kind"] == "unmatched_language" and edge["society_object_key"] is None
        for edge in edges
    )
    assert len([edge for edge in edges if edge["row_kind"] == "candidate"]) == sum(
        len(assignment.candidates) for assignment in matching.societies
    )


def test_language_identity_edges_keep_ambiguous_and_unmatched_originals(exploration):
    population = read_observations(*exploration, {"variables": ["grambank:Y1", "wals:Y3"]})
    rows = [row.model_dump(mode="json") for row in population.observations]
    edges = language_identity_edges(
        (row for row in rows if row["source"] == "grambank"),
        (row for row in rows if row["source"] == "wals"),
    )
    by_code = {edge["glottocode"]: edge for edge in edges}
    ambiguous = by_code["lang0001"]
    assert ambiguous["identity_state"] == "ambiguous"
    assert len(ambiguous["grambank_object_keys"]) == 2
    assert ambiguous["wals_object_keys"] == []
    assert by_code["lang0002"]["identity_state"] == "matched"
    assert by_code["lang0003"]["identity_state"] == "unmatched"
    assert by_code[None]["identity_state"] == "missing_glottocode"
    assert set(ambiguous["grambank_object_keys"]) == {
        row["object_key"] for row in rows if row["glottocode"] == "lang0001"
    }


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


def test_attributes_keep_original_and_adopted_evidence():
    row = {
        "object_key": "l1",
        "native_point": {"latitude": None},
        "analysis_point": {"latitude": 12, "method": "parent"},
        "phylogeny": {"reference_id": "edge:donor"},
        "classification": {"state": "unknown"},
        "area": {"state": "unknown"},
    }
    catalog = NS(select=lambda keys: {k: row for k in keys})
    assert read_object_attributes(catalog, ["l1"])["l1"] == row
    with pytest.raises(ValueError, match="Existing"):
        read_object_attributes(None, ["l1"])


def test_attributes_reject_unbound_installation(exploration):
    assets, _ = exploration
    catalog = NS(header={"sources": {"absent_source": {}}}, select=lambda keys: {})
    with pytest.raises(ValueError, match="source identities differ"):
        read_object_attributes(catalog, [], read_assets=assets)
