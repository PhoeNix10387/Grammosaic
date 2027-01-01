"""Exact missingness selections retain the records behind each saved member."""

import pytest

from grammosaic.data.exploration.missing_records import read_missing_records
from grammosaic.data.exploration.reader import explore_data
from grammosaic.data.exploration.transforms import TransformCommand, execute_transform
from grammosaic.errors import ConflictError
from grammosaic.research.discussion_contracts import ExplorationSelection
from tests.fixtures.data.exploration import exploration as exploration


def test_transform_cause_reads_input_and_saved_raw_record_without_repeating_groups(exploration):
    assets, catalog = exploration
    original = "dplace:X2"
    output = "dplace:derived_log"
    product = execute_transform(
        assets,
        catalog,
        TransformCommand(
            input_variable_ids=[original],
            output_variable_id=output,
            method={"kind": "numeric", "function": "ln"},
        ),
    )
    result = explore_data(
        assets,
        catalog,
        {"variables": [output, original]},
        products={output: product},
        full_population=True,
    )
    pattern = {output: "transform_undefined"}
    cause = {output: "nonpositive_log_input"}
    page = read_missing_records(result, missing_pattern=pattern, cause_group=cause)
    assert page.total == 1
    row, native = page.members[0].columns
    assert row.reason == "transform_undefined"
    assert row.cause == "nonpositive_log_input"
    record = row.observations[0]
    assert record.record_kind == "derived"
    assert record.location is None
    assert record.execution_ref == product.definition.derivation.execution_ref
    direct = record.inputs[0]
    assert direct.record_kind == "original"
    assert direct.measurement_ref == product.definition.derivation.inputs[0]
    assert direct.observation.raw_value == "0"
    assert direct.observation.raw_record == native.observations[0].observation.raw_record
    assert direct.observation.raw_record is not None
    assert direct.location == native.observations[0].location
    assert direct.location.table == "observations"
    with pytest.raises(ConflictError):
        read_missing_records(result, missing_pattern=pattern, cause_group={output: "other"})

    selection = ExplorationSelection(
        missing_pattern=next(
            p for p in result.descriptive.missing_patterns if p.reasons == pattern
        ),
        read_assets_id=result.read_assets_id,
        object_keys=page.members[0].site.object_keys,
        variables=result.variables,
        sample_sites=[page.members[0].site],
        observations=[
            row for row in result.observations if row.object_key in page.members[0].site.object_keys
        ],
    )
    # Exercise the persisted receipt serialization.
    restored = ExplorationSelection.model_validate_json(selection.model_dump_json())
    member = read_missing_records(restored, cause_group=cause).members[0]
    assert member.site == page.members[0].site
    assert member.columns == page.members[0].columns
    # The original rows remain readable without a saved frame, but position zero
    # would silently point at a different member of the full population.
    assert "site_index" not in member.model_dump(mode="json")
    restored.missing_diagnosis = {"site_indices": [5, 6]}
    with pytest.raises(ConflictError, match="原样本位置"):
        read_missing_records(restored)


