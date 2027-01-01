"""An extra opinion is a scoped reading, not a second study or a regular code run."""

import json

import pytest
from sqlalchemy import select

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.platform.model_requests import ModelResponseError
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import clients as clients
from tests.fixtures.assistant.independent_review import OUTCOME, SCRIPT, review_events, run_review
from tests.fixtures.assistant.independent_review import lab as lab


def test_review_calculation_has_one_copy_and_no_formal_side_effects(lab, action_lab):
    lab.bind("trial")
    lab.args["allow_calculation"] = True
    result = run_review(lab, SCRIPT, OUTCOME)
    assert result.status == "ok", result.error
    record = result.data["value"]
    assert record["assessment"] == OUTCOME
    assert record["calculation"]["stdout"] == "2\n"
    assert record["calculation"]["status"] == "succeeded"
    assert record["sources"][0]["original_ref"] == lab.args["sources"][0]["result_ref"]
    starts = review_events(lab, "model_started")
    assert len(starts) == len(lab.requests) == len(lab.closed) == 2
    assert [r["call_id"] for r in starts] == record["model_calls"]
    assert {r["review_id"] for r in starts} == {record["review_id"]}
    assert [r["review_step"] for r in starts] == ["initial", "after_calculation"]
    for request in lab.requests:
        body = json.dumps(request["input"], ensure_ascii=False)
        assert "原任务" not in body and "private.csv" not in body
        assert "result:" not in body and "S1.csv" in body
    assert "stdout" in json.dumps(lab.requests[1]["input"])
    response = action_lab.a.get(f"{action_lab.root}/tasks/{lab.ctx.task_id}/events")
    assert response.status_code == 200
    events = response.json()
    review = [r["data"] for r in events if r["data"].get("tool") == "research.review"]
    assert review[0]["arguments"] == {"mode": "independent", "allow_calculation": True}
    assert review[-1]["calculation_status"] == "succeeded"
    assert "Are both values identical?" not in response.text
    assert [r["data"]["review_step"] for r in events if r["kind"] == "model_started"] == [
        "initial", "after_calculation"
    ]
    with lab.host.service.database.session() as session:
        assert session.scalar(select(CodeRunRow.id)) is None
    assert run_review(lab).error.code == "conflict"
    assert len(lab.requests) == 2


def test_read_only_challenge_and_injected_code(lab):
    lab.bind("read")
    lab.args.update(mode="challenge", argument="Each row is positive.")
    with pytest.raises(ToolFailure) as error:
        run_review(lab, args={**lab.args, "allow_calculation": True})
    assert error.value.code == "invalid_authorization"
    assert not lab.requests
    result = run_review(lab, SCRIPT)
    assert result.error.code == "service_unavailable"
    assert len(lab.requests) == len(lab.closed) == 1
    assert lab.args["argument"] in json.dumps(lab.requests[0]["input"])
    assert "_Calculation" not in json.dumps(lab.requests[0]["schema"])


def test_unknown_outcome_is_charged_as_unknown_and_not_replayed(lab):
    lab.bind("read")
    error = ModelResponseError("Lost response", code="provider_connection")
    assert run_review(lab, error).error.code == "service_unavailable"
    assert run_review(lab).error.code == "conflict"
    assert len(lab.requests) == 1
    assert review_events(lab, "model_failed")[0]["metrics"]["codex_usage_incomplete"]


def test_no_commission_after_background_transition_or_inactive_generation(lab):
    lab.host.row["background_delivery"] = True
    lab.host.research_delegation = True
    assert run_review(lab, OUTCOME).error.code == "invalid_authorization"
    lab.host.row["background_delivery"] = False
    lab.ctx.task_generation = 2
    assert run_review(lab, OUTCOME).error.code == "invalid_authorization"
    assert not lab.requests
