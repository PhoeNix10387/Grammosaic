"""Independent candidate-variable reads use synthetic fixed source assets only."""

import pytest
from pydantic import ValidationError

from grammosaic.data.exploration import ExplorationQuery, ExplorationResult, explore_data
from grammosaic.data.sources.frozen import FrozenAssetChangedError
from grammosaic.data.sources.read_assets import ReadAssets
from grammosaic.errors import InvalidInputError
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.data.preparation import node
from tests.fixtures.data.preparation import sources as sources


def read(exploration, variables, **query):
    return explore_data(*exploration, {"variables": variables, **query})


def test_multiple_candidate_language_variables_without_response(exploration):
    result = read(exploration, ["grambank:Y1", "grambank:Y2", "wals:Y3"])
    assert [v.variable_id for v in result.variables] == ["grambank:Y1", "grambank:Y2", "wals:Y3"]
    assert [v.coverage.units for v in result.variables] == [5, 5, 1]
    first, second, _ = result.variables
    assert first.definition.meaning.definition == "Published definition"
    assert first.coverage.observation_records == 5
    assert first.coverage.observed_units == 4
    assert first.coverage.unobserved_units == 1
    assert first.coverage.units_with_usable_value == 2
    assert first.coverage.units_without_usable_value == 3
    assert first.coverage.single_usable_units == 1
    assert first.coverage.multiple_observation_units == 1
    assert first.coverage.status_counts == {
        "no_observation": 1,
        "undetermined": 1,
        "source_missing": 1,
        "usable": 3,
    }
    assert second.coverage.status_counts == {"undetermined": 1, "no_observation": 3, "unknown": 1}
    assert result.total == 12
    assert not result.has_more
    assert (
        ExplorationResult.model_validate_json(result.model_dump_json()).model_dump()
        == result.model_dump()
    )


def test_raw_values_missingness_and_multiple_originals_preserved(exploration):
    result = read(exploration, ["grambank:Y1"])
    zero, null, absent, repeated_one, repeated_two, missing = result.observations
    assert zero.raw_value == "0" and zero.value == "Y1-0" and zero.raw_code == "Y1-0"
    assert zero.raw_record["Comment"] == "original"
    assert zero.ordinal == 1 and zero.observation_id == "zero"
    assert zero.latitude == 10 and zero.longitude == 20
    assert zero.family_root == "fami0001" and zero.family_name == "Family one"
    assert null.value_present and null.raw_value is None and null.status == "undetermined"
    assert null.physical_state == "null" and null.semantic == "uninterpreted"
    assert not absent.value_present and absent.raw_record is None
    assert absent.status == "no_observation" and absent.ordinal is None
    assert repeated_one.observation_id == repeated_two.observation_id == "repeated"
    assert repeated_one.ordinal != repeated_two.ordinal
    assert repeated_one.unit_usable is repeated_two.unit_usable is None
    assert repeated_one.unit_observation_count == 2
    assert missing.raw_value == "9" and missing.status == "source_missing"
    assert missing.glottocode is None and missing.classification_status == "not_matched"


def test_social_only_and_disjoint_x_values_do_not_form_common_sample(exploration):
    result = read(exploration, ["dplace:X1", "dplace:X2"])
    assert all(v.unit == "original_society_record" for v in result.variables)
    assert [v.coverage.units for v in result.variables] == [3, 3]
    assert [v.coverage.units_with_usable_value for v in result.variables] == [1, 1]
    assert result.total == 6
    usable = [o for o in result.observations if o.status == "usable"]
    assert [(o.variable_id, o.object_id, o.glottocode) for o in usable] == [
        ("dplace:X1", "s1", "lang0001"),
        ("dplace:X2", "s2", "lang0001"),
    ]
    assert usable[0].value == 12.5 and usable[0].raw_value == "12.5"
    assert usable[1].value == 0 and usable[1].raw_value == "0"
    assert usable[0].raw_record["Year"] == "1900"
    assert "Neither side filters the other" in result.scope_basis
    unknown_population = read(exploration, ["dplace:X3"]).variables[0]
    assert unknown_population.collection_id is None
    assert unknown_population.coverage.units == 1
    assert "observed original societies only" in unknown_population.population_basis


