"""Native definitions describe capabilities; current objects live in tool feedback."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from tests.fixtures.assistant.advice import driver


def test_all_exposed_contracts_ignore_mutable_evidence_and_research_content():
    agent = driver()
    agent.requirements.allowed_tools = None
    before = deepcopy(agent.native_surface()[0])
    agent.ctx.research.update(
        materials=[{"id": "new-material"}],
        plans=[{"id": "new-plan", "version": 2}],
        view={"analysis_plan": "other-plan"},
    )
    agent.ctx.results["result:new"] = {
        "status": "ok",
        "tool": "analysis.result",
        "result_ref": "result:new",
        "data": {"value": {"new_fact": 42}},
    }
    agent.handles.register(agent.ctx.results["result:new"])
    agent.ctx._discovery_batches = {"new-batch": {"numbers": {"variable": 1}}}
    agent.activate("analysis", "entry")
    assert agent.native_surface()[0] == before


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
    agent.requirements.allowed_tools.remove("analysis.result")
    functions, _, dispatch = agent.native_surface()
    assert "analysis__result" not in dispatch
    assert not any(function["name"] == "analysis__result" for function in functions)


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
        "analysis.job",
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
        "analysis__job",
        "research__memory",
    } <= common_names
    assert any(name.startswith("skill__") for name in common_names)
    assert {"search_variables", "publish_candidates"} <= normal_dispatch.keys()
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
def test_start_surface_tracks_turn_context_without_classifying_request_words(
    request_text, unknown, background, expected
):
    agent = driver()
    agent.start_request = SimpleNamespace(text=request_text) if request_text is not None else None
    agent.requirements.background_delivery = background
    if unknown:
        agent.ctx.unknown_operations.add("uncertain-operation")
    # Offering a tool is not execution authorization. The surface no longer
    # classifies the user's intention from a literal phrase.
    assert ("start" in agent.native_surface()[2]) is expected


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
def test_opening_computation_also_exposes_authorized_chart_creation(can_chart):
    agent = driver()
    permitted = ["code.execute"] + (["chart.save"] if can_chart else [])
    agent.requirements.discoverable_tools = permitted
    agent.open_tools(["code.execute"])
    assert ("chart__save" in agent.native_surface()[2]) == can_chart
