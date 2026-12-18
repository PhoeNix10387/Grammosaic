"""A numerical citation narrows the location, never the scientific meaning."""

from grammosaic.app.report_narrative import report_evidence
from grammosaic.research.quantity_readings import cited_quantities, quantity_text


def test_predictions_retain_two_populations_and_curve_is_not_a_scalar():
    selection = {
        "columns": ["x", "estimate", "fit", "average", "low", "high"],
        "rows": [["A", "0.2", "240", "118", "0.1", "0.34"]],
        "row_indices": [7],
    }
    source = {"run_id": "original", "artifact_name": "prediction.csv"}
    mark = {
        "id": "left",
        "label": "预测概率",
        "sources": [
            {
                "reference": {**source, "row_indices": [7]},
                "selection": selection,
            }
        ],
    }
    item = {
        "run_id": "figure",
        "name": "shown.view.json",
        "visual_selection": {
            "items": [mark],
            "source_sha256": "c" * 64,
            "encoding": {
                "source": source,
                "x": "x",
                "y": "estimate",
                "lower": "low",
                "upper": "high",
                "measure": {
                    "unit": "fraction",
                    "fit_count_column": "fit",
                    "average_count_column": "average",
                    "count_unit": "种语言",
                    "estimate": "后验中位数",
                    "interval": "credible",
                    "level": 0.9,
                },
            },
        },
    }
    artifact = {"tool": "code.artifact", "data": {"value": item}}
    pointer = "/data/value/visual_selection/items/0"
    (q,) = cited_quantities("ref#" + pointer, artifact, pointer)
    assert q.values == {
        "point": "0.2",
        "fit_count": "240",
        "average_count": "118",
        "lower": "0.1",
        "upper": "0.34",
    }
    assert q.context["original"]["row_indices"] == [7]
    assert q.context["target"]["selection_ids"] == ["left"]
    assert q.context["original"]["run_id"] == "original"
    assert q.context["target"]["id"] == "figure"
    note = quantity_text(q)
    assert "后验中位数" in note and "90% 可信区间" in note and "分母" not in note
    assert "240 种语言用于拟合" in note and "118 种语言用于计算平均值" in note
    assert report_evidence("ref#" + pointer, artifact, mark).quantities == [q]
    selection["row_indices"].append(9)
    selection["rows"].append(["B", "0.3", "240", "118", "0.2", "0.42"])
    mark["sources"][0]["reference"]["row_indices"].append(9)
    assert not cited_quantities("ref", artifact, pointer)


def test_free_table_uses_original_row_and_never_invents_units_or_scope():
    value = {
        "run_id": "r",
        "name": "raw.csv",
        "sha256": "1" * 64,
        "selection": {
            "columns": ["quantity", "total"],
            "rows": [["42.500", "700"]],
            "row_indices": [29],
        },
    }
    artifact = {"tool": "code.artifact", "data": {"value": value}}
    assert not cited_quantities("r", artifact, "")
    (reading,) = cited_quantities("r", artifact, "/data/value/selection/rows/0/0")
    assert reading.values == {"value": "42.500"}
    assert reading.context["target"]["row_indices"] == [29]
    assert reading.context["target"]["column"] == "quantity"
    assert reading.context["sha256"] == "1" * 64
    assert reading.semantics == {"label": "quantity", "fields": {"value": "quantity"}}
    assert "700" not in quantity_text(reading)


def test_result_basis_survives_escaped_field_citation_without_point_from_other_item():
    path = "/data/value/results/items/0/values/value~1~0"
    item = {
        "record_target": {
            "kind": "code",
            "id": "r",
            "artifact_name": "study.science.json",
            "pointer": "/items/8",
        },
        "kind": "estimate",
        "values": {"value/~": 1, "numerator": 6, "denominator": 6, "other": 44},
        "unit": "fraction",
        "scope": "六种语言",
    }
    receipt = {"tool": "code.artifact", "data": {"value": {"results": {"items": [item]}}}}
    (q,) = cited_quantities("r", receipt, path)
    assert q.values == {"value/~": 1}
    assert q.context["basis"] == {"numerator": 6, "denominator": 6}
    saved = {
        "tool": "research.record.read",
        "data": {"value": {"quantity_readings": [q.model_dump()]}},
    }
    (again,) = cited_quantities("reply", saved, "/data/value/quantity_readings/0/values/value~1~0")
    assert q == again
