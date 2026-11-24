"""Frozen category inclusion precedes common samples and numerical weighting."""

import json
from collections import defaultdict
from types import SimpleNamespace as NS

import pytest

from grammosaic.data.measurements.models import Category
from grammosaic.data.measurements.semantics import default_interpretation
from grammosaic.data.samples.analysis_wide import (
    project_wide,
    read_analysis_wide,
    write_analysis_wide,
)
from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader
from grammosaic.modeling.methods.additive_support import collect_support
from tests.fixtures.data.derived_preparation import derived_preparation as derived_preparation
from tests.fixtures.data.preparation import sources as sources
from tests.fixtures.modeling.additive import fixture, rebind, slim


def restricted_reader(*, included_codes, y_codes=None, duplicate_y=False):
    source, catalog, spec, _ = fixture(["nominal"])
    x = source.variables[1]
    x.description.value_domain.categories.append(Category(code="third", label="Third category"))
    x.interpretations = [default_interpretation(x.description)]
    x.records[0].code = x.records[0].value = "third"
    original = slim(source, catalog)
    execution = original.header.execution_input.model_copy(deep=True)
    execution.materials[1].included_codes = included_codes
    execution.materials[0].included_codes = y_codes
    observations = {v.description.id: defaultdict(list) for v in source.variables}
    details = {}
    for v in source.variables:
        for ordinal, observation in enumerate(v.records):
            value = observation.code
            observations[v.description.id][observation.object_id].append(
                (ordinal, (value, "usable"))
            )
            details[v.description.id, observation.object_id, ordinal] = dict(
                raw_code=observation.code,
                source_status="usable",
                semantic="substantive",
                physical_state="present",
            )
    if duplicate_y:
        y_id = source.variables[0].description.id
        native, cells = next(iter(observations[y_id].items()))
        cells.append((1000, ("other", "usable")))
        details[y_id, native, 1000] = dict(
            raw_code="other",
            source_status="usable",
            semantic="substantive",
            physical_state="present",
        )
    population = NS(
        id=source.population.id,
        sources=source.sources,
        language_source="grambank",
        society_collection_id="EA",
        languages=source.population.languages,
        societies=source.population.societies,
    )
    matching = NS(
        id=source.matching.id, population_id=population.id, societies=source.matching.societies
    )
    header, table = project_wide(
        [v.description for v in source.variables],
        observations,
        population,
        matching,
        catalog,
        interpretations={v.description.id: v.interpretations for v in source.variables},
        execution_input=execution,
        observation_details=details,
        source_references={v.description.id: v.source_reference for v in source.variables},
    )
    return (
        AnalysisWideReader(header, table, list(header.measurements.values()), catalog),
        spec,
        execution,
    )


def test_selection_before_common_sample_and_numeric_freeze(tmp_path):
    from grammosaic.modeling.methods import additive_service as service

    reader, spec, execution = restricted_reader(included_codes=["first", "second"])
    excluded = [r for r in reader.table.rows if r["X1__status"] == "outside_category_selection"]
    assert len(excluded) == 1
    assert excluded[0]["X1"] is None
    assert json.loads(excluded[0]["X1__raw_code"]) == "third"
    assert excluded[0]["X1__source_status"] == "usable"
    assert excluded[0]["X1__semantic"] == "substantive"
    from grammosaic.data.samples.value_availability import review_value_availability

    review = review_value_availability(reader)
    assert sum(p.contribution_eligible is False for p in review.pairs) == 1
    facts = collect_support(reader, rebind(spec, reader))
    assert facts["counts"].languages == 8
    assert facts["counts"].contributions == 15
    assert facts["counts"].weight_sum == 8
    assert sum(r["weight"] == 1 for r in facts["rows"]) == 1
    assert sum(r["weight"] == 0.5 for r in facts["rows"]) == 14
    types = tmp_path / "types.ini"
    types.write_text("synthetic classification, not research evidence")
    n = len(facts["rows"])
    service._freeze_files(
        tmp_path,
        reader,
        facts,
        dict(
            shape=[n, 1], entries=[(i, 0, 1.0) for i in range(n)], method="synthetic_not_research"
        ),
        {},
        types,
    )
    assert len(json.loads((tmp_path / "contributions.json").read_text())) == 15
    write_analysis_wide(reader.header, reader.table, tmp_path / "wide")
    execution.materials[1].included_codes = []
    header, table, _ = read_analysis_wide(
        tmp_path / "wide", expected_preparation_id=reader.header.id
    )
    assert header.execution_input.materials[1].included_codes == ["first", "second"]
    assert table == reader.table


