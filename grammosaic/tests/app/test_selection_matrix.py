"""Frozen cross-tabs retain their actual denominator and original link weights."""

import pytest

from grammosaic.app.research.discussions import capture_members
from grammosaic.assistant.workflows.sample_feedback import selected_exploration_reading
from grammosaic.data.exploration import explore_data
from grammosaic.errors import ConflictError
from grammosaic.research.evidence_readings import resolve
from grammosaic.research.objects import ExplorationReference
from grammosaic.research.visualizations import joint_sample_summary
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.data.exploration import with_pairs


def test_full_matrix_reading_locates_sent_columns_and_preserves_the_screen_condition():
    from types import SimpleNamespace

    from grammosaic.assistant.tasks.object_readings import object_readings
    from grammosaic.assistant.workflows.tool_feedback import compact

    screen = {
        "kind": "exploration",
        "query": {"variables": ["a", "b"]},
        "matrix_base": "column",
    }
    ctx = SimpleNamespace(references=[])
    (location,) = object_readings(None, ctx, screen)
    assert location["matrix_base"] == "column" and location["column_ids"] == ["a", "b"]
    assert location["full_table_read"]["arguments"]["query"] == screen["query"]
    sent = {
        **screen["query"],
        "member_list_ref": "list:fixed",
        "input_materials": [
            {"id": key, "name": name, "adoption": {"id": key, "digest": key * 64}}
            for key, name in (("a", "Order"), ("b", "Case"))
        ],
    }
    value = {"kind": "exploration", "request": screen, "read_query": sent}
    reading = compact(
        {
            "tool": "workspace.reference",
            "status": "ok",
            "result_ref": "result:" + "e" * 64,
            "data": {"value": value},
        }
    )["data"]
    assert reading["matrix_base"] == "column"
    assert reading["columns"]["b"] == "Case"
    assert reading["full_table_read"]["arguments"]["query"] == sent
    assert reading["original_read"]["arguments"]["result_ref"].endswith("#/data/value")


def test_matrix_selection_keeps_original_weights_and_reads_cells_on_demand(
    code_foundation, monkeypatch
):
    query = {"variables": ["grambank:Y1", "dplace:Xcat"], "society_collection_id": "sample"}

    def read():
        return explore_data(*code_foundation, query, full_population=True)

    keys = {r.object_id: r.object_key for r in read().observations}
    with_pairs(monkeypatch, code_foundation[0], keys["l1"], {keys["s1"], keys["s2"]})
    data = read()
    summary = data.descriptive
    summary.sample_ref = "original"
    index = next(i for i, s in enumerate(summary.sample_sites) if s.society_key == keys["s1"])
    point = next(p for p in summary.pair.points if p.society_key == keys["s1"])
    assert point.weight == 0.5
    for mode, base, shown in [
        (None, "joint", ["full"]),
        ("selected", "row", ["selected"]),
        ("compare", "column", ["selected", "remainder"]),
    ]:
        request = ExplorationReference(
            query=query,
            object_keys=[keys["l1"]],
            site_indices=[index],
            common_sample_ref="original",
            selection_mode=mode,
            matrix_base=base,
        )
        members = capture_members(data, request, sample=joint_sample_summary(summary))
        snapshot = {"request": request.model_dump(), "members": members.model_dump()}
        reading = selected_exploration_reading(snapshot, "r#/data/value/members")
        assert reading["matrix_base"] == base
        assert reading["matrix_scope"]["displayed"] == shown
        assert reading["matrix_scope"]["basis"] == "language_equal_paired"
        stats = reading["statistics"]
        if mode is None:
            cell = stats["full"]["matrix"]["selection_in_cell"]
            assert cell["weight_selected"] == 0.5
            assert cell["cell_weight"] >= cell["weight_selected"]
            assert cell["proportion"] == pytest.approx(
                cell["cell_weight"] / cell["denominator_weight"]
            )
        else:
            assert "selection_in_cell" not in stats["full"]["matrix"]
        assert stats["full"]["matrix"]["total_weight"] == summary.total_weight
        assert stats["full"]["matrix"]["table_read"]["arguments"] == {
            "sample_ref": "original",
            "view": "table",
            "column_ids": query["variables"],
            "weighting": "equal_language",
        }
        assert "table_read" not in stats["selected"]["matrix"]
        assert stats["selected"]["matrix"]["total_weight"] == 0.5
        if mode == "compare":
            assert stats["remainder"]["matrix"]["total_weight"] == summary.total_weight - 0.5
        for name in ("full", "selected", "remainder"):
            if name not in stats:
                continue
            matrix = stats[name]["matrix"]
            assert "cells" not in matrix and "row_totals" not in matrix
            for field in ("cells", "row_totals", "column_totals"):
                ref = matrix[field + "_read"]["arguments"]["result_ref"]
                assert (
                    resolve({"r": {"status": "ok", "data": {"value": snapshot}}}, ref)
                    == snapshot["members"]["statistics"][name]["matrix"][field]
                )
        assert members.statistics.full.matrix.cells == summary.pair.cells
        selected = members.statistics.selected.matrix
        assert selected.row_totals == {point.values["grambank:Y1"]: 0.5}
        assert selected.column_totals == {point.values["dplace:Xcat"]: 0.5}
        assert sum(c.weight for c in selected.cells) == 0.5


