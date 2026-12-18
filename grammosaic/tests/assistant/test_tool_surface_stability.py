"""Native definitions describe capabilities; current objects live in tool feedback."""

import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from tests.fixtures.assistant.advice import driver
from tests.fixtures.assistant.native import response


def test_all_exposed_contracts_ignore_mutable_evidence_and_research_content():
    agent = driver()
    agent.requirements.allowed_tools = None
    before = deepcopy(agent.native_surface()[0])
    agent.ctx.research.update(
        materials=[{"id": "new-material"}],
        analyses=[{"id": "new-analysis"}],
        view={"active_analysis_id": "other-analysis"},
    )
    agent.ctx.results["result:new"] = {
        "status": "ok",
        "tool": "code.artifact",
        "result_ref": "result:new",
        "data": {"value": {"new_fact": 42}},
    }
    agent.handles.register(agent.ctx.results["result:new"])
    agent.ctx._discovery_batches = {"new-batch": {"numbers": {"variable": 1}}}
    agent.activate("analysis", "entry")
    after = agent.native_surface()[0]
    assert after[:-1] == before
    assert after[-1]["name"] == "publish_candidates"


def test_discovery_appends_without_rewriting_previously_exposed_functions():
    agent = driver()
    before = deepcopy(agent.native_surface()[0])
    names = {function["name"] for function in before}
    newly_opened = next(
        name
        for name in agent.requirements.discoverable_tools
        if name.replace(".", "__") not in names
    )
    agent.open_tools([newly_opened])
    after = agent.native_surface()[0]
    assert after[: len(before)] == before
    assert after[-1]["name"] == newly_opened.replace(".", "__")
    agent.open_tools([newly_opened])
    assert agent.native_surface()[0] == after
    with pytest.raises(ValueError, match="outside host task scope"):
        agent.open_tools(["invented.tool"])


def test_removed_permission_is_not_kept_to_preserve_a_cached_definition():
    agent = driver()
    agent.native_surface()
    agent.requirements.allowed_tools.remove("code.artifact")
    functions, _, dispatch = agent.native_surface()
    assert "code__artifact" not in dispatch
    assert not any(function["name"] == "code__artifact" for function in functions)


def test_unknown_action_outcome_still_hides_execution_functions():
    agent = driver()
    action = next(
        name for name, tool in agent.tools.tools.items() if tool.effect == "research_action"
    )
    agent.requirements.allowed_tools = [action]
    assert action.replace(".", "__") in agent.native_surface()[2]
    agent.ctx.unknown_operations.add("uncertain-operation")
    assert action.replace(".", "__") not in agent.native_surface()[2]


def test_new_normal_and_background_turns_share_controls_and_read_prefix():
    normal, background = driver(), driver()
    normal.requirements.allowed_tools = [
        "chart.save",
        "research.record.read",
        "workspace.read",
        "research.ask",
        "code.read",
        "research.memory",
    ]
    background.requirements.allowed_tools = [
        name
        for name in normal.requirements.allowed_tools
        if normal.tools.tools[name].effect == "read" or name == "research.ask"
    ]
    background.requirements.background_delivery = True
    normal_functions, _, normal_dispatch = normal.native_surface()
    background_functions, _, background_dispatch = background.native_surface()
    first_write = next(
        index
        for index, function in enumerate(normal_functions)
        if function["name"] == "chart__save"
    )
    common = normal_functions[:first_write]
    assert background_functions[: len(common)] == common
    common_names = {function["name"] for function in common}
    assert {
        "finish",
        "tools",
        "workspace__read",
        "research__record__read",
        "code__read",
        "research__memory",
    } <= common_names
    assert "skill" in common_names
    assert "search_variables" in normal_dispatch and "publish_candidates" not in normal_dispatch
    normal.ctx._discovery_batches = {"discovery-1": {"items": {}}}
    assert "publish_candidates" in normal.native_surface()[2]
    assert (
        not {"search_variables", "publish_candidates", "chart__save"} & background_dispatch.keys()
    )
    assert "research__ask" in background_dispatch


@pytest.mark.parametrize(
    "request_text, unknown, background, expected",
    [
        (None, False, False, False),
        ("Run this analysis", False, False, True),
        ("Do not run this analysis", False, False, True),
        ("Run this analysis", True, False, False),
        ("Run this analysis", False, True, False),
    ],
)
def test_action_surface_tracks_issued_permissions_without_classifying_request_words(
    request_text, unknown, background, expected
):
    agent = driver()
    agent.start_request = SimpleNamespace(text=request_text, references=[]) if request_text is not None else None
    agent.requirements.background_delivery = background
    if unknown:
        agent.ctx.unknown_operations.add("uncertain-operation")
    if request_text and not background:
        agent.requirements.allowed_tools.append("research.ask")
    assert ("research__ask" in agent.native_surface()[2]) is expected
    assert not agent.ctx.trace


def test_opened_tools_do_not_carry_over_to_a_new_turn():
    previous, current = driver(), driver()
    initial = deepcopy(current.native_surface()[0])
    newly_opened = next(
        name
        for name in previous.requirements.discoverable_tools
        if name not in previous.requirements.allowed_tools
    )
    previous.open_tools([newly_opened])
    assert newly_opened.replace(".", "__") in previous.native_surface()[2]
    functions, _, dispatch = current.native_surface()
    assert functions == initial
    assert newly_opened.replace(".", "__") not in dispatch
    assert newly_opened not in current.requirements.allowed_tools