def test_language_and_society_units_stay_separate(exploration):
    result = read(exploration, ["grambank:Y1", "dplace:X1"], glottocodes=["lang0001"])
    assert [v.coverage.units for v in result.variables] == [2, 3]
    assert result.variables[0].unit == "original_language_record"
    assert result.variables[1].unit == "original_society_record"
    assert len({o.object_key for o in result.observations}) == 5
    link_reasons = {site.reasons.get("__link__") for site in result.descriptive.sample_sites}
    assert {
        "fixed_language_outside_scope",
        "coordinate_unresolved",
        "no_fixed_pair",
    } <= link_reasons


def test_mixed_source_matching_is_stable_and_reports_actual_frozen_profile(exploration):
    variables = ["grambank:Y1", "wals:Y3", "dplace:X1"]
    result = read(exploration, variables)
    reordered = read(exploration, variables[::-1])
    assert result.descriptive.matching == reordered.descriptive.matching
    assert result.descriptive.matching.language_source == "grambank"
    assert result.descriptive.matching.selection == "default"

    def membership(summary):
        return {
            (site.language_key, site.society_key): (
                site.common_usable,
                site.weight,
                site.reasons,
                site.name,
            )
            for site in summary.sample_sites
        }

    assert membership(result.descriptive) == membership(reordered.descriptive)
    explicit = read(exploration, variables, matching_language_source="wals")
    population, matching = exploration[0].matching_profile("wals", "sample")
    assert explicit.descriptive.matching.model_dump(mode="json") == dict(
        language_source="wals",
        society_collection_id="sample",
        population_id=population.id,
        matching_id=matching.id,
        selection="explicit",
    )
    assert explicit.descriptive.matching.matching_id != result.descriptive.matching.matching_id
    with pytest.raises(InvalidInputError, match="selected language variable"):
        read(exploration, ["grambank:Y1", "dplace:X1"], matching_language_source="wals")
    with pytest.raises(InvalidInputError, match="language–society sample"):
        read(exploration, ["wals:Y3"], matching_language_source="wals")


def test_range_filters_intersect_and_empty_means_no_objects(exploration):
    result = read(
        exploration,
        ["grambank:Y1", "dplace:X1"],
        family_roots=["fami0001"],
        glottocodes=["lang0002"],
    )
    assert [v.coverage.units for v in result.variables] == [1, 3]
    assert all(
        o.glottocode == "lang0002" for o in result.observations if o.variable_id == "grambank:Y1"
    )
    isolate = read(exploration, ["grambank:Y1"], family_roots=["lang0003"])
    assert isolate.observations[0].family_root == "lang0003"
    empty = read(exploration, ["grambank:Y1"], glottocodes=[])
    assert empty.total == 0 and empty.variables[0].coverage.units == 0
    assert not empty.observations and not empty.has_more
    with pytest.raises(InvalidInputError, match="Unknown node"):
        read(exploration, ["grambank:Y1"], family_roots=["absent"])


def test_global_pagination_preserves_full_scope_counts(exploration):
    selected = ["grambank:Y1", "dplace:X1"]
    whole = read(exploration, selected)
    pages = [read(exploration, selected, offset=i, limit=2) for i in range(0, whole.total, 2)]
    assert [row for page in pages for row in page.observations] == whole.observations
    assert all(page.total == whole.total and page.variables == whole.variables for page in pages)
    assert pages[0].has_more and not pages[-1].has_more
    beyond = read(exploration, selected, offset=100)
    assert beyond.total == whole.total and not beyond.observations and not beyond.has_more


