"""Plan overviews retain names and expose an exact editable record on demand."""

from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.tool_feedback import compact


@pytest.mark.parametrize("tool", ["workspace.plan.read", "workspace.plan.save"])
def test_plan_model_view_preserves_choices_and_defers_exact_definition(tool):
    result = {
        "tool": tool,
        "status": "ok",
        "result_ref": "original",
        "data": {
            "value": {
                "id": "plan",
                "title": "Saved plan",
                "version": 4,
                "question": "Question",
                "analysis_plan_id": None,
                "choice_reasons": [],
                "scope": {"family_roots": ["family"]},
                "variables": [
                    {
                        "id": "material",
                        "measurement": {"id": "source", "sha256": "identity"},
                        "scope": {"kind": "society"},
                    }
                ],
                "definition": {
                    "family_decomposition": {
                        "focal_variable_id": "source",
                        "between_prior": {"pairwise_log_odds_sd": 0.8},
                    },
                    "family_heterogeneity": {
                        "focal_variable_id": "source",
                        "intercept_prior": {"sigma": 1, "probability": 0.05},
                        "coefficient_prior": {"sigma": 1, "probability": 0.05},
                    },
                    "intercept_prior": {"mean": -0.5, "sd": 0.8},
                    "terms": [],
                    "parameters": {"phylogeny": None, "spatial": None},
                },
            },
            "reading": {
                "method_readiness": {"complete": True, "issues": []},
                "objective": {
                    "kind": "association",
                    "focus_variable_ids": ["source"],
                    "detail": "Original comparison",
                },
                "variables": [
                    {
                        "id": "source",
                        "material_id": "material",
                        "name": "Source name",
                        "role": "x",
                        "representation": {
                            "kind": "nominal",
                            "representation_reason": "Adopted categories",
                        },
                        "prior_saved": True,
                        "categories": [
                            {"code_id": "raw-1", "label": "Adopted category", "event": None}
                        ],
                    }
                ],
                "preparation": {"id": "prepared", "status": "ready", "error": None},
                "method": {
                    "intercept_prior_saved": True,
                    "saved_parameter_fields": ["phylo_sigma"],
                },
                "planned_outputs": {"interpretation_scale": "probability", "ess": True},
            },
            "method": {
                "values_source": "saved_definition",
                "parameters": {"phylo_sigma": {"value": 2}},
            },
            "method_readiness": {"complete": True, "issues": []},
            "analysis": {"id": "original-analysis", "workspace_plan_ids": ["plan"]},
        },
    }
    original = deepcopy(result)
    view = compact(result)
    assert view["data"]["analysis"] == result["data"]["analysis"]
    overview = view["data"]["value"]
    assert (
        overview["model"]["family_heterogeneity"]
        == result["data"]["value"]["definition"]["family_heterogeneity"]
    )
    assert overview["model"] == result["data"]["value"]["definition"]
    assert overview["model"]["parameters"]["spatial"] is None
    assert overview["title"] == "Saved plan"
    assert overview["variables"] == [
        {
            "id": "source",
            "material_id": "material",
            "measurement": {"id": "source", "sha256": "identity"},
            "scope": {"kind": "society"},
            "name": "Source name",
            "role": "x",
            "categories": [{"label": "Adopted category", "event": None}],
        }
    ]
    assert overview["preparation"]["status"] == "ready"
    assert "definition" not in overview
    assert "method" not in view["data"]
    assert view["data"]["method_readiness"] == result["data"]["method_readiness"]
    assert overview["read"]["method"]["arguments"] == {"plan_id": "plan", "part": "method"}
    assert view["expand"] == {
        "tool": "evidence.result",
        "arguments": {"result_ref": "original#/data/value"},
    }
    if tool == "workspace.plan.read":
        result["input"] = {"part": "method"}
        method_view = compact(result)
        assert method_view["data"]["method"] == result["data"]["method"]
        assert "value" not in method_view["data"]
        result["input"] = {"part": "definition"}
        assert compact(result)["data"]["value"] == original["data"]["value"]
        result.pop("input")
    assert result == original
    # A subsequent save must expose its actual state, including custom priors,
    # so an assistant can explain the same change that the workbench displays.
    result["data"]["value"]["definition"]["parameters"]["spatial"] = {
        "range_km": 750,
        "range_probability": 0.2,
        "sigma": 0.7,
        "sigma_probability": 0.03,
    }
    result["data"]["value"]["definition"]["intercept_prior"] = {"mean": 1, "sd": 0.4}
    changed = compact(result)["data"]["value"]["model"]
    assert changed == result["data"]["value"]["definition"]
    assert changed["parameters"]["spatial"]["range_km"] == 750


@pytest.mark.parametrize("tool", ["workspace.plan.read", "workspace.plan.save"])
def test_plan_error_is_the_original_feedback(tool):
    result = {
        "tool": tool,
        "status": "error",
        "data": None,
        "error": {"code": "invalid_input", "message": "Original reason"},
    }
    assert compact(result) is result