def test_empty_selection_and_selected_y():
    reader, spec, _ = restricted_reader(included_codes=[])
    assert all(r["X1__status"] == "outside_category_selection" for r in reader.table.rows)
    reader, spec, _ = restricted_reader(included_codes=["first", "second"], y_codes=["zero"])
    assert reader.header.language_count == 4
    assert {r["Y"] for r in reader.table.rows} == {"zero"}


def test_unselected_mapping_still_blocks_unrestricted_data():
    reader, spec, _ = restricted_reader(included_codes=None)
    from grammosaic.modeling.methods.relationship_sources import SupportFailure

    with pytest.raises(SupportFailure):
        collect_support(reader, rebind(spec, reader))


def test_category_selection_cannot_resolve_duplicate_y_observations():
    from grammosaic.data.samples.value_availability import review_value_availability

    reader, _, _ = restricted_reader(
        included_codes=["first", "second"], y_codes=["zero", "one"], duplicate_y=True
    )
    assert reader.header.multiple_observations["Y"]
    review = review_value_availability(reader)
    ambiguous = set(reader.header.multiple_observations["Y"])
    pairs = [pair for pair in review.pairs if pair.language_id in ambiguous]
    assert pairs
    assert all(pair.cells["Y"].status == "multiple_original_observations" for pair in pairs)
    assert all(pair.cells["Y"].usable is None for pair in pairs)
    assert all(pair.contribution_eligible is not True for pair in pairs)


def test_source_preparation_carries_exact_adoption(derived_preparation, sources, tmp_path):
    from grammosaic.data.samples.analysis_wide import prepare_analysis_wide
    from tests.fixtures.data.measurement_readings import selected_readings

    assets, _, catalog = derived_preparation
    catalog.header["source_table_content_ids"] = {
        "glottolog": {"languoids": "synthetic-classification"}
    }
    ids = ["grambank:Y1", "dplace:Xcat"]
    root, _ = sources
    actual = selected_readings(root, ids)
    actual["execution_input"].materials[1].included_codes = ["cat-0", "cat-1"]
    header, table = prepare_analysis_wide(
        root,
        ids,
        response_variable_id=ids[0],
        society_collection_id="sample",
        catalog=catalog,
        read_assets=assets,
        **actual,
    )
    reader = AnalysisWideReader(header, table, list(header.measurements.values()), catalog)
    excluded = [
        r for r in reader.table.rows if r[ids[1] + "__status"] == "outside_category_selection"
    ]
    assert {r["society_id"] for r in excluded} == {"s2", "s5"}
    assert all(json.loads(r[ids[1] + "__raw_code"]) == "cat-2" for r in excluded)
    assert all(r[ids[1] + "__semantic"] == "substantive" for r in excluded)

    _, _, specification, _ = fixture(["nominal"])
    specification.society_collection_id = "sample"
    specification.y_id = ids[0]
    specification.y_codes = {"Y1-0": 0, "Y1-1": 1}
    specification.terms[0].variable_id = ids[1]
    for level, code in zip(specification.terms[0].levels, ["cat-0", "cat-1"], strict=True):
        level.code_id = code
        level.label = "category " + code[-1]
    facts = collect_support(reader, rebind(specification, reader))
    assert facts["counts"].contributions == 3
    assert facts["counts"].weight_sum == 3
    from grammosaic.modeling.methods import additive_service as service

    types = tmp_path / "actual-types.ini"
    types.write_text("synthetic classification, not research evidence")
    n = len(facts["rows"])
    service._freeze_files(
        tmp_path,
        reader,
        facts,
        dict(
            shape=[n, 1], entries=[(i, 0, 1.0) for i in range(n)], method="synthetic_not_research"
        ),
        {},
        types,
    )
    assert len(json.loads((tmp_path / "contributions.json").read_text())) == 3
