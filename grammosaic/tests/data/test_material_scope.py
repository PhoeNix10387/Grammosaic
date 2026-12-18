"""Material scopes apply locally before fixed cross-side correspondence."""

import pytest

from grammosaic.data.exploration.reader import read_observations
from tests.fixtures.data.exploration import exploration as exploration


@pytest.mark.parametrize(
    ("filters", "expected_languages", "expected_societies"),
    [
        ({"family_roots": ["__unknown__"], "society_areas": ["__unknown__"]}, {"unknown"}, {"s2"}),
        (
            {"excluded_family_roots": ["__unknown__"], "excluded_society_areas": ["__unknown__"]},
            {"l1", "l2"},
            {"s1"},
        ),
        ({"society_areas": ["A"]}, {"l1", "l2", "unknown"}, {"s1"}),
        ({"society_areas": []}, {"l1", "l2", "unknown"}, set()),
        ({"excluded_society_areas": ["A"]}, {"l1", "l2", "unknown"}, {"s2"}),
        ({"family_roots": ["bran0001"]}, {"l2"}, {"s1", "s2"}),
        (
            {"family_roots": ["fami0001"], "excluded_family_roots": ["bran0001"]},
            {"l1"},
            {"s1", "s2"},
        ),
        ({"excluded_family_roots": ["fami0001"]}, {"unknown"}, {"s1", "s2"}),
    ],
)
def test_scopes_do_not_read_or_propagate_matching_profiles(
    filters, expected_languages, expected_societies, exploration, monkeypatch
):
    def forbidden(*args):
        pytest.fail("material scope must not read fixed pair decisions")

    monkeypatch.setattr(exploration[0].connections, "decisions", forbidden)
    result = read_observations(*exploration, {"variables": ["grambank:Y1", "dplace:X1"], **filters})
    for source, selected, universe in [
        ("grambank", expected_languages, {"l1": "l1", "l2": "l2", "l5": "unknown"}),
        ("dplace", expected_societies, {"s1": "s1", "s2": "s2"}),
    ]:
        assert {
            universe[o.object_id]
            for o in result.observations
            if o.source == source and o.object_id in universe
        } == selected