@pytest.mark.parametrize(
    "query",
    [
        {"variables": []},
        {"variables": ["a", "a"]},
        {"variables": [""]},
        {"variables": ["a"], "glottocodes": ["x", "x"]},
        {"variables": ["a"], "offset": -1},
        {"variables": ["a"], "offset": True},
        {"variables": ["a"], "limit": 0},
        {"variables": ["a"], "limit": 1001},
        {"variables": ["a"], "response_variable_id": "a"},
    ],
)
def test_query_rejects_ambiguous_or_invalid_scope(query):
    with pytest.raises(ValidationError):
        ExplorationQuery.model_validate(query)


def test_unknown_variable_and_changed_sources_fail_explicitly(exploration):
    assets, catalog = exploration
    with pytest.raises(InvalidInputError, match="Unknown exploration variable"):
        read(exploration, ["grambank:absent"])
    path = next(iter(catalog._dependencies))
    with path.open("ab") as handle:
        handle.write(b"changed")
    with pytest.raises(FrozenAssetChangedError, match="revoked"):
        read(exploration, ["grambank:Y1"])


def test_unknown_source_and_root_names_are_correctable_query_errors(exploration):
    with pytest.raises(InvalidInputError, match="unsupported variable source"):
        read(exploration, ["other:Y1"])
    with pytest.raises(InvalidInputError, match="Unknown node"):
        read(exploration, ["grambank:Y1"], family_roots=["Family one"])


def test_dispatcher_distinguishes_correctable_exploration_queries_from_asset_failures(
    exploration, tmp_path
):
    from types import SimpleNamespace

    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.tools.types import Invocation
    from grammosaic.config import ResourceConfig

    research = {"evidence": "synthetic"}
    service = SimpleNamespace(
        evidence=SimpleNamespace(manifest_bytes=b"synthetic"),
        evidence_selection=lambda *_: research["evidence"],
        get=lambda *_: research,
        read_exploration=lambda owner, identity, query: explore_data(
            *exploration, query.model_dump(exclude={"input_materials"})
        ),
    )
    tools = ResearchTools(service, ResourceConfig(runtime_root=tmp_path))
    ctx = Invocation("owner", "research", research)
    try:
        for query in (
            {"variables": ["grambank:absent"]},
            {"variables": ["other:Y1"]},
            {"variables": ["grambank:Y1"], "family_roots": ["Family one"]},
        ):
            result = tools.call(ctx, "exploration.read", {"query": query})
            assert result.status == "error"
            assert result.error.code == "invalid_input"
        assert "query.family_roots" in result.error.message
        corrected = tools.call(ctx, "exploration.read", {"query": {"variables": ["grambank:Y1"]}})
        assert corrected.status == "ok"
        path = next(iter(exploration[1]._dependencies))
        with path.open("ab") as handle:
            handle.write(b"changed")
        damaged = tools.call(ctx, "exploration.read", {"query": {"variables": ["grambank:Y1"]}})
        assert damaged.status == "error"
        assert damaged.error.code == "invalid_reference"
        assert damaged.data == {"public_error": "data_asset_changed"}
    finally:
        tools.close()


def test_topology_uses_source_language_population_not_page_or_observations(exploration):
    result = read(exploration, ["grambank:Y1", "grambank:Y2", "wals:Y3", "dplace:X1"], limit=1)
    topology = result.topology
    # Five original Grambank languages and one original WALS language, rather
    # than repeated observations/variables or societies with language annotations.
    assert topology.language_count == 6
    assert len({language.object_key for language in topology.languages}) == 6
    assert all(language.language_id == language.object_key for language in topology.languages)
    assert topology.unknown_language_count == 1
    assert any(language.state == "missing_glottocode" for language in topology.languages)
    nodes = {node.id: node for node in topology.nodes}
    assert "glottolog:unused01" not in nodes
    assert nodes["glottolog:bran0001"].ancestor_only
    assert nodes["glottolog:lang0002"].parent_id == "glottolog:bran0001"
    assert topology.read_assets_id == result.read_assets_id
    assert topology.glottolog_source is not None and topology.glottolog_table_content_id
    for offset in (0, 1, 6, 100):
        assert (
            read(exploration, result.query.variables, offset=offset, limit=1).topology == topology
        )
    scoped = read(exploration, ["grambank:Y1"], glottocodes=["lang0002"]).topology
    assert scoped.language_count == 1
    assert {node.id for node in scoped.nodes} == {
        "glottolog:fami0001",
        "glottolog:bran0001",
        "glottolog:lang0002",
    }
    assert read(exploration, ["dplace:X1"]).topology.language_count == 0


