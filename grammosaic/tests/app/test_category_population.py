"""Category inclusion keeps source facts, original populations and counting units."""

from types import SimpleNamespace

from grammosaic.data.exploration import explore_data
from grammosaic.data.exploration.descriptive import describe
from grammosaic.data.exploration.sampling import reason, select_sample
from grammosaic.data.exploration.selection import apply_category_selection, selection_counts
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.data.material_columns import _columns
from tests.fixtures.data.preparation import sources as sources


def test_parallel_category_reads_preserve_source_and_empty_selection(exploration):
    columns, originals, query = _columns(exploration)
    rows = [r for r in originals if r.column_id == columns[0].column_id]
    restricted = apply_category_selection(rows, [])
    restricted = [r.model_copy(update={"column_id": columns[1].column_id}) for r in restricted]
    summary = describe(columns, rows + restricted, query, None)
    assert [d.valid_units for d in summary.variables] == [1, 0]
    assert summary.variables[1].exclusion_reasons["outside_category_selection"] == 1
    assert summary.candidate_units == 5
    assert summary.common_units == 0
    assert selection_counts(restricted) == {
        "selected_units": 0,
        "excluded_by_selection_units": 1,
        "excluded_code_counts": [{"code": "Y1-0", "count": 1}],
    }
    for before, after in zip(rows, restricted, strict=True):
        assert before.model_dump(exclude={"column_id", "selection_eligible"}) == after.model_dump(
            exclude={"column_id", "selection_eligible"}
        )
        assert before.selection_eligible
    unlimited = apply_category_selection(rows, None)
    assert all(r.selection_eligible for r in unlimited)
    assert selection_counts(unlimited)["selected_units"] == 1
    cells = [cell for row in summary.grouped_coverage[0].rows for cell in row.cells]
    assert (
        sum(c.excluded_by_selection_count for c in cells if c.column_id == columns[1].column_id)
        == 1
    )


def test_unavailable_duplicates_and_saved_scope_take_priority(exploration):
    columns, rows, query = _columns(exploration)
    rows = apply_category_selection(rows, ["Y1-0"])
    repeated = [r for r in rows if r.column_id == columns[0].column_id and r.object_id == "l4"]
    assert len(repeated) == 2
    assert [r.selection_eligible for r in repeated] == [True, False]
    assert reason(repeated) == "multiple_observations"
    missing = next(r for r in rows if r.object_id == "l2")
    assert reason([missing]) == missing.status
    columns[1] = columns[1].model_copy(update={"scope_object_keys": []})
    summary = describe(
        columns, [r for r in rows if r.column_id == columns[0].column_id], query, None
    )
    assert any(
        p.reasons.get(columns[1].column_id) == "outside_material_scope"
        for p in summary.missing_patterns
    )


