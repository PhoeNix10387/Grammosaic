"""Synthetic adopted readings retain measurement identity and original sample units."""

from grammosaic.data.exploration import explore_data
from grammosaic.data.exploration.descriptive import describe
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.data.material_columns import _columns
from tests.fixtures.data.preparation import sources as sources


def test_same_measurement_readings_keep_distinct_series_and_original_weight(exploration):
    columns, rows, query = _columns(exploration)
    summary = describe(columns, rows, query, None)
    assert [d.variable_id for d in summary.variables] == ["grambank:Y1"] * 2
    assert [d.column_id for d in summary.variables] == query.column_ids
    assert summary.sample_column_ids == query.column_ids
    assert summary.sample_variables == ["grambank:Y1"] * 2
    assert summary.common_units == summary.total_weight == 1
    assert summary.pair.variables == ["grambank:Y1"] * 2
    assert summary.pair.column_ids == query.column_ids
    assert set(summary.pair.points[0].values) == set(query.column_ids)
    assert any("multiple_observations" in p.reasons.values() for p in summary.missing_patterns)
    assert [c.column_id for c in summary.grouped_coverage[0].rows[0].cells] == [
        *query.column_ids,
        None,
    ]


def test_material_scope_exclusion_differs_from_missing_observation(exploration):
    columns, rows, query = _columns(exploration)
    usable = next(o for o in rows if o.column_id == "reading:a" and o.unit_usable)
    columns[1] = columns[1].model_copy(update={"scope_object_keys": []})
    rows = [o for o in rows if o.column_id == "reading:a"]
    summary = describe(columns, rows, query, None)
    assert summary.common_units == 0
    assert any(
        p.reasons.get("reading:b") == "outside_material_scope" for p in summary.missing_patterns
    )
    columns[1] = columns[1].model_copy(update={"scope_object_keys": [usable.object_key]})
    summary = describe(columns, rows, query, None)
    assert any(p.reasons.get("reading:b") == "no_observation" for p in summary.missing_patterns)


def test_duplicate_language_and_society_columns_do_not_multiply_fixed_links(exploration):
    from grammosaic.data.exploration.sampling import select_sample

    population = explore_data(*exploration, {"variables": ["grambank:Y1", "dplace:X1"]})
    from types import SimpleNamespace

    assets = exploration[0]
    population_binding, matching = assets.matching_profile("grambank", "sample")
    language = next(o.object_key for o in population.observations if o.object_id == "l1")
    fixed = SimpleNamespace(
        check=assets.check,
        manifest=assets.manifest,
        metadata=assets.metadata,
        dependency_digest=assets.dependency_digest,
        matching_profile=lambda *_: (
            population_binding,
            matching.model_copy(
                update={
                    "societies": tuple(
                        m.model_copy(update={"language_object_key": language, "state": "matched"})
                        for m in matching.societies
                    )
                }
            ),
        ),
    )
    originals = [
        o.model_copy(update={"unit_usable": True, "status": "usable", "value": 30.0})
        if o.variable_id == "dplace:X1" and o.object_id == "s2"
        else o
        for o in population.observations
    ]
    columns = [
        variable.model_copy(update={"column_id": f"{variable.variable_id}:{reading}"})
        for variable in population.variables
        for reading in ("a", "b")
    ]
    rows = [
        observation.model_copy(update={"column_id": column.column_id})
        for column in columns
        for observation in originals
        if observation.variable_id == column.variable_id
    ]
    sample = select_sample(columns, rows, [c.column_id for c in columns], fixed)
    baseline = select_sample(
        population.variables, originals, [v.column_id for v in population.variables], fixed
    )
    assert sample["counts"]["candidate_units"] == baseline["counts"]["candidate_units"]
    for result in (baseline, sample):
        assert result["counts"]["common_units"] == 2
        assert result["counts"]["contribution_count"] == 2
        assert result["counts"]["language_count"] == 1
        assert result["counts"]["society_count"] == 2
        assert result["counts"]["total_weight"] == 1
        assert [member["weight"] for member in result["members"]] == [0.5, 0.5]
        complete_sites = [site for site in result["sample_sites"] if site["common_usable"]]
        assert [site["complete_societies"] for site in complete_sites] == [2, 2]
        assert [site["weight"] for site in complete_sites] == [0.5, 0.5]
    assert len(sample["members"][0]["values"]) == 4


def test_joint_missing_causes_count_links_and_keep_unexplained_members():
    from types import SimpleNamespace as Row

    from grammosaic.data.exploration.descriptive import attach_missing_causes
    from grammosaic.data.exploration.types import DescriptiveMissingPattern

    reasons = {"language": "transform_undefined", "society": "transform_undefined"}
    pattern = DescriptiveMissingPattern(reasons=reasons, units=3)
    sites = [
        Row(object_keys=keys, reasons=reasons) for keys in [["L", "A"], ["L", "B"], ["M", "C"]]
    ]
    rows = [
        Row(
            column_id=col,
            object_key=key,
            status="transform_undefined",
            unit_usable=False,
            transform_reason=reason,
        )
        for col, key, reason in [
            ("language", "L", "no code"),
            ("society", "A", "ineligible input"),
            ("society", "B", "ineligible input"),
            ("language", "M", None),
        ]
    ]
    attach_missing_causes(Row(sample_sites=sites, missing_patterns=[pattern]), rows)
    assert [(g.reasons, g.units) for g in pattern.cause_groups] == [
        ({"language": "no code", "society": "ineligible input"}, 2),
        ({}, 1),
    ]
