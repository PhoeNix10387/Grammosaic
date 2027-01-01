"""Only explicitly requested review contracts can reach the foreground review host."""

import pytest
from pydantic import ValidationError

from grammosaic.assistant.tools.dispatcher import REUSABLE_READS
from grammosaic.assistant.tools.handlers.review import ReviewRequest
from grammosaic.assistant.tools.native_bindings import direct_readers, opening_tools
from grammosaic.assistant.tools.registry import capability_navigation
from grammosaic.assistant.tools.types import (
    background_operation,
    background_reader,
    operation_effects,
)
from grammosaic.assistant.workflows.independent_calls import _group
from grammosaic.assistant.workflows.runner import Decision
from tests.fixtures.assistant.advice import driver
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools

REQUEST = {
    "mode": "independent",
    "question": "Which observations are shared?",
    "sources": [{"result_ref": "result:original"}],
}


@pytest.mark.parametrize("change", [
    {"mode": "challenge"}, {"mode": "challenge", "argument": " "},
    {"argument": ""}, {"argument": "A and B use the same records."},
    {"question": " "}, {"sources": []}, {"allow_calculation": 1},
    {"sources": [{"result_ref": "E1", "whole_file": "false"}]},
    {"sources": [{"result_ref": "E1", "path": "/work/full.csv"}]},
    {"task_id": "another"}, {"request_scope": {"mode": "research"}},
    {"owner": "other"}, {"calculation": {"script": "print(1)"}},
])
def test_review_request_rejects_invalid_modes_and_host_fields(change):
    with pytest.raises(ValidationError):
        ReviewRequest.model_validate(REQUEST | change)


def test_only_the_host_can_provide_a_review(tools):
    ctx = begin(tools)
    receipt = tools.call(ctx, "research.review", REQUEST)
    assert receipt.status == "error" and receipt.error.code == "service_unavailable"

    def review(context, args):
        assert context is ctx and isinstance(args, ReviewRequest)
        assert not args.allow_calculation and args.conditions == "" and args.argument is None
        assert not args.sources[0].whole_file
        return {"support": []}

    tools.independent_review = review
    receipt = tools.call(ctx, "research.review", REQUEST)
    assert receipt.status == "ok" and receipt.data == {"value": {"support": []}}


def test_review_is_discovered_separately_and_expires_with_the_stage():
    agent = driver()
    permitted = agent.permitted_routes()
    menu = capability_navigation(agent.tools.tools, permitted)
    group = next(d for d in menu["domains"] if d["name"] == "collaboration")
    assert "independent review" in group["groups"]
    assert "research.review" not in opening_tools(permitted, [{"kind": "upload"}])
    assert not direct_readers(permitted, {"read": {"tool": "research.review", "arguments": {}}})
    assert "research__review" not in agent.native_surface()[2]
    opened = agent.apply(Decision(step={
        "kind": "tools", "names": ["discover:independent review"],
    }))
    assert opened["opened_tools"] == ["research.review"]
    assert "research__review" in agent.native_surface()[2]
    assert not agent.ctx.trace
    agent.close_stage_contracts()
    assert "research__review" not in agent.native_surface()[2]


def test_review_requires_separate_calculation_authority_and_never_runs_in_background():
    agent = driver()
    tool = agent.tools.tools["research.review"]
    assert tool.effect == "read"
    assert not operation_effects(tool, REQUEST)
    assert operation_effects(tool, REQUEST | {"allow_calculation": True}) == {"compute"}
    assert not background_reader(tool)
    assert not background_operation(tool, REQUEST)
    agent.requirements.background_delivery = True
    assert tool.name not in agent.permitted_routes()
    with pytest.raises(ValueError, match="outside host task scope"):
        agent.apply(Decision(step={"kind": "tools", "names": ["research__review"]}))


def test_review_never_joins_a_parallel_batch_or_automatic_read_reuse():
    agent = driver()
    agent.open_tools(["research.review", "variables.read"], discovery=True)
    assert "research.review" not in REUSABLE_READS
    review = Decision(step={"kind": "tool", "name": "research.review", "arguments": REQUEST})
    source = Decision(step={
        "kind": "tool", "name": "variables.read", "arguments": {"ids": ["A"]},
    })
    calls = [(source, "read"), (review, "review")]
    for item, _ in calls:
        agent.call_arguments(item.step)
    for batch in (calls, calls[::-1]):
        assert not _group(agent, batch, 0, 2)
        assert agent.independent_read_end(
            batch, 0, "error", "invalid_reference", batch[0][0].step.name,
        ) == 1


@pytest.mark.parametrize("hosted", [False, True])
def test_review_contract_tracks_computation_permission(hosted):
    agent = driver()
    agent.open_tools(["research.review"], discovery=True)

    def schema():
        functions = agent.native_surface(hosted=hosted)[0]
        return next(f["parameters"] for f in functions if f["name"] == "research__review")

    parameters = schema()
    assert set(parameters["properties"]) == {
        "mode", "question", "conditions", "argument", "sources", "allow_calculation",
    }
    assert set(parameters["$defs"]["ReviewSource"]["properties"]) == {"result_ref", "whole_file"}
    agent.operation_limits = {"compute"}
    limited = schema()
    assert "allow_calculation" not in limited["properties"]
    assert "allow_calculation" not in limited["required"]
    assert "allow_calculation" in parameters["properties"]


def test_review_resolves_selected_rows_without_interpreting_prose_as_handles():
    agent = driver()
    agent.open_tools(["research.review"], discovery=True)
    original = agent.ctx.results["result:original"]
    original["data"]["value"]["selection"] = {
        "columns": ["code"], "rows": [["X"], ["Y"]], "row_indices": [8, 13],
    }
    shown = agent.handles.encode_receipt(original)
    alias = shown["result_ref"]
    pointer = "#/data/value/selection/rows/"
    row = alias + ".row9"
    step = {"kind": "tool", "name": "research.review", "arguments": {
        "mode": "challenge", "question": REQUEST["question"], "argument": row,
        "conditions": alias,
        "sources": [{"result_ref": row}, {"result_ref": alias + pointer + "1"}],
    }}
    decision = Decision.model_validate(agent.handles.decode_inputs({"step": step}))
    args = agent.call_arguments(decision.step)
    assert args["argument"] == row and args["conditions"] == alias
    assert args["sources"] == [
        {"result_ref": "result:original" + pointer + str(i)} for i in range(2)
    ]