def test_shared_classification_closure_preserves_missing_ancestors_and_unknowns():
    from grammosaic.data.samples.classification_topology import classification_closure

    result = classification_closure(
        {"root": node("root", "family"), "child": node("child", "language", ["root", "absent"])},
        {
            "source:one": {"object_key": "source:one", "glottocode": "child"},
            "source:two": {"object_key": "source:two", "glottocode": "unknown"},
        },
    )
    assert result["unknown_language_count"] == 2
    assert result["missing_node_ids"] == ["glottolog:absent"]
    assert result["edges"] == []
    assert result["display_root_ids"] == ["glottolog:child", "glottolog:root"]
    assert [language.state for language in result["languages"]] == [
        "incomplete_path",
        "node_not_found",
    ]
    assert result["nodes"][0].parent_id == "glottolog:absent"


def test_descriptions_are_full_scope_and_duplicates_excluded(exploration):
    whole = read(exploration, ["grambank:Y1"])
    tiny = read(exploration, ["grambank:Y1"], limit=1, offset=3)
    assert whole.descriptive == tiny.descriptive
    summary = whole.descriptive.variables[0]
    assert summary.valid_units == 1
    assert summary.categories[0].code == "Y1-0"
    assert summary.categories[0].proportion == 1
    assert summary.exclusion_reasons["multiple_observations"] == 1


def test_common_society_sample_never_pairs_different_societies(exploration):
    summary = read(exploration, ["dplace:X1", "dplace:X2"]).descriptive
    assert summary.basis == "society_equal"
    assert summary.common_units == 0 and summary.total_weight == 0
    assert summary.common_member_keys == []
    assert summary.pair.points == []
    assert summary.common_language_categories == []
    assert sum(p.units for p in summary.missing_patterns) == 3


def test_preserved_group_sample_changes_pair_support(exploration, monkeypatch):
    originals = read(exploration, ["grambank:Y1", "dplace:X1"]).observations
    language = next(o.object_key for o in originals if o.object_id == "l1")
    society = next(o.object_key for o in originals if o.object_id == "s1")
    population, matching = exploration[0].matching_profile("grambank", "sample")
    monkeypatch.setattr(
        ReadAssets,
        "matching_profile",
        lambda *args: (
            population,
            matching.model_copy(
                update={
                    "id": "synthetic-single-assignment",
                    "societies": tuple(
                        m.model_copy(update={"language_object_key": language, "state": "matched"})
                        if m.society_object_key == society
                        else m
                        for m in matching.societies
                    ),
                }
            ),
        ),
    )
    pair = read(exploration, ["grambank:Y1", "dplace:X1"]).descriptive
    group = read(
        exploration,
        ["grambank:Y1", "dplace:X1"],
        sample_variables=["grambank:Y1", "dplace:X1", "dplace:X2"],
    ).descriptive
    assert pair.common_units == 1
    assert pair.language_count == pair.society_count == 1
    assert group.common_units == 0
    assert group.variables == pair.variables
    assert group.common_language_categories[0].language_counts_by_code == {}
    assert group.common_language_categories[0].mixed_family_roots == []
    with pytest.raises(InvalidInputError, match="include all"):
        read(exploration, ["grambank:Y1"], sample_variables=["dplace:X1"])


def test_society_area_scope_requires_installed_catalog(exploration):
    with pytest.raises(InvalidInputError, match="Unknown Area"):
        read(exploration, ["dplace:X1"], society_areas=["Africa"])


