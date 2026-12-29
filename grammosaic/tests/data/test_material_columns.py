"""Synthetic adopted readings retain measurement identity and original sample units."""

from grammosaic.data.exploration import explore_data
from grammosaic.data.exploration.descriptive import describe
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.data.exploration import with_pairs
from tests.fixtures.data.material_columns import _columns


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


def test_duplicate_language_and_society_columns_do_not_multiply_fixed_links(
    exploration, monkeypatch
):
    from types import SimpleNamespace

    from grammosaic.data.exploration.formation import build_sample_formation
    from grammosaic.data.exploration.sampling import select_sample

    population = explore_data(*exploration, {"variables": ["grambank:Y1", "dplace:X1"]})

    assets = exploration[0]
    fixed = assets
    language = next(o.object_key for o in population.observations if o.object_id == "l1")
    with_pairs(
        monkeypatch,
        fixed,
        language,
        {o.object_key for o in population.observations if o.source == "dplace"},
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
    formation, ledger = build_sample_formation(
        SimpleNamespace(
            variables=columns,
            observations=rows,
            topology=population.topology,
            formation_source_rows={},
        ),
        sample,
    )
    matches = ledger["actual_correspondence"]
    decisions = fixed.connections.decisions
    profile = decisions("grambank", "sample")["matches"]
    assert len(matches) == len(profile) == 3
    assert decisions("grambank", "sample", object_ids=[language])["matches"] == profile
    society = profile[0]["society_object_id"]
    assert decisions("grambank", "sample", object_ids=[society])["matches"] == profile[:1]
    assert len({row["id"] for row in matches}) == len(matches)
    assert len({row["society_key"] for row in matches}) == len(matches)
    assert {row["language_key"] for row in matches} == {language}
    joint = formation["stages"][-1]
    assert (joint["unit"], joint["count"], joint["total_weight"]) == (
        "language_society_pair",
        2,
        1.0,
    )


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
            outside_measurement_scope=False,
            observation_id=key,
            ordinal=None,
            selection_eligible=True,
        )
        for col, key, reason in [
            ("language", "L", "no code"),
            ("society", "A", "ineligible input"),
            ("society", "B", "ineligible input"),
            ("language", "M", None),
        ]
    ]
    attach_missing_causes(
        Row(sample_sites=sites, missing_patterns=[pattern], sample_column_ids=list(reasons)), rows
    )
    assert [(g.reasons, g.units) for g in pattern.cause_groups] == [
        ({"language": "no code", "society": "ineligible input"}, 2),
        ({}, 1),
    ]