def test_unknown_action_outcome_preserves_previously_exposed_read_prefix():
    agent = driver()
    agent.requirements.allowed_tools.extend(["chart.save", "research.ask"])
    before = agent.native_surface()[0]
    action_index = next(
        index for index, function in enumerate(before) if function["name"] == "research__ask"
    )
    agent.ctx.unknown_operations.add("uncertain-operation")
    after, _, dispatch = agent.native_surface()
    assert after[:action_index] == before[:action_index]
    assert "research__ask" not in dispatch
    assert "chart__save" in dispatch


@pytest.mark.parametrize("can_chart", [False, True])
def test_chart_can_be_selected_independently_of_computation(can_chart):
    agent = driver()
    permitted = ["code.execute"] + (["chart.save"] if can_chart else [])
    agent.requirements.discoverable_tools = permitted
    agent.open_tools(["code.execute"])
    assert "chart__save" not in agent.native_surface()[2]
    if can_chart:
        agent.open_tools(["chart.save"])
        assert "chart__save" in agent.native_surface()[2]


def test_native_discovery_keeps_pending_actions_and_can_reopen_consumed_contracts():
    agent = driver()
    agent.requirements.discoverable_tools += ["code.execute", "chart.save"]
    executed = []

    def call(_ctx, name, arguments):
        executed.append((name, arguments))
        result = {"tool": name, "status": "ok"}
        if name == "code.execute":
            result["chart_source"] = {"tool": "chart.save", "run_id": "saved-run", "csv_files": ["values.csv"]}
        return SimpleNamespace(error=None, model_dump=lambda: result)

    agent.tools.call = call
    agent.compact_tool_result = lambda result: result
    initial_run = {
        "kind": "tool", "name": "code.execute", "arguments": {
            "title": "Example", "language": "python", "code": "print(1)",
        },
    }
    stage = {"kind": "finish", "disposition": "continue", "text": "This stage is ready."}
    steps = [
        {"kind": "tools", "names": ["code__execute", "invented.tool"]},
        initial_run,
        {"kind": "tool", "name": "code.read", "arguments": {"run_id": "saved-run"}},
        {**initial_run, "arguments": {**initial_run["arguments"], "code": "print(2)"}},
        {"kind": "tools", "names": ["chart.save"]},
        stage,
        {"kind": "tool", "name": "chart.save", "arguments": {
            "run_id": "saved-run", "title": "Comparison",
            "chart": {"kind": "bar", "source": {"artifact_name": "values.csv"}, "x": "a", "y": "b"},
        }},
        stage,
        {"kind": "tools", "names": ["chart__save"]},
        {"kind": "answer", "text": "The comparison is ready."},
    ]
    requests = []

    async def respond(**request):
        functions = {tool["name"]: tool for tool in request["tools"]}
        index = len(requests)
        requests.append(functions)
        if index == 1:
            feedback = next(
                json.loads(item["output"]) for item in request["input"]
                if item.get("type") == "function_call_output"
            )
            assert "code.execute" in feedback["opened_tools"]
            assert feedback["unavailable_tools"] == ["invented.tool"]
        return response({"step": steps[index]}), {}

    result = asyncio.run(agent.run(SimpleNamespace(respond=respond), {}))
    assert result["text"] == "The comparison is ready."
    assert [name for name, _ in executed] == [
        "code.execute", "code.read", "code.execute", "chart.save",
    ]
    assert ["code__execute" in functions for functions in requests] == [
        False, True, True, True, True, True, False, False, False, False,
    ]
    assert ["chart__save" in functions for functions in requests] == [
        False, False, True, True, True, True, True, True, False, True,
    ]
    assert requests[5]["chart__save"] == requests[-1]["chart__save"]


def test_one_discovery_opens_sample_and_literature_readers_and_releases_them_on_handoff():
    from grammosaic.assistant.workflows.runner import Decision

    agent = driver()
    agent.requirements.allowed_tools = ["code.artifact"]
    agent.requirements.discoverable_tools = [
        "code.artifact",
        "literature.hybrid",
        "exploration.read",
    ]
    receipt = agent.apply(Decision(step={"kind": "tools", "names": ["samples", "literature"]}))
    assert set(receipt["opened_tools"]) == {"exploration.read", "literature.hybrid"}
    assert {"exploration__read", "literature__hybrid", "code__artifact"} <= set(
        agent.native_surface()[2]
    )
    agent.close_stage_contracts()
    assert agent.requirements.allowed_tools == ["code.artifact"]
    assert "literature__hybrid" not in agent.native_surface()[2]
    assert agent.apply(Decision(step={"kind": "tools", "names": ["literature"]}))["opened_tools"] == ["literature.hybrid"]


def test_plain_and_structured_activity_delivery_are_separately_discoverable():
    from grammosaic.assistant.workflows.runner import Decision

    agent = driver()
    agent.brief_delivery = True
    def finish_parameters():
        return next(item["parameters"] for item in agent.native_surface()[0] if item["name"] == "finish")

    before = finish_parameters()
    assert {"text", "report", "next_steps"} <= before["properties"].keys()
    assert "activity_update" not in before["properties"]
    assert "PlanReview" not in before["$defs"]
    receipt = agent.apply(Decision(step={"kind": "tools", "names": ["finish.activity"]}))
    assert receipt["opened_tools"] == ["finish.activity"]
    after = finish_parameters()
    assert "activity_update" in after["properties"]
    assert "PlanReview" not in after["$defs"]
