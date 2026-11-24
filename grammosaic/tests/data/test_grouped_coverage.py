"""Coverage projection preserves original identity and actual supporting connections."""

from types import SimpleNamespace

from grammosaic.data.exploration import explore_data
from grammosaic.data.exploration.coverage import grouped_coverage
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.data.preparation import sources as sources


def original(key, language=False, family="f", area=None):
    return SimpleNamespace(
        object_key=key,
        variable_id="Y" if language else "X",
        column_id="Y" if language else "X",
        unit="original_language_record" if language else "original_society_record",
        family_root=family,
        family_name="Family" if family else None,
        society_area=area,
    )


def site(language, society, reasons=None, common=False):
    return dict(
        language_key=language,
        society_key=society,
        object_keys=[k for k in (language, society) if k],
        reasons=reasons or {},
        common_usable=common,
    )


def test_each_variable_can_be_usable_without_one_common_society():
    observations = [original("l", True), original("a", area="A"), original("b", area="B")]
    sites = [site("l", "a", {"Z": "null_value"}), site("l", "b", {"X": "null_value"})]
    family, area = grouped_coverage(observations, sites, ["Y", "X", "Z"], language_variables=["Y"])
    row = family.rows[0]
    assert row.candidate_count == 1 and row.common_count == 0
    assert [c.usable_count for c in row.cells] == [1, 1, 1, 0]
    assert row.cells[1].usable_site_indices == [0]
    assert row.cells[2].usable_site_indices == [1]
    assert row.cells[-1].unavailable_site_indices == [0, 1]
    assert [r.candidate_count for r in area.rows] == [1, 1]


def test_original_identity_unknown_groups_and_orphan_society():
    observations = [
        original("l", True),
        original("same-code-other-record", True),
        original("unknown", True, family=None),
        original("s", family=None),
    ]
    sites = [
        site("l", None, {"X": "no_observation", "__link__": "no_fixed_pair"}),
        site("same-code-other-record", None, {"Y": "multiple_observations"}, None),
        site("unknown", None, {"Y": "unknown"}, None),
        site("no-original-language", "s", {"Y": "no_observation"}),
    ]
    family, area = grouped_coverage(observations, sites, ["Y", "X"], language_variables=["Y"])
    assert family.rows[0].candidate_count == 2
    assert family.rows[0].cells[0].usable_count == 1
    assert family.rows[0].cells[0].unresolved_count == 1
    assert family.rows[1].key is None and family.rows[1].candidate_count == 1
    assert family.rows[1].cells[-1].unresolved_count == 1
    assert area.rows[0].key is None and area.rows[0].candidate_count == 1
    assert area.rows[0].candidate_site_indices == [3]


def test_empty_language_material_keeps_unit_and_society_only_uses_annotations():
    observations = [original("s")]
    sites = [site(None, "s", common=True)]
    family, area = grouped_coverage(observations, sites, ["Y", "X"], language_variables=["Y"])
    assert family.unit == "language" and family.rows == []
    family, area = grouped_coverage(observations, sites, ["X"], language_variables=[])
    assert family.unit == area.unit == "society"
    assert family.rows[0].common_count == 1
    only_language = grouped_coverage(
        [original("l", True)], [site("l", None, common=True)], ["Y"], language_variables=["Y"]
    )
    assert len(only_language) == 1


def test_description_before_pagination_matches_saved_projection(exploration):
    variables = ["grambank:Y1", "dplace:X1", "dplace:X2"]
    complete = explore_data(*exploration, {"variables": variables, "limit": 1000})
    page = explore_data(*exploration, {"variables": variables, "limit": 1})
    assert page.has_more
    assert page.descriptive.grouped_coverage == complete.descriptive.grouped_coverage
    assert (
        grouped_coverage(
            complete.observations,
            complete.descriptive.sample_sites,
            complete.descriptive.sample_variables,
            language_variables=["grambank:Y1"],
        )
        == complete.descriptive.grouped_coverage
    )


def test_language_aggregate_prefers_actual_common_support_over_unknown_connections():
    observations = [original("l", True), original("a"), original("b")]
    sites = [site("l", "a", {"X": "multiple_observations"}, None), site("l", "b", common=True)]
    family, _ = grouped_coverage(observations, sites, ["Y", "X"], language_variables=["Y"])
    row = family.rows[0]
    assert row.common_count == 1
    assert row.cells[1].usable_site_indices == [1]
    assert row.cells[1].unresolved_count == 0
    assert row.cells[-1].usable_site_indices == [1]
    assert row.candidate_site_indices == [0, 1]


def test_context_ignores_extra_variable_overwriting_the_same_object():
    observations = [original("l", True), original("s")]
    extra = original("l", True, family="incorrect")
    extra.variable_id = "EXTRA"
    extra.column_id = "EXTRA"
    observations.append(extra)
    family, _ = grouped_coverage(
        observations, [site("l", "s", common=True)], ["Y", "X"], language_variables=["Y"]
    )
    assert family.rows[0].key == "f"
    assert family.rows[0].candidate_count == 1