def test_weighted_inverse_ecdf_is_not_interpolated(exploration):
    from grammosaic.data.exploration.descriptive import distribution
    from grammosaic.data.exploration.measurement_reading import load_measurement

    card = load_measurement(exploration[0], "dplace:X1")
    summary = distribution(card, [(0.0, 0.5), (10.0, 0.5), (20.0, 1.0)])
    assert summary.numeric.q25 == 0
    assert summary.numeric.median == 10
    assert summary.numeric.q75 == 20
    assert sum(b.weight for b in summary.histogram) == 2
    assert summary.histogram[0].lower == 0
    assert summary.histogram[-1].upper == 20


def test_cross_side_weights_split_one_language_across_usable_societies(exploration):
    from types import SimpleNamespace

    from grammosaic.data.exploration.descriptive import describe

    result = read(exploration, ["grambank:Y1", "dplace:X1"])
    originals = result.observations
    language = next(o.object_key for o in originals if o.object_id == "l1")
    society_keys = {o.object_key for o in originals if o.object_id in {"s1", "s2"}}
    population, matching = exploration[0].matching_profile("grambank", "sample")
    fixed = SimpleNamespace(
        check=exploration[0].check,
        manifest=exploration[0].manifest,
        metadata=exploration[0].metadata,
        dependency_digest=exploration[0].dependency_digest,
        matching_profile=lambda *_: (
            population,
            matching.model_copy(
                update={
                    "id": "synthetic-two-assignments",
                    "societies": tuple(
                        m.model_copy(update={"language_object_key": language, "state": "matched"})
                        if m.society_object_key in society_keys
                        else m
                        for m in matching.societies
                    ),
                }
            ),
        ),
    )
    originals = [
        o.model_copy(update={"unit_usable": True, "status": "usable", "value": 30.0})
        if o.variable_id == "dplace:X1" and o.object_id == "s2"
        else o
        for o in originals
    ]
    summary = describe(result.variables, originals, result.query, fixed)
    assert summary.language_count == 1
    assert summary.society_count == summary.contribution_count == 2
    assert set(summary.common_member_keys) == {language, *society_keys}
    assert summary.total_weight == 1
    assert summary.family_composition[0].root == "fami0001"
    assert summary.family_composition[0].units == 1
    assert summary.family_composition[0].weight == 1
    assert summary.common_language_categories[0].model_dump() == {
        "variable_id": "grambank:Y1",
        "column_id": "grambank:Y1",
        "language_counts_by_code": {"Y1-0": 1},
        "named_families_with_one_code": 1,
        "named_families_with_multiple_codes": 0,
        "mixed_family_roots": [],
        "unassigned_languages": 0,
    }
    assert [p.weight for p in summary.pair.points] == [0.5, 0.5]
    usable_sites = [s for s in summary.sample_sites if s.common_usable is True]
    assert len(usable_sites) == 2
    assert [s.complete_societies for s in usable_sites] == [2, 2]
    assert [s.weight for s in usable_sites] == [0.5, 0.5]
    assert {s.society_key for s in usable_sites} == society_keys
    assert all(language in s.object_keys for s in usable_sites)
    assert summary.pair.groups[0].distribution.numeric.median == 12.5


