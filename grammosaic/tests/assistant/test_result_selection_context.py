"""A selection and its cited numbers stay on the frozen fit when the screen changes."""

from copy import deepcopy
from itertools import permutations
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.actions import read_discussion
from grammosaic.assistant.tasks.object_readings import object_readings
from grammosaic.assistant.tools.types import Invocation
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.errors import ConflictError
from grammosaic.modeling.methods.result_semantics import result_quantity_semantics
from grammosaic.research.objects import ResultDiscussion
from grammosaic.research.quantity_readings import cited_quantities


def test_directed_matrix_selection_is_sufficient_and_keeps_exact_detail_addresses():
    levels = dict(a="Alpha", b="Beta", c="Gamma", d="Delta")

    def posterior(v):
        return dict(median=v, mean=v, sd=0.01, q025=v - 0.02, q975=v + 0.02)

    probabilities = {key: (i + 1) / 10 for i, key in enumerate(levels)}
    diffs = [
        dict(
            variable_id="x",
            from_code_id=a,
            to_code_id=b,
            posterior=posterior(probabilities[b] - probabilities[a]),
        )
        for a, b in permutations(levels, 2)
    ]
    endpoints = [
        dict(
            variable_id="x",
            code_id=key,
            posterior=posterior(v),
            observation_support={"total": {"languages": 3}},
        )
        for key, v in probabilities.items()
    ]
    value = {
        "result_id": "content",
        "quantity_semantics": result_quantity_semantics(),
        "input": {
            "input_id": "input",
            "sample": {"languages": 8, "contributions": 10},
            "outcome": {"variable_id": "y", "name": "Possession", "event": {"label": "present"}},
            "terms": [
                {
                    "variable_id": "x",
                    "levels": [{"code_id": k, "label": v} for k, v in levels.items()],
                }
            ],
            "measurements": [{"variable_id": "x", "name": "Hierarchy"}],
        },
        "category_probabilities": {
            "status": "complete",
            "result": {
                "input_id": "input",
                "result_id": "content",
                "categories": endpoints,
                "differences": diffs,
            },
        },
        "unrelated_reader": "extra data from other comparisons",
    }
    original = deepcopy(value)
    rel = Mock()
    rel.result.return_value = {
        "id": "result",
        "input_job_id": "job",
        "value": value,
        "plan": {
            "id": "p",
            "revision": 2,
            "specification": {"version": "wide-additive-binary-relationship-v3"},
        },
    }
    rel.measurement.return_value = {"variable": {"definition": "Meaning of the saved outcome."}}
    request = ResultDiscussion(
        kind="result",
        result_handle="result",
        input_id="input",
        content_result_id="content",
        category_difference_selection={
            "variable_id": "x",
            "cells": [
                {"from_code_id": "c", "to_code_id": "a"},
                {"from_code_id": "a", "to_code_id": "c"},
            ],
        },
    )
    service = SimpleNamespace(relationships=rel)
    snapshot = freeze_reference(service, "owner", "study", request)
    ctx = Invocation("owner", "study", {"evidence": None}, references=[snapshot])
    (artifact,) = read_discussion(None, ctx)
    assert artifact["data"]["binding"]["analysis_result"] == "result"
    assert "unrelated_reader" not in str(snapshot)
    selected = compact(artifact)["data"]["value"]["selection"]
    assert selected["predictor"]["label"] == "Hierarchy"
    assert {r["label"] for r in selected["predictor"]["levels"]} == {"Alpha", "Gamma"}
    assert len(selected["endpoints"]) == 2
    assert [row["posterior"]["median"] for row in selected["comparison"]["cells"]] == pytest.approx(
        [-0.2, 0.2]
    )
    for row in selected["endpoints"] + selected["comparison"]["cells"]:
        ref = row["evidence_ref"]
        assert resolve(ctx.results, ref)["posterior"] == row["posterior"]
        (q,) = cited_quantities(ref, artifact, ref.partition("#")[2])
        assert q.values == row["posterior"] and q.context["languages"] == 8
    assert selected["sample"]["contributions"] == 10
    assert selected["outcome_definition_read"]["arguments"] == {
        "input_job_id": "job",
        "variable_id": "y",
    }
    assert object_readings(service, ctx, {"kind": "result", "result_handle": "elsewhere"}) == []
    assert selected["frozen_input_read"] == {
        "tool": "analysis.input", "arguments": {"input_job_id": "job"}
    }
    rel.result.assert_called_once_with("owner", "study", "result", "input", "content")
    rel.measurement.assert_called_once()
    assert value == original
    bad = request.model_copy(update={"content_result_id": "other"})
    rel.result.side_effect = ConflictError("wrong original")
    with pytest.raises(ConflictError):
        freeze_reference(service, "owner", "study", bad)
