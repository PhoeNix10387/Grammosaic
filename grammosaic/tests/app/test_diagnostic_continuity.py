"""Saved diagnostic positions retain original filters and identities without calculations."""

from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.modeling.additive_saved import saved as saved  # noqa: F401
from tests.fixtures.relationships import owned as owned  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def test_prediction_and_comparison_positions_bind_original_result(owned):
    o = owned
    root = f"/api/researches/{o.research['id']}"
    focus = {
        "analysis_contract": o.plan["specification"]["version"],
        "analysis_plan": o.plan["id"],
        "analysis_revision": 1,
        "analysis_input_job": "input-job",
        "analysis_input_id": o.input_id,
        "analysis_result": "saved-result",
        "analysis_content_result_id": o.result_id,
    }
    position = {
        "kind": "diagnostic",
        "focus": focus,
        "request": {
            "kind": "predictive",
            "prediction_kind": "posterior",
            "input_job_id": "input-job",
            "input_id": o.input_id,
            "result_handle": "saved-result",
            "content_result_id": o.result_id,
        },
    }

    def save(position):
        return o.a.put(
            root + "/continuity",
            json=op(
                expected_view_version=o.a.get(root).json()["view_version"],
                continuity={"reading": position},
            ),
        )

    response = save(position)
    assert response.status_code == 200, response.text
    position["request"]["group"] = {"dimension": "overall"}
    assert save(position).status_code == 409  # Absent checks have no selectable real group.
    position["request"]["input_id"] = "other-input"
    assert save(position).status_code == 422
    comparison = {"kind": "relationship", "focus": focus, "mode": "result", "contrast_index": 0}
    response = save(comparison)
    assert response.status_code == 200, response.text
    assert response.json()["value"]["reading"]["contrast_index"] == 0
    comparison["contrast_index"] = 999
    assert save(comparison).status_code == 409