def test_common_category_family_counts_use_each_bound_language_record(exploration):
    from grammosaic.data.exploration.descriptive import describe

    grambank, wals = "grambank:Y1", "wals:Y3"
    result = read(exploration, [grambank, wals])
    wals_record = next(row for row in result.observations if row.variable_id == wals)
    original_codes = {"l1": "Y1-0", "l2": "Y1-1", "l3": "Y1-1", "l5": "Y1-0"}
    observations = []
    for row in result.observations:
        if row.variable_id != grambank or row.object_id not in original_codes:
            continue
        glottocode = row.glottocode or "lang0005"
        observations.append(
            row.model_copy(
                update={
                    "glottocode": glottocode,
                    "value": original_codes[row.object_id],
                    "unit_usable": True,
                }
            )
        )
        # This measurement has its own classification and original object identity.
        if row.object_id == "l2":
            observations.append(wals_record)
        else:
            observations.append(
                wals_record.model_copy(
                    update={
                        "object_key": f"wals:{row.object_id}",
                        "glottocode": glottocode,
                        "family_root": None,
                        "family_name": None,
                    }
                )
            )
    summary = describe(
        result.variables,
        observations,
        ExplorationQuery(variables=[grambank], sample_variables=[grambank, wals]),
        exploration[0],
    )
    assert summary.language_count == 4
    assert [item.model_dump() for item in summary.common_language_categories] == [
        {
            "variable_id": grambank,
            "column_id": grambank,
            "language_counts_by_code": {"Y1-0": 2, "Y1-1": 2},
            "named_families_with_one_code": 1,
            "named_families_with_multiple_codes": 1,
            "mixed_family_roots": ["fami0001"],
            "unassigned_languages": 1,
        },
        {
            "variable_id": wals,
            "column_id": wals,
            "language_counts_by_code": {"Y3-1": 4},
            "named_families_with_one_code": 1,
            "named_families_with_multiple_codes": 0,
            "mixed_family_roots": [],
            "unassigned_languages": 3,
        },
    ]


def test_joint_map_sites_exist_for_whole_group_and_keep_actual_position_domain(exploration):
    result = read(exploration, ["grambank:Y1", "dplace:X1", "dplace:X2"])
    summary = result.descriptive
    assert summary.pair is None
    assert len(summary.sample_sites) == summary.candidate_units
    assert not any(s.common_usable is True for s in summary.sample_sites)
    society_rows = {
        o.object_key: o for o in result.observations if o.unit == "original_society_record"
    }
    for site in summary.sample_sites:
        if site.society_key is not None:
            original = society_rows[site.society_key]
            assert (site.longitude, site.latitude) == (original.longitude, original.latitude)
        assert site.weight is None
    single = read(exploration, ["grambank:Y1"]).descriptive
    assert len(single.sample_sites) == single.candidate_units
    assert all(s.complete_societies is None for s in single.sample_sites)
    assert any(s.common_usable is None for s in single.sample_sites)


def test_full_population_reads_once_with_the_same_scientific_summaries(exploration, monkeypatch):
    from grammosaic.data.exploration import reader

    query = {"variables": ["grambank:Y1", "dplace:X1"], "offset": 2, "limit": 1}
    expected = explore_data(*exploration, {**query, "offset": 0, "limit": 1000})
    describe = reader.describe
    topology = reader.classification_closure
    calls = {"describe": 0, "topology": 0}

    def counted_describe(*args, **kwargs):
        calls["describe"] += 1
        return describe(*args, **kwargs)

    def counted_topology(*args):
        calls["topology"] += 1
        return topology(*args)

    monkeypatch.setattr(reader, "describe", counted_describe)
    monkeypatch.setattr(reader, "classification_closure", counted_topology)
    actual = explore_data(*exploration, query, full_population=True)
    assert calls == {"describe": 1, "topology": 1}
    assert actual.observations == expected.observations
    assert actual.variables == expected.variables
    assert actual.topology == expected.topology
    assert actual.descriptive == expected.descriptive
    assert actual.total == expected.total == len(actual.observations)
    assert actual.offset == 0 and not actual.has_more
    assert any(row.latitude is None for row in actual.observations)


def test_joint_description_joins_after_independent_material_scopes(exploration, monkeypatch):
    from grammosaic.data.exploration import scope

    # The original fixture uses a source-native table identity; take it directly.
    from grammosaic.data.exploration.measurement_reading import load_measurement

    card = load_measurement(exploration[0], "dplace:X1")
    monkeypatch.setattr(
        scope,
        "installed_areas",
        lambda _: ({("dplace", card.bindings[0].object_table, "s1"): "A"}, {"A"}),
    )
    result = read(
        exploration,
        ["grambank:Y1", "dplace:X1"],
        glottocodes=["lang0003"],
        society_areas=["A"],
    )
    assert [v.coverage.units for v in result.variables] == [1, 1]
    assert result.descriptive.common_units == 0
    assert result.descriptive.total_weight == 0