def test_matrix_requires_a_categorical_pair(code_foundation):
    query = {"variables": ["grambank:Y1", "dplace:X1"]}
    data = explore_data(*code_foundation, query, full_population=True)
    with pytest.raises(ConflictError, match="交叉表"):
        capture_members(
            data,
            ExplorationReference(
                query=query, object_keys=[data.observations[0].object_key], matrix_base="row"
            ),
        )


def test_supporting_observations_do_not_replace_the_displayed_pair(code_foundation, monkeypatch):
    from grammosaic.data.exploration.types import ObservationPopulation
    from grammosaic.research import material_description

    query = {
        "variables": ["grambank:Y1", "dplace:Xcat"],
        "sample_variables": ["grambank:Y1", "dplace:Xcat", "dplace:X1"],
        "society_collection_id": "sample",
    }
    displayed = explore_data(*code_foundation, query, full_population=True)
    expanded = explore_data(
        *code_foundation, dict(query, variables=query["sample_variables"]), full_population=True
    )
    population = ObservationPopulation(
        **expanded.model_dump(include=set(ObservationPopulation.model_fields) - {"query"}),
        query=displayed.query,
    )
    monkeypatch.setattr(
        material_description, "read_material_population", lambda *a, **k: population
    )
    data = material_description.describe_materials(
        *code_foundation,
        displayed.query,
        [],
        {},
        full_population=True,
        include_sample_observations=True,
    )
    assert data.descriptive.pair == displayed.descriptive.pair
    assert {r.column_id for r in data.observations} == set(query["sample_variables"])
    point = data.descriptive.pair.points[0]
    members = capture_members(
        data,
        ExplorationReference(
            query=query, object_keys=list(set(point.object_keys.values())), matrix_base="column"
        ),
    )
    assert members.statistics.full.matrix.column_ids == query["variables"]
    assert {r.column_id for r in members.observations} == set(query["sample_variables"])


def test_large_matrix_is_retrieved_from_saved_evidence():
    from grammosaic.assistant.workflows.tool_feedback import compact

    cells = [{"row": str(i), "column": "A", "weight": 1} for i in range(100)]
    receipt = {
        "tool": "exploration.read",
        "status": "ok",
        "result_ref": "r",
        "data": {"value": {"descriptive": {"pair": {"cells": cells}}}},
    }
    pair = compact(receipt)["data"]["value"]["descriptive"]["pair"]
    assert "cells" not in pair
    assert resolve({"r": receipt}, pair["cells_read"]["arguments"]["result_ref"]) == cells
