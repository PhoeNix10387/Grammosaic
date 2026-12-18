from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.sample_coverage import CoverageChoice, coverage_figure


def test_coverage_keeps_units_scopes_and_recommendation_when_a_page_is_read_twice():
    columns = [
        dict(
            column_id=id_,
            variable_id=measure,
            column_name=name,
            included_codes=None,
            scope={"kind": side},
            adoption={"id": id_, "digest": "a" * 64},
            source_measurement={"id": measure, "sha256": "b" * 64},
        )
        for id_, measure, name, side in [
            ("m1", "lang:y", "Outcome", "language"),
            ("m2", "dplace:x", "Predictor", "society"),
        ]
    ]
    value = {
        "variables": columns,
        "read_assets_id": "release",
        "descriptive": {
            "basis": "language_equal_paired",
            "matching": {"society_collection_id": "collection", "language_source": "wals"},
            "sample_variables": ["lang:y", "dplace:x"],
            "sample_column_ids": ["m1", "m2"],
            "language_count": 2,
            "society_count": 3,
            "contribution_count": 4,
            "candidate_units": 37,
            "pair_coverage": {"pairs": 6},
        },
    }
    reads = {
        r: {
            "research_id": "study",
            "tool": "exploration.read",
            "status": "ok",
            "data": {"value": deepcopy(value)},
        }
        for r in ["a", "b", "c"]
    }
    reads["c"]["data"]["value"]["variables"][0]["scope"]["family_roots"] = ["subset"]
    reads["c"]["data"]["value"]["descriptive"].pop("pair_coverage")
    choice = CoverageChoice(
        result_refs=["a", "b", "c"], recommended_ref="b", caption="Read these together."
    )
    figure = coverage_figure(choice, reads.get, "study")
    assert figure.recommended_ref == "a"
    assert [r.result_ref for r in figure.rows] == ["a", "c"]
    assert [r.actual_pairs for r in figure.rows] == [6, None]
    assert (figure.rows[0].languages, figure.rows[0].societies, figure.rows[0].contributions) == (
        2,
        3,
        4,
    )
    assert figure.rows[1].query.input_materials[0].scope.family_roots == ["subset"]
    with pytest.raises(ValueError):
        coverage_figure(choice, reads.get, "another study")