def test_category_selection_reweights_retained_fixed_society_contributions(exploration):
    population = explore_data(*exploration, {"variables": ["grambank:Y1", "dplace:X1"]})
    assets = exploration[0]
    binding, matching = assets.matching_profile("grambank", "sample")
    language = next(o.object_key for o in population.observations if o.object_id == "l1")
    fixed = SimpleNamespace(
        check=assets.check,
        manifest=assets.manifest,
        metadata=assets.metadata,
        dependency_digest=assets.dependency_digest,
        matching_profile=lambda *_: (
            binding,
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
        o.model_copy(
            update={"unit_usable": True, "status": "usable", "value": 30.0, "raw_code": "exclude"}
        )
        if o.variable_id == "dplace:X1" and o.object_id == "s2"
        else o.model_copy(update={"raw_code": "retain"})
        for o in population.observations
    ]
    ids = [v.column_id for v in population.variables]
    baseline = select_sample(population.variables, originals, ids, fixed)
    selected = [
        apply_category_selection([o], ["retain"])[0] if o.variable_id == "dplace:X1" else o
        for o in originals
    ]
    sample = select_sample(population.variables, selected, ids, fixed)
    assert baseline["counts"]["common_units"] == 2
    assert [p["weight"] for p in baseline["members"]] == [0.5, 0.5]
    assert sample["counts"]["candidate_units"] == baseline["counts"]["candidate_units"]
    assert sample["counts"]["common_units"] == 1
    assert sample["counts"]["total_weight"] == 1
    assert [p["weight"] for p in sample["members"]] == [1]
    assert any(
        s["reasons"].get("dplace:X1") == "outside_category_selection"
        for s in sample["sample_sites"]
    )


def test_category_codes_retain_json_type_identity(exploration):
    columns, rows, _ = _columns(exploration)
    original = next(r for r in rows if r.unit_usable)
    numeric = original.model_copy(update={"raw_code": 1, "value": "1"})
    assert not apply_category_selection([numeric], ["1"])[0].selection_eligible
    assert apply_category_selection([numeric], [1])[0].selection_eligible


def test_shared_source_read_is_cached_before_independent_material_selection(
    exploration, monkeypatch
):
    from grammosaic.data.measurements.store import content_reference
    from grammosaic.research import material_description

    population = explore_data(*exploration, {"variables": ["grambank:Y1"]})
    variable = population.variables[0]
    reading = SimpleNamespace(
        measurement=variable.measurement,
        measurement_ref=content_reference(variable.measurement),
        interpretation_refs=[],
        interpretations=[],
    )
    materials = [
        {
            "id": f"material:{i}",
            "name": f"Reading {i}",
            "measurement": {
                "id": reading.measurement_ref.id,
                "sha256": reading.measurement_ref.digest,
            },
            "adoption": {"id": f"material:{i}", "digest": "a" * 64},
            "scope": {"kind": "language"},
            "included_codes": codes,
        }
        for i, codes in enumerate((None, []))
    ]
    calls = []

    def source_read(*args, **kwargs):
        calls.append(kwargs)
        return population

    monkeypatch.setattr(material_description, "read_observations", source_read)
    request = SimpleNamespace(
        variables=[m["id"] for m in materials],
        sample_variables=None,
        society_collection_id=None,
        matching_language_source=None,
        offset=0,
        limit=100,
    )
    result = material_description.read_material_population(
        None, None, request, [(m, reading) for m in materials], {}
    )
    assert len(calls) == 1
    assert [v.selected_units for v in result.variables] == [1, 0]
    assert [v.excluded_by_selection_units for v in result.variables] == [0, 1]
    assert result.variables[0].coverage == result.variables[1].coverage == variable.coverage
    assert result.variables[0].source_code_counts == result.variables[1].source_code_counts
    assert all(r.selection_eligible for r in population.observations)
    assert [v.included_codes for v in result.variables] == [None, []]


def test_saved_figures_keep_category_exclusions_distinct(exploration):
    from xml.etree import ElementTree as ET

    from grammosaic.research.visual_style import PLOT
    from grammosaic.research.visualization_figures import _coverage_rows, render_visualization_svg
    from tests.fixtures.visualization_figures import value as visualization_fixture

    # Use the same synthetic saved-view constructor as the existing SVG tests.
    view = visualization_fixture.__wrapped__(exploration)
    material = next(m for m in view.materials if m.measurement.id == "grambank:Y1")
    rows = [
        row.model_copy(update={"selection_eligible": False})
        if row.variable_id == material.measurement.id
        else row
        for row in view.data.observations
    ]
    changed = view.model_copy(
        update={
            "color_variable_id": material.id,
            "data": view.data.model_copy(update={"observations": rows}),
        }
    )
    root = ET.fromstring(render_visualization_svg(changed, "map"))
    svg = "{http://www.w3.org/2000/svg}"
    excluded = [
        g
        for g in root.iter(svg + "g")
        if g.get("data-map-point") and "未纳入本次比较" in g.find(svg + "title").text
    ]
    assert excluded
    assert all(g.find(svg + "circle").get("stroke") == PLOT["axis"] for g in excluded)
    dimension = view.data.descriptive.grouped_coverage[0]
    example = dimension.rows[0]
    rows = [
        example.model_copy(
            update={
                "key": str(i),
                "cells": [
                    cell.model_copy(update={"excluded_by_selection_count": 2})
                    for cell in example.cells
                ],
            }
        )
        for i in range(14)
    ]
    summary = _coverage_rows(dimension.model_copy(update={"rows": rows}))[-1]
    assert all(cell["excluded_by_selection_count"] == 4 for cell in summary["cells"])
