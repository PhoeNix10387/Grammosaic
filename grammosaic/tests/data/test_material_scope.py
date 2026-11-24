"""Material scopes apply locally before fixed cross-side correspondence."""

from types import SimpleNamespace

import pytest

from grammosaic.data.exploration import ExplorationQuery
from grammosaic.data.exploration.scope import scope_members
from tests.fixtures.data.preparation import node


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
    filters, expected_languages, expected_societies
):
    cards = [
        SimpleNamespace(
            id=source,
            database=source,
            reading=SimpleNamespace(object_table="objects", glottocode_field="code"),
        )
        for source in ("grambank", "dplace")
    ]
    objects = {
        "grambank": {
            "objects": {
                "l1": {"code": "lang0001"},
                "l2": {"code": "lang0002"},
                "unknown": {"code": None},
            }
        },
        "dplace": {"objects": {"s1": {}, "s2": {}}},
    }
    classification = {
        "available": {"glottolog"},
        "type_config_identity": None,
        "languoids": {
            n["ID"]: n
            for n in [
                node("fami0001", "family"),
                node("bran0001", "family", ["fami0001"]),
                node("lang0001", "language", ["fami0001"]),
                node("lang0002", "language", ["fami0001", "bran0001"]),
            ]
        },
    }
    from grammosaic.data.samples.preparation import _identity
    from grammosaic.data.samples.readable_utils import object_key

    reports = {s: {"source": s} for s in objects}
    # Passing no assets proves scope selection requires no matching-profile reads.
    result = scope_members(
        None,
        cards,
        objects,
        reports,
        classification,
        ExplorationQuery(variables=["grambank:Y"], **filters),
        {("dplace", "objects", "s1"): "A"},
    )
    for source, identifiers in [("grambank", expected_languages), ("dplace", expected_societies)]:
        assert result[source] == {
            object_key(source, _identity(reports[source]), "objects", identifier)
            for identifier in identifiers
        }