def test_original_population_real_pair_missing_records_and_paging(public_data_root):
    from grammosaic.data.sources.foundation import FoundationData

    pytest.importorskip("research_data.access")
    root = public_data_root
    if not (root / "associations/language-society/prepared/data.sqlite").exists():
        pytest.skip("saved foundation associations unavailable")
    from collections import Counter
    from types import SimpleNamespace

    from grammosaic.data.exploration.formation import build_sample_formation
    from grammosaic.data.exploration.sampling import select_sample

    language, society = "grambank:GB059", "dplace:EA066"
    assets = FoundationData(root)
    result = explore_data(
        assets,
        None,
        {"variables": [language, society]},
        full_population=True,
    )
    # A recorded observation with a missing value has different provenance from
    # a missing measurement record in an established language–society pair.
    pair_groups = [p for p in result.descriptive.missing_patterns if len(p.reasons) == 1]
    pattern = next(
        p for p in pair_groups if p.reasons == {language: "no_observation"} and p.units > 1
    )
    first = read_missing_records(result, missing_pattern=pattern.reasons, limit=1)
    second = read_missing_records(result, missing_pattern=pattern.reasons, offset=1, limit=1)
    assert first.total == second.total == pattern.units
    assert first.has_more
    member = first.members[0]
    assert member.site.society_key != second.members[0].site.society_key
    absent, observed = member.columns
    assert absent.reason == "no_observation"
    assert absent.observations == []
    assert len(observed.observations) == 1
    record = observed.observations[0]
    assert record.record_kind == "original"
    assert record.observation.object_key == member.site.society_key
    assert record.observation.raw_record
    assert record.location.ordinal == record.observation.ordinal
    assert read_missing_records(
        result, missing_pattern=pattern.reasons, object_key=member.site.society_key
    ).members == [member]

    # One language can have several fixed society partners. Check the exact
    # record identities, not merely equal group sizes or aggregate weights.
    sample = select_sample(result.variables, result.observations, [language, society], assets)
    formation, ledger = build_sample_formation(
        SimpleNamespace(
            variables=result.variables,
            observations=result.observations,
            topology=result.topology,
            formation_source_rows={},
        ),
        sample,
    )
    joint = formation["stages"][-1]
    assert (
        joint["count"],
        joint["language_count"],
        joint["society_count"],
        joint["total_weight"],
    ) == (
        result.descriptive.common_units,
        result.descriptive.language_count,
        result.descriptive.society_count,
        result.descriptive.total_weight,
    )
    frequency = Counter(row["language_key"] for row in ledger["joint_usable"])
    repeated, count = frequency.most_common(1)[0]
    assert count > 1
    members = read_missing_records(result, missing_pattern={}, object_key=repeated, limit=100)
    originals = {
        row["society_key"]: row for row in ledger["joint_usable"] if row["language_key"] == repeated
    }
    assert members.total == len(members.members) == len(originals) == count
    for selected in members.members:
        pair = originals[selected.site.society_key]
        assert selected.site.language_key == pair["language_key"]
        assert selected.site.weight == pair["weight"] == 1 / count
        assert not selected.site.reasons and not pair["exclusions"]
        for column in selected.columns:
            [record] = column.observations
            [saved] = pair["materials"][column.column_id]["records"]
            assert saved["location"] == record.location.model_dump(mode="json")
            assert saved["object_key"] == record.observation.object_key
            assert saved["observation_id"] == record.observation.observation_id


def test_cross_source_ambiguity_keeps_each_original_and_duplicate(exploration):
    assets, catalog = exploration
    grambank, wals = "grambank:Y1", "wals:Y3"
    result = explore_data(assets, catalog, {"variables": [grambank, wals]}, full_population=True)
    pattern = next(
        p
        for p in result.descriptive.missing_patterns
        if p.reasons.get(grambank) == "ambiguous_language_identity"
    )
    page = read_missing_records(result, missing_pattern=pattern.reasons)
    assert page.total == 1
    member = page.members[0]
    grambank_records, wals_records = member.columns
    assert grambank_records.reason == "ambiguous_language_identity"
    assert [
        (record.observation.object_id, record.observation.raw_value)
        for record in sorted(grambank_records.observations, key=lambda r: r.observation.object_id)
    ] == [("l1", "0"), ("l4", "0"), ("l4", "1")]
    assert len({record.location.ordinal for record in grambank_records.observations}) == 3
    assert wals_records.observations == []


def test_uploaded_record_retains_actual_cells_and_file_identity():
    from hashlib import sha256

    from grammosaic.data.exploration.code_measurements import external_population
    from grammosaic.data.exploration.types import CodeMeasurementInput, DescriptiveSampleSite

    raw = b"id,score,note\na,,missing\n"
    digest = sha256(raw).hexdigest()
    frozen, [column], _ = external_population(
        CodeMeasurementInput(
            file="raw.csv",
            fields=[dict(field="score", declared_type="continuous")],
            object_key="id",
            object_kind="external",
        ),
        raw,
        sha256=digest,
        kind="upload",
        file_format="csv",
        read_assets_id="assets",
        objects={},
    )
    population = frozen.population
    [row] = population.observations
    pattern = {column: "source_missing"}
    selection = ExplorationSelection(
        missing_pattern=dict(reasons=pattern, units=1),
        read_assets_id=population.read_assets_id,
        object_keys=[row.object_key],
        variables=population.variables,
        observations=[row],
        sample_sites=[
            DescriptiveSampleSite(
                language_key=None,
                society_key=None,
                object_keys=[row.object_key],
                reasons=pattern,
                common_usable=False,
                complete_societies=None,
                weight=None,
                longitude=None,
                latitude=None,
                name="a",
            )
        ],
    )
    [member] = read_missing_records(selection).members
    [record] = member.columns[0].observations
    assert record.record_kind == "original"
    assert record.observation.source == "uploaded"
    assert record.observation.raw_record["sha256"] == digest
    assert record.observation.raw_record["file"] == "raw.csv"
    assert record.observation.raw_record["record"] == {"id": "a", "score": "", "note": "missing"}
