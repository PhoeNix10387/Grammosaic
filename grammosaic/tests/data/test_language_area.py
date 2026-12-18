"""The selected subset cannot influence a geography computed on the whole source."""

from tests.fixtures.data.code_foundation import make_sources


def test_fixed_assignment_is_independent_of_requested_subset(tmp_path):
    foundation, _ = make_sources(tmp_path)
    objects = foundation.connections.objects
    population = list(objects(source="grambank"))
    assert len(population) >= 2
    original = population[-1]
    key = original["object_id"]
    geography = dict(original["geography"])
    (repeated,) = objects([key])
    assert repeated["geography"] == geography
    repeated["geography"]["area"] = "substitution"
    assert list(objects([key]))[0]["geography"] == geography