def test_formation_retains_source_scope_placeholders_and_overlapping_exclusions(exploration):
    from types import SimpleNamespace

    from grammosaic.data.exploration.formation import build_sample_formation
    from grammosaic.data.exploration.sampling import select_sample

    columns, rows, query = _columns(exploration)
    ids = query.column_ids
    usable = next(row for row in rows if row.column_id == ids[0] and row.unit_usable)
    out_of_scope = next(
        row for row in rows if row.column_id == ids[1] and row.object_key == usable.object_key
    )
    source = {column: [row for row in rows if row.column_id == column] for column in ids}
    columns[1] = columns[1].model_copy(
        update={
            "scope_object_keys": sorted(
                {row.object_key for row in source[ids[1]]} - {usable.object_key}
            )
        }
    )
    rows = [
        row.model_copy(
            update={
                "unit_usable": False,
                "status": "source_missing",
                "selection_eligible": False,
            }
        )
        if row is usable
        else row
        for row in rows
        if row is not out_of_scope
    ]
    population = SimpleNamespace(
        variables=columns,
        observations=rows,
        topology=explore_data(*exploration, {"variables": ["grambank:Y1"]}).topology,
        formation_source_rows=source,
    )

    sample = select_sample(columns, rows, ids, None)
    summary, ledger = build_sample_formation(population, sample)
    assert (summary, ledger) == build_sample_formation(
        population, select_sample(columns[::-1], rows[::-1], ids[::-1], None)
    )
    source_ref = next(
        row
        for row in ledger["source_records"]
        if row["column_id"] == ids[1] and row["object_key"] == usable.object_key
    )
    assert source_ref["observation_id"] == out_of_scope.observation_id
    assert source_ref["location"]["ordinal"] == out_of_scope.ordinal
    assert source_ref["location"]["table"] == columns[1].object_binding.table
    assert source_ref["exclusions"] == [{"column_id": ids[1], "reason": "outside_material_scope"}]
    assert all(row["observation_id"] is not None for row in ledger["source_records"])
    assert not any(
        row["column_id"] == ids[1] and row["object_key"] == usable.object_key
        for row in ledger["enumerated_population"]
    )
    candidate = next(
        row for row in ledger["candidate_pairs"] if row["language_key"] == usable.object_key
    )
    assert candidate["exclusions"] == [
        {"column_id": ids[0], "reason": "outside_category_selection"},
        {"column_id": ids[0], "reason": "source_missing"},
        {"column_id": ids[1], "reason": "outside_material_scope"},
    ]
    assert candidate in ledger["actual_correspondence"]
    stage = next(s for s in summary["stages"] if s["stage"] == "candidate_pairs")
    assert stage["language_count"] == len({row.object_key for row in rows})
    assert candidate not in ledger["joint_usable"]
    assert candidate["weight"] is None

    from grammosaic.data.exploration.missing_diagnosis import diagnose_missing_pattern
    from grammosaic.data.exploration.missing_records import read_missing_records
    from grammosaic.research.discussion_contracts import ExplorationSelection

    summary = describe(columns, rows, query, None, sample=sample)
    site = next(site for site in summary.sample_sites if site.language_key == usable.object_key)
    pattern = next(
        pattern for pattern in summary.missing_patterns if pattern.reasons == site.reasons
    )
    assert pattern.additional_exclusions == {ids[0]: {"outside_category_selection": 1}}
    selection = ExplorationSelection(
        read_assets_id="same-saved-materials",
        variables=columns,
        observations=rows,
        sample_sites=[site],
        object_keys=site.object_keys,
        missing_pattern=dict(reasons=site.reasons, units=1),
    )
    [selected] = read_missing_records(selection).members
    assert {(col.column_id, why) for col in selected.columns for why in col.exclusions} == {
        (cause["column_id"], cause["reason"]) for cause in candidate["exclusions"]
    }
    diagnosis = diagnose_missing_pattern(
        SimpleNamespace(
            has_more=False,
            offset=0,
            total=len(rows),
            descriptive=summary,
            observations=rows,
        ),
        site.reasons,
        sites=[site],
    )
    assert {(cause["column_id"], cause["reason"]) for cause in diagnosis["causes"]} == {
        (cause["column_id"], cause["reason"]) for cause in candidate["exclusions"]
    }
    assert diagnosis["cause_overlap"] == [dict(distinct_causes=3, column_causes=3, candidates=1)]


def test_single_material_freezes_formation_without_reading_the_same_scope_twice(
    exploration, monkeypatch
):
    from types import SimpleNamespace

    from grammosaic.data.exploration.formation import build_sample_formation
    from grammosaic.data.measurements.store import content_reference
    from grammosaic.research import material_description
    from grammosaic.research.exploration_inputs import ExplorationInputs

    variable = explore_data(*exploration, {"variables": ["grambank:Y1"]}).variables[0]
    measurement = content_reference(variable.measurement)
    interpretation = content_reference(variable.interpretation)
    material = {
        "id": "reading:a",
        "measurement": {"id": variable.variable_id, "sha256": measurement.digest},
        "name": "Original language measurement",
        "adoption": {"id": "reading:a", "digest": measurement.digest},
        "scope": {"kind": "language"},
    }
    reading = SimpleNamespace(
        measurement=variable.measurement,
        measurement_ref=measurement,
        interpretations=[variable.interpretation],
        interpretation_refs=[interpretation],
    )
    request = SimpleNamespace(
        variables=[material["id"]],
        sample_variables=None,
        society_collection_id=None,
        matching_language_source=None,
        offset=0,
        limit=5,
    )
    source_read = material_description.read_observations
    calls = 0

    def count_read(*args, **kwargs):
        nonlocal calls
        calls += 1
        return source_read(*args, **kwargs)

    def freeze(population, sample):
        summary, ledger = build_sample_formation(population, sample)
        assert [stage["stage"] for stage in summary["stages"]] == [
            "source_records",
            "enumerated_population",
            "joint_usable",
        ]
        assert set(ledger) == {"source_records", "enumerated_population", "joint_usable"}
        assert summary["stages"][-1]["count"] == sample["counts"]["common_units"]
        assert population.formation_source_rows[material["id"]]
        return "sample:test"

    monkeypatch.setattr(material_description, "read_observations", count_read)
    result = material_description.describe_materials(
        *exploration,
        request,
        ExplorationInputs([(material, reading)], None),
        {},
        save_sample=freeze,
    )

    assert result.descriptive.sample_ref == "sample:test"
    assert calls == 1
