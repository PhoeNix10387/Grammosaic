"""Independent native reads preserve original support and frozen links."""

from research_methods.alignment import language_identity_edges

from grammosaic.data.exploration.reader import read_observations
from tests.fixtures.data.exploration import exploration as exploration


def test_raw_population_never_describes_or_matches(exploration, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Raw source reads must not compute a joint sample")

    monkeypatch.setattr("grammosaic.data.exploration.reader.describe", forbidden)
    monkeypatch.setattr(exploration[0].connections, "decisions", forbidden)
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
    assert len(ambiguous["left_object_keys"]) == 2
    assert ambiguous["right_object_keys"] == []
    assert by_code["lang0002"]["identity_state"] == "matched"
    assert by_code["lang0003"]["identity_state"] == "unmatched"
    assert by_code[None]["identity_state"] == "missing_glottocode"
    assert set(ambiguous["left_object_keys"]) == {
        row["object_key"] for row in rows if row["glottocode"] == "lang0001"
    }


def test_decisions_and_original_endpoints_are_independent_of_projection(exploration, monkeypatch):
    from research_data.linking import language_society

    def forbidden(*args):
        raise AssertionError("Reading the selected pairs must not repeat the lottery.")

    monkeypatch.setattr(language_society, "_select", forbidden)
    connections = exploration[0].connections
    saved = connections.matching("grambank", "sample")
    brief = connections.matching("grambank", "sample", include_candidates=False)
    assert saved["matches"] == brief["matches"] and not brief["candidates"]
    assert {r["society_object_id"] for r in saved["matches"]} == {
        o["object_id"] for o in saved["societies"]
    }
    unmatched = {o["object_id"] for o in saved["unmatched_languages"]}
    linked = {m["language_object_id"] for m in saved["matches"] if m["state"] == "matched"}
    assert linked and unmatched and not linked & unmatched
    assert linked | unmatched == {r["object_id"] for r in saved["languages"]}
    assert {m["state"] for m in saved["matches"]} == {"coordinate_unresolved", "matched"}
    assert {m["selected_candidate_id"] for m in saved["matches"] if m["state"] == "matched"} == {
        r["candidate_id"] for r in saved["candidates"] if r["selected"]
    }
    # Ownership of location stays on the original endpoint.
    native = connections.objects(source="dplace", collection_ids=["sample"])
    assert {r["object_id"]: r["geography"] for r in saved["societies"]} == {
        r["object_id"]: r["geography"] for r in native
    }
    saved["matches"].clear()
    assert brief["matches"] == connections.decisions("grambank", "sample")["matches"]
