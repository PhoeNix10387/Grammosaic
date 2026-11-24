"""Adopted geography and genealogy availability keeps strict original fact checks."""

import pytest

from grammosaic.data.samples.adopted_context import adopted_coordinates


@pytest.mark.parametrize(
    "latitude,longitude,state,reference,expected",
    [
        (0, 0, "valid", "tree", (0, 0)),
        (-90, 180, "valid", "tree", (-90, 180)),
        (True, 0, "valid", "tree", None),
        (0, False, "valid", "tree", None),
        (float("nan"), 0, "valid", "tree", None),
        (0, float("inf"), "valid", "tree", None),
        (91, 0, "valid", "tree", None),
        (0, -181, "valid", "tree", None),
        (0, 0, "missing", "tree", None),
        (0, 0, "valid", None, None),
    ],
)
def test_required_original_context(latitude, longitude, state, reference, expected):
    language = {"phylogeny": {"reference_id": reference}}
    society = {"analysis_point": {"state": state, "latitude": latitude, "longitude": longitude}}
    assert adopted_coordinates(language, society) == expected


def test_malformed_context_is_not_silently_unavailable():
    with pytest.raises(KeyError):
        adopted_coordinates({}, {})
